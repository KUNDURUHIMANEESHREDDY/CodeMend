"""Cost limits that are actually enforced, before and after the call.

The provider under test is a fake with **known usage**: it reports a fixed
number of prompt and completion tokens, and the price table turns those into
a cost in cents. The limits checked here are the ones the budget ledger
enforces:

* a call whose worst case is already over the per-request cap is refused
  **before** it is sent;
* a call whose *actual* usage is over the cap is refused after the response;
* the run-level cumulative budget stops the workflow;
* a refused call is not billed onward: it costs nothing and no further call
  is made.

Nothing here contacts a vendor. The live test at the end is skipped unless
``AUTOFIX_LIVE_LLM_TESTS=1`` *and* a provider key is configured.
"""

from __future__ import annotations

import json
import os

import httpx
import pytest
from pydantic import BaseModel

from autofix_os.config.schema import LLMConfig
from autofix_os.llm.budget import BudgetLedger, ModelPrice, PriceTable
from autofix_os.llm.llm import BudgetConfig, BudgetExceededError, FakeLLMProvider
from autofix_os.llm.openai_compat import OpenAICompatibleProvider

#: One cent per thousand tokens, in both directions.
FLAT_PRICE = ModelPrice(input_cents_per_million=1000.0, output_cents_per_million=1000.0)
MODEL = "fake-priced-model"

#: What the fake provider reports for every call.
PROMPT_TOKENS = 1000
COMPLETION_TOKENS = 500
#: 1500 tokens at one cent per thousand tokens.
CALL_COST_CENTS = 1.5


class _Payload(BaseModel):
    ok: bool


class _CountingProvider(FakeLLMProvider):
    """A fake that counts the calls it actually made."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.attempts = 0

    def _invoke_raw(self, prompt: str, schema: dict[str, object], budget: BudgetConfig) -> dict[str, object]:
        self.attempts += 1
        return super()._invoke_raw(prompt, schema, budget)  # type: ignore[return-value]


def _price_table() -> PriceTable:
    return PriceTable({MODEL: FLAT_PRICE})


def _provider(**kwargs: object) -> _CountingProvider:
    """A fake provider with known usage and a price table."""
    options: dict[str, object] = {
        "response": {"ok": True},
        "prompt_tokens": PROMPT_TOKENS,
        "completion_tokens": COMPLETION_TOKENS,
        "model": MODEL,
        "price_table": _price_table(),
    }
    options.update(kwargs)
    return _CountingProvider(**options)  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["input_cents_per_million", "output_cents_per_million"])
@pytest.mark.parametrize("invalid_rate", [float("nan"), float("inf"), -0.01, 10**1000])
def test_model_prices_reject_non_finite_or_negative_rates(field: str, invalid_rate: float) -> None:
    with pytest.raises(ValueError, match="finite, non-negative"):
        ModelPrice(**{field: invalid_rate})


@pytest.mark.parametrize(
    "invalid_rate",
    [float("nan"), float("inf"), -0.01, 10**1000, True, "1.0"],
)
def test_flat_rate_rejects_invalid_or_overflowing_values(invalid_rate: object) -> None:
    with pytest.raises(ValueError, match="cents_per_token"):
        PriceTable.from_flat_rate(invalid_rate)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "invalid_total",
    [float("nan"), float("inf"), float("-inf"), -0.01, True, "1.0", 10**1000],
)
def test_initial_cumulative_cost_must_be_finite_and_non_negative(invalid_total: object) -> None:
    with pytest.raises(ValueError, match="total_cost_cents"):
        BudgetLedger(price_table=_price_table(), total_cost_cents=invalid_total)  # type: ignore[arg-type]


def test_cumulative_cost_overflow_trips_ledger_without_understating_spend() -> None:
    price_table = PriceTable(
        {
            MODEL: ModelPrice(
                input_cents_per_million=1e302,
                output_cents_per_million=0.0,
            )
        }
    )
    ledger = BudgetLedger(
        price_table=price_table,
        total_cost_cents=float.fromhex("0x1.fffffffffffffp+1023"),
    )

    with pytest.raises(BudgetExceededError, match="Cumulative LLM cost overflowed"):
        ledger.settle(
            model=MODEL,
            prompt_tokens=1_000_000,
            completion_tokens=0,
            max_cost_cents=None,
        )

    assert ledger.tripped is True
    assert ledger.total_cost_cents == float("inf")


@pytest.mark.parametrize("invalid_cap", [float("nan"), float("inf"), float("-inf"), 10**1000])
def test_budget_caps_reject_non_finite_values(invalid_cap: float) -> None:
    with pytest.raises(ValueError, match="must be finite"):
        BudgetLedger(price_table=_price_table(), max_cost_cents_per_run=invalid_cap)

    ledger = BudgetLedger(price_table=_price_table())
    with pytest.raises(ValueError, match="must be finite"):
        ledger.preflight(
            model=MODEL,
            estimated_prompt_tokens=1,
            max_completion_tokens=1,
            max_cost_cents=invalid_cap,
        )
    with pytest.raises(ValueError, match="must be finite"):
        ledger.settle(
            model=MODEL,
            prompt_tokens=1,
            completion_tokens=1,
            max_cost_cents=invalid_cap,
        )


@pytest.mark.parametrize(
    ("prompt_tokens", "completion_tokens"),
    [(-1, 0), (0, -1), (True, 0), (0, False), (1.5, 0), (0, "3"), (10**1000, 0)],
)
def test_model_price_rejects_invalid_token_counts(
    prompt_tokens: object, completion_tokens: object
) -> None:
    with pytest.raises(ValueError, match="non-negative integer|must be finite"):
        FLAT_PRICE.cost_cents(prompt_tokens, completion_tokens)  # type: ignore[arg-type]


def test_invalid_preflight_token_counts_trip_the_budget_ledger() -> None:
    ledger = BudgetLedger(price_table=_price_table())
    with pytest.raises(BudgetExceededError, match="Invalid token counts"):
        ledger.preflight(
            model=MODEL,
            estimated_prompt_tokens=-1,
            max_completion_tokens=1,
            max_cost_cents=10.0,
        )
    assert ledger.tripped is True


def test_invalid_provider_usage_trips_the_budget_ledger() -> None:
    ledger = BudgetLedger(price_table=_price_table())
    with pytest.raises(BudgetExceededError, match="Invalid provider token usage"):
        ledger.settle(
            model=MODEL,
            prompt_tokens=-1,
            completion_tokens=1,
            max_cost_cents=10.0,
        )
    assert ledger.tripped is True
    assert ledger.total_cost_cents == 0.0


# ---------------------------------------------------------------------------
# before the call
# ---------------------------------------------------------------------------


def test_a_call_whose_worst_case_is_over_the_cap_is_never_sent() -> None:
    provider = _provider()
    budget = BudgetConfig(max_tokens=4096, timeout_seconds=10, max_cost_cents=1.0)

    with pytest.raises(BudgetExceededError) as excinfo:
        provider.generate_structured("diagnose this", _Payload, budget=budget)

    assert "before the call" in str(excinfo.value)
    assert provider.attempts == 0, "the provider must not have been called"
    # The refused call was not billed onward.
    assert provider.total_cost_cents == 0.0
    assert provider.budget_exhausted is True


def test_the_run_budget_is_checked_before_the_call_too() -> None:
    provider = _provider(cost_budget_cents=3.0)
    budget = BudgetConfig(max_tokens=2000, timeout_seconds=10, max_cost_cents=100.0)

    # The first call fits: 1.5 cents against a 3.0 cent run cap.
    provider.generate_structured("diagnose this", _Payload, budget=budget)
    assert provider.attempts == 1
    assert provider.total_cost_cents == pytest.approx(CALL_COST_CENTS)

    # The second call cannot: 1.5 already spent plus the worst case is over.
    with pytest.raises(BudgetExceededError) as excinfo:
        provider.generate_structured("diagnose this again", _Payload, budget=budget)

    assert "run cost budget" in str(excinfo.value)
    assert provider.attempts == 1, "the refused call must not reach the provider"
    # A refused call is not billed onward: the total did not move.
    assert provider.total_cost_cents == pytest.approx(CALL_COST_CENTS)


# ---------------------------------------------------------------------------
# after the call
# ---------------------------------------------------------------------------


def test_a_call_whose_actual_usage_is_over_the_cap_is_refused() -> None:
    provider = _provider()
    # The estimate (about 12 tokens) is under the cap; the reported usage
    # (1500 tokens) is not.
    budget = BudgetConfig(max_tokens=10, timeout_seconds=10, max_cost_cents=0.05)

    with pytest.raises(BudgetExceededError) as excinfo:
        provider.generate_structured("diagnose this", _Payload, budget=budget)

    assert "cost budget exceeded" in str(excinfo.value)
    assert provider.attempts == 1, "the call was made and then refused"
    # The money was really spent, so it is accounted for.
    assert provider.total_cost_cents == pytest.approx(CALL_COST_CENTS)


def test_a_refused_call_stops_the_workflow() -> None:
    provider = _provider()
    budget = BudgetConfig(max_tokens=10, timeout_seconds=10, max_cost_cents=0.05)

    with pytest.raises(BudgetExceededError):
        provider.generate_structured("diagnose this", _Payload, budget=budget)

    assert provider.budget_exhausted is True
    with pytest.raises(BudgetExceededError) as excinfo:
        provider.generate_structured("and again", _Payload, budget=budget)

    assert provider.attempts == 1, "no further call may be made"
    assert "no further calls are allowed" in str(excinfo.value).lower()


def test_the_cumulative_budget_stops_the_workflow_across_calls() -> None:
    provider = _provider(cost_budget_cents=3.0)
    budget = BudgetConfig(max_tokens=2000, timeout_seconds=10, max_cost_cents=100.0)

    provider.generate_structured("one", _Payload, budget=budget)
    with pytest.raises(BudgetExceededError):
        provider.generate_structured("two", _Payload, budget=budget)

    assert provider.budget_exhausted is True
    assert provider.total_cost_cents == pytest.approx(CALL_COST_CENTS)


# ---------------------------------------------------------------------------
# the real HTTP adapter
# ---------------------------------------------------------------------------


def test_the_http_provider_refuses_a_call_before_it_is_sent() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    provider = OpenAICompatibleProvider(
        provider_name="openai",
        model=MODEL,
        base_url="http://provider.invalid/v1",
        api_key="sk-not-a-real-key",
        data_sharing_consent=True,
        transport=httpx.MockTransport(handler),
        price_table=_price_table(),
        cost_budget_cents=2.0,
    )
    budget = BudgetConfig(max_tokens=1000, timeout_seconds=10, max_cost_cents=0.01)

    with pytest.raises(BudgetExceededError):
        provider.generate_structured("diagnose this", _Payload, budget=budget)

    assert calls == [], "no request may be sent when the worst case is over the cap"


def test_http_provider_audit_metadata_stays_strict_json_after_cost_overflow() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 0, "total_tokens": 1000},
            },
        )

    price_table = PriceTable({
        MODEL: ModelPrice(input_cents_per_million=1e305, output_cents_per_million=0.0)
    })
    provider = OpenAICompatibleProvider(
        provider_name="openai",
        model=MODEL,
        base_url="http://provider.invalid/v1",
        api_key="sk-not-a-real-key",
        data_sharing_consent=True,
        transport=httpx.MockTransport(handler),
        price_table=price_table,
    )
    # Simulate a workflow whose prior billed total is at the largest finite
    # float; the next valid provider charge overflows cumulative accounting.
    provider._ledger.total_cost_cents = float.fromhex("0x1.fffffffffffffp+1023")
    budget = BudgetConfig(max_tokens=4096, timeout_seconds=10, max_cost_cents=-1.0)

    with pytest.raises(BudgetExceededError, match="Cumulative LLM cost overflowed"):
        provider.generate_structured("diagnose this", _Payload, budget=budget)

    audit = provider.audit_metadata()
    assert audit["total_cost_cents"] is None
    assert audit["cost_accounting_overflowed"] is True
    json.dumps(audit, allow_nan=False)


def test_the_http_provider_charges_the_usage_the_vendor_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            },
        )

    provider = OpenAICompatibleProvider(
        provider_name="openai",
        model=MODEL,
        base_url="http://provider.invalid/v1",
        api_key="sk-not-a-real-key",
        data_sharing_consent=True,
        transport=httpx.MockTransport(handler),
        price_table=_price_table(),
    )
    budget = BudgetConfig(max_tokens=4096, timeout_seconds=10, max_cost_cents=100.0)

    response = provider.generate_structured("diagnose this", _Payload, budget=budget)

    assert response.usage.prompt_tokens == 1000
    assert response.usage.completion_tokens == 500
    assert response.usage.estimated_cost_cents == pytest.approx(CALL_COST_CENTS)
    assert provider.total_cost_cents == pytest.approx(CALL_COST_CENTS)
    audit = provider.audit_metadata()
    assert audit["total_cost_cents"] == pytest.approx(CALL_COST_CENTS)
    assert audit["cost_budget_cents"] is None


# ---------------------------------------------------------------------------
# the price table
# ---------------------------------------------------------------------------


def test_the_price_table_resolves_an_exact_model_and_its_dated_variants() -> None:
    mini = ModelPrice(input_cents_per_million=15.0, output_cents_per_million=60.0)
    table = PriceTable({"gpt-4o": FLAT_PRICE, "gpt-4o-mini": mini})

    assert table.price_for("gpt-4o") == FLAT_PRICE
    # A dated build of a model takes the price of the model it starts with.
    assert table.price_for("gpt-4o-2024-08-06") == FLAT_PRICE
    # The longest matching entry wins.
    assert table.price_for("gpt-4o-mini") == mini
    assert table.price_for("gpt-4o-mini-2024-07-18") == mini
    assert table.knows("gpt-4o") is True
    assert table.knows("some-other-model") is False


def test_the_price_table_comes_from_the_configuration() -> None:
    config = LLMConfig()
    table = PriceTable.from_config(config)

    # The shipped table prices the common models...
    assert table.price_for("gpt-4o").output_cents_per_million > 0
    # ...and an unknown model falls back to the configured default (free).
    assert table.price_for("some-unlisted-model").output_cents_per_million == 0.0


def test_the_ledger_refuses_a_call_it_can_not_afford() -> None:
    ledger = BudgetLedger(price_table=_price_table(), max_cost_cents_per_run=1.0)

    with pytest.raises(BudgetExceededError):
        ledger.preflight(
            model=MODEL,
            estimated_prompt_tokens=0,
            max_completion_tokens=2000,
            max_cost_cents=100.0,
        )
    assert ledger.total_cost_cents == 0.0


def test_a_router_prefixed_model_is_priced_as_the_model_it_names() -> None:
    """The price belongs to the model, not to the router that serves it.

    A gateway that fronts several vendors publishes ids like
    ``kr/minimax-m2.5``; the model underneath is ``minimax-m2.5``, and that is
    what the price table has to be asked about.
    """
    table = PriceTable.from_config(LLMConfig())

    assert table.knows("kr/minimax-m2.5")
    assert table.price_for("kr/minimax-m2.5") == table.price_for("minimax-m2.5")
    assert table.price_for("kr/minimax-m2.5").output_cents_per_million > 0


# ---------------------------------------------------------------------------
# live provider (opt in)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.environ.get("AUTOFIX_LIVE_LLM_TESTS") != "1",
    reason="set AUTOFIX_LIVE_LLM_TESTS=1 to run the live provider test",
)
def test_a_live_provider_reports_its_own_usage_and_cost() -> None:
    key = os.environ.get("AUTOFIX_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        pytest.skip("no provider key configured")
    endpoint = os.environ.get("AUTOFIX_LLM_ENDPOINT") or "https://api.openai.com/v1"
    model = os.environ.get("AUTOFIX_LLM_MODEL") or "gpt-4o-mini"

    provider = OpenAICompatibleProvider(
        provider_name="openai",
        model=model,
        base_url=endpoint,
        api_key=key,
        data_sharing_consent=True,
        price_table=PriceTable.from_config(LLMConfig()),
    )
    # 512 tokens, not 16: a reasoning model ("flash" model that thinks)
    # spends the first tokens on ``reasoning_content`` and returns an EMPTY
    # completion when a small cap truncates the answer.
    budget = BudgetConfig(max_tokens=512, timeout_seconds=60, max_cost_cents=100.0)

    response = provider.generate_structured("reply with the word ok", _Payload, budget=budget)

    assert response.usage.total_tokens > 0, "the vendor must report its own usage"
    if model.endswith(":free"):
        # A genuinely free model has a zero price by definition; requiring a
        # positive cost here would reject the intended free-model path.
        assert response.usage.estimated_cost_cents == 0.0
    else:
        assert response.usage.estimated_cost_cents > 0, "a priced model must produce a cost"
    assert provider.total_cost_cents == pytest.approx(response.usage.estimated_cost_cents)
