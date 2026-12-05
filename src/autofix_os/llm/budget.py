"""Price table and *enforceable* budgets for provider calls.

The provider adapters used to report a cost but never enforce one: the HTTP
adapter read the vendor's ``usage`` block (real token counts) and then left
``estimated_cost_cents`` at zero, and the deterministic double multiplied a
guessed per-token rate by its own fixed token counts. ``BudgetConfig``'s
``max_cost_cents`` was therefore decoration - nothing consulted it before a
call, and nothing stopped a second call after the first one went over.

This module is the one place where a cost becomes a number that a cap can be
checked against:

* :class:`ModelPrice` is a price in **cents per million tokens**, input and
  output separately.
* :class:`PriceTable` resolves a model id to a price: exact match first, then
  the longest entry the id starts with (``gpt-4o`` covers
  ``gpt-4o-2024-08-06``), then the configured default.
* :class:`BudgetLedger` is the per-workflow accounting. :meth:`preflight` runs
  **before** the request is sent and refuses a call whose worst case already
  breaks a cap; :meth:`settle` runs **after** the response and charges the
  *actual* reported usage, refusing a call that went over.

A refusal trips the ledger: the next call in the same workflow raises without
contacting the provider, so one over-budget call cannot be followed by more
spending. A call refused by :meth:`preflight` was never sent and is never
charged; a call that went over in :meth:`settle` *was* billed by the vendor, so
its real cost is recorded before the refusal - refusing to account for money
that was already spent would make the cap a lie.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from autofix_os.llm.llm import BudgetExceededError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from autofix_os.config.schema import LLMConfig

#: Characters per token for the cheap pre-flight size estimate. It is a bound,
#: not a meter: the same constant the output contract uses.
CHARS_PER_TOKEN = 4


def _is_finite_number(value: object) -> bool:
    """Return whether a numeric config value is representable as a finite float.

    math.isfinite() can raise OverflowError for arbitrarily large Python ints.
    Treat those as invalid configuration so callers receive the same controlled
    ValueError as NaN and infinity rather than leaking an implementation error.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_token_count(value: object, name: str) -> int:
    """Reject malformed usage instead of silently charging it as zero."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def estimate_tokens(text: str) -> int:
    """A rough token count for *text* (never zero for non-empty text)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


@dataclass(frozen=True)
class ModelPrice:
    """The price of one model, in cents per million tokens."""

    input_cents_per_million: float = 0.0
    output_cents_per_million: float = 0.0

    def __post_init__(self) -> None:
        # NaN makes every cost-versus-cap comparison false, silently disabling
        # the budget gate. Negative rates can understate or cancel spend.
        for name, value in (
            ("input_cents_per_million", self.input_cents_per_million),
            ("output_cents_per_million", self.output_cents_per_million),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not _is_finite_number(value)
                or value < 0
            ):
                raise ValueError(f"{name} must be a finite, non-negative number")

    def cost_cents(self, prompt_tokens: int, completion_tokens: int) -> float:
        """The cost of *prompt_tokens* + *completion_tokens*, in cents."""
        prompt_tokens = _validate_token_count(prompt_tokens, "prompt_tokens")
        completion_tokens = _validate_token_count(completion_tokens, "completion_tokens")
        try:
            cost = (
                prompt_tokens * self.input_cents_per_million
                + completion_tokens * self.output_cents_per_million
            ) / 1_000_000.0
        except OverflowError:
            raise ValueError("calculated model cost must be finite") from None
        if not math.isfinite(cost):
            raise ValueError("calculated model cost must be finite")
        return cost


def _price_lookup_names(model: str) -> list[str]:
    """The names *model* may be priced under, most specific first.

    A router-prefixed id (``kr/minimax-m2.5``, ``openrouter/x/y``) is priced as
    the model it names: the price is a property of the model, not of the
    router that happens to serve it.
    """
    name = (model or "").strip()
    if not name:
        return []
    names = [name]
    if "/" in name:
        bare = name.rsplit("/", 1)[-1].strip()
        if bare and bare != name:
            names.append(bare)
    return names


class PriceTable:
    """Model prices, resolved by exact id and then by longest prefix."""

    def __init__(
        self,
        prices: Mapping[str, ModelPrice] | None = None,
        *,
        default: ModelPrice | None = None,
    ) -> None:
        self._prices: dict[str, ModelPrice] = dict(prices or {})
        self._default = default if default is not None else ModelPrice()

    @classmethod
    def from_config(cls, config: LLMConfig) -> PriceTable:
        """Build the table declared by the ``[llm]`` configuration."""
        prices = {
            name: ModelPrice(
                input_cents_per_million=entry.input_cents_per_million,
                output_cents_per_million=entry.output_cents_per_million,
            )
            for name, entry in config.prices.items()
        }
        default = ModelPrice(
            input_cents_per_million=config.default_price.input_cents_per_million,
            output_cents_per_million=config.default_price.output_cents_per_million,
        )
        return cls(prices, default=default)

    @classmethod
    def from_flat_rate(cls, cents_per_token: float) -> PriceTable:
        """A table where every model costs *cents_per_token*."""
        if not _is_finite_number(cents_per_token) or cents_per_token < 0:
            raise ValueError("cents_per_token must be a finite, non-negative number")
        try:
            per_million = cents_per_token * 1_000_000.0
        except OverflowError:
            raise ValueError("cents_per_token must produce a finite model price") from None
        if not _is_finite_number(per_million):
            raise ValueError("cents_per_token must produce a finite model price")
        return cls({}, default=ModelPrice(per_million, per_million))

    def price_for(self, model: str) -> ModelPrice:
        """The price that applies to *model* (the default when unpriced)."""
        for name in _price_lookup_names(model):
            if name in self._prices:
                return self._prices[name]
            best_key = ""
            best: ModelPrice | None = None
            for key, price in self._prices.items():
                if name.startswith(key) and len(key) > len(best_key):
                    best_key = key
                    best = price
            if best is not None:
                return best
        return self._default

    def knows(self, model: str) -> bool:
        """True when *model* has a price of its own."""
        for name in _price_lookup_names(model):
            if name in self._prices:
                return True
            if any(name.startswith(key) for key in self._prices):
                return True
        return False

    def cost_cents(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        """The cost of the given usage for *model*, in cents."""
        return self.price_for(model).cost_cents(prompt_tokens, completion_tokens)


def _validate_cap(value: float | None, name: str) -> None:
    """Reject NaN/infinity before a comparison can silently disable a cap."""
    if value is not None and (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not _is_finite_number(value)
    ):
        raise ValueError(f"{name} must be finite when configured")


@dataclass
class BudgetLedger:
    """Per-workflow cost accounting that enforces the caps.

    ``max_cost_cents_per_run`` is the cumulative budget for a whole repair
    workflow; a negative value (or ``None``) means "no run cap". The
    per-request cap is passed to :meth:`preflight` and :meth:`settle` because
    it comes from the caller's :class:`~autofix_os.llm.llm.BudgetConfig`.
    """

    price_table: PriceTable
    max_cost_cents_per_run: float | None = None
    total_cost_cents: float = 0.0
    tripped: bool = False
    trip_reason: str | None = None

    def __post_init__(self) -> None:
        _validate_cap(self.max_cost_cents_per_run, "max_cost_cents_per_run")
        if (
            isinstance(self.total_cost_cents, bool)
            or not isinstance(self.total_cost_cents, (int, float))
            or not _is_finite_number(self.total_cost_cents)
            or self.total_cost_cents < 0
        ):
            raise ValueError("total_cost_cents must be a finite, non-negative number")

    def trip(self, reason: str) -> None:
        """Stop every further call in this workflow."""
        self.tripped = True
        self.trip_reason = reason

    def _refuse(self, reason: str) -> None:
        self.trip(reason)
        raise BudgetExceededError(reason)

    def preflight(
        self,
        *,
        model: str,
        estimated_prompt_tokens: int,
        max_completion_tokens: int,
        max_cost_cents: float | None,
    ) -> float:
        """Refuse the call when its worst case breaks a cap.

        Returns the estimated cost of the call, in cents. Raises
        :class:`BudgetExceededError` **before** the request is sent, and trips
        the ledger: a budget that was broken ends the workflow.
        """
        _validate_cap(max_cost_cents, "max_cost_cents")
        if self.tripped:
            raise BudgetExceededError(
                self.trip_reason
                or "The LLM cost budget is exhausted; no further calls are allowed."
            )
        try:
            estimated = self.price_table.cost_cents(
                model, estimated_prompt_tokens, max_completion_tokens
            )
        except ValueError:
            self._refuse(
                "Invalid token counts or non-finite estimated cost; refusing to send the request."
            )
        if max_cost_cents is not None and max_cost_cents >= 0 and estimated > max_cost_cents:
            self._refuse(
                f"LLM cost budget exceeded before the call: the estimated worst case "
                f"({estimated:.4f} cents) is above the per-request cap of "
                f"{max_cost_cents:.4f} cents. No request was sent."
            )
        run_cap = self.max_cost_cents_per_run
        if (
            run_cap is not None
            and run_cap >= 0
            and self.total_cost_cents + estimated > run_cap
        ):
            self._refuse(
                f"LLM run cost budget exceeded before the call: "
                f"{self.total_cost_cents:.4f} cents already spent plus an estimated "
                f"{estimated:.4f} cents is above the cap of {run_cap:.4f} cents. "
                f"No request was sent."
            )
        return estimated

    def settle(
        self,
        *,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        max_cost_cents: float | None,
    ) -> float:
        """Charge the *actual* usage and refuse a call that went over.

        Returns the charged cost in cents. Raises
        :class:`BudgetExceededError` after the response, and trips the ledger
        so no further call is made.
        """
        _validate_cap(max_cost_cents, "max_cost_cents")
        try:
            actual = self.price_table.cost_cents(model, prompt_tokens, completion_tokens)
        except ValueError:
            self._refuse(
                "Invalid provider token usage or non-finite cost; refusing further calls because usage cannot be accounted for safely."
            )
        next_total = self.total_cost_cents + actual
        if not math.isfinite(next_total):
            # The provider has already billed this usage. Preserve an explicit
            # unrepresentable sentinel and trip the ledger rather than leaving
            # a finite-looking, understated total or allowing another call.
            self.total_cost_cents = math.inf
            self._refuse(
                "Cumulative LLM cost overflowed; refusing further calls because usage cannot be accounted for safely."
            )
        self.total_cost_cents = next_total
        if max_cost_cents is not None and max_cost_cents >= 0 and actual > max_cost_cents:
            self._refuse(
                f"LLM cost budget exceeded: the call cost {actual:.4f} cents, above the "
                f"per-request cap of {max_cost_cents:.4f} cents. No further calls are allowed."
            )
        run_cap = self.max_cost_cents_per_run
        if run_cap is not None and run_cap >= 0 and self.total_cost_cents > run_cap:
            self._refuse(
                f"LLM run cost budget exceeded: {self.total_cost_cents:.4f} cents spent, "
                f"above the cap of {run_cap:.4f} cents. No further calls are allowed."
            )
        return actual


__all__ = [
    "CHARS_PER_TOKEN",
    "BudgetLedger",
    "ModelPrice",
    "PriceTable",
    "estimate_tokens",
]
