"""OpenAI-compatible HTTP provider for CodeMend.

This module is the *only* place in CodeMend that performs outbound LLM
network I/O. It targets the widely implemented ``POST {base_url}/chat/completions``
contract used by OpenAI, Ollama's OpenAI-compatible API, vLLM, LM Studio, and
other self-hosted gateways.

Safety properties enforced here (see ``docs/llm.md`` for the exact contract):

* no request is made unless ``llm.data_sharing_consent`` is true;
* secrets are redacted from the prompt with the existing config/security
  redactors before the request body is built;
* the configured API key is only ever placed in the ``Authorization`` header
  and is never logged, returned in metadata, or included in error messages;
* responses are size-bounded while streaming, and token usage is tracked
  against the configured per-run budget;
* output is parsed as JSON and admitted only through
  :mod:`autofix_os.llm.contract`: unknown fields, coerced values, and any
  payload that tries to approve itself, pick a filesystem root, or rewrite
  policy are typed rejections -- never a partial result.

The provider deliberately does **not** fall back to ``MockLLMProvider``. A
configured real provider either works or raises a typed error.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any, TypeVar, cast
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel

from autofix_os.config.redaction import redact_string
from autofix_os.config.schema import AutoFixConfig, LLMConfig
from autofix_os.domain.errors import (
    AuthenticationError,
    ConfigurationError,
    PolicyViolationError,
)
from autofix_os.llm.budget import BudgetLedger, PriceTable, estimate_tokens
from autofix_os.llm.contract import (
    OutputBudget,
    ProviderHealth,
    check_output_budget,
    validate_provider_output,
    validate_provider_payload,
)
from autofix_os.llm.llm import (
    NO_MODEL_PROVIDER,
    BudgetConfig,
    BudgetExceededError,
    DataSharingPolicy,
    LLMError,
    LLMMetadata,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    MockLLMProvider,
    NullLLMProvider,
    OutputValidationError,
    sanitize_context_for_prompt,
)
from autofix_os.security.redaction import redact_text

T = TypeVar("T", bound=BaseModel)

#: Documented, overridable defaults. ``custom`` has no default on purpose:
#: an operator must always state which endpoint receives their source code.
DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "ollama": "http://localhost:11434/v1",
}

#: Providers this adapter can actually speak to.
SUPPORTED_HTTP_PROVIDERS: frozenset[str] = frozenset({"openai", "custom", "ollama"})

#: Providers that are intentionally not implemented (never faked).
UNSUPPORTED_PROVIDERS: frozenset[str] = frozenset({"anthropic"})

DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_RESPONSE_BYTES = 1_000_000
DEFAULT_MAX_OUTPUT_TOKENS = 4096
#: Cap on the completion text itself, independent of the HTTP envelope cap.
DEFAULT_MAX_OUTPUT_BYTES = 262_144
DEFAULT_TOKEN_BUDGET = 100_000

_SYSTEM_PROMPT = (
    "You are CodeMend, a defensive code-repair assistant. "
    "Reply with exactly one JSON object and no prose, markdown fences, or comments."
)


# ---------------------------------------------------------------------------
# Typed errors
# ---------------------------------------------------------------------------


class ProviderFailureError(LLMError):
    """The provider returned a retryable/terminal HTTP failure (429 or 5xx).

    Exposed as a distinct type so callers can distinguish "the remote service
    is unavailable" from "our credentials are wrong" or "the output was junk".
    """


class ProviderTimeoutError(ProviderFailureError):
    """The request exceeded the configured timeout. Deterministic, never retried."""


class MalformedResponseError(OutputValidationError):
    """The response body was not JSON, exceeded the byte cap, or lacked an envelope."""


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------


class OpenAICompatibleProvider:
    """HTTP adapter for OpenAI-style ``/chat/completions`` APIs.

    Args:
        provider_name: Logical provider name recorded in audit metadata.
        model: Model identifier sent to the endpoint.
        base_url: Explicit base URL, e.g. ``https://api.openai.com/v1``.
        api_key: Bearer token. Kept only in memory; never logged or exported.
        timeout_seconds: Per-request timeout enforced by ``httpx``.
        max_response_bytes: Hard cap on the decoded response body size.
        max_output_tokens: Upper bound on the requested completion length.
        token_budget: Per-provider-instance total token budget for the run.
        data_sharing_consent: Must be true before any request is attempted.
        policy: Optional data-sharing allowlist/exclusions appended to the
            built-in consent gate.
        transport: Injectable ``httpx`` transport (used by tests with
            ``httpx.MockTransport``); ``None`` uses the real network stack.
        max_retries: Bounded retry count for 429/5xx/timeouts. Defaults to 0 so
            behaviour is deterministic; capped at 5.
        retry_backoff_seconds: Base for exponential backoff between retries.
        json_mode: Send a JSON ``response_format``. With ``json_schema`` and a
            schema, strict provider-enforced ``json_schema`` is requested;
            otherwise ``json_object``.
        json_schema: Request strict provider-enforced schema output when a
            schema is supplied. Off by default: many OpenAI-compatible servers
            do not implement ``json_schema``.
        endpoint_path: Appended to ``base_url`` (default ``/chat/completions``).
    """

    name: str
    model: str

    def __init__(
        self,
        *,
        provider_name: str,
        model: str,
        base_url: str,
        api_key: str | None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
        data_sharing_consent: bool = False,
        policy: DataSharingPolicy | None = None,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 0,
        retry_backoff_seconds: float = 0.5,
        json_mode: bool = True,
        json_schema: bool = False,
        endpoint_path: str = "/chat/completions",
        price_table: PriceTable | None = None,
        cost_budget_cents: float | None = None,
    ) -> None:
        clean_name = (provider_name or "").strip().lower()
        clean_model = (model or "").strip()
        clean_base_url = (base_url or "").strip().rstrip("/")

        if not clean_name:
            raise ConfigurationError("An LLM provider name is required.")
        if not clean_model:
            raise ConfigurationError(f"Provider '{clean_name}' requires a non-empty model id.")
        if not clean_base_url:
            raise ConfigurationError(
                f"Provider '{clean_name}' requires an explicit base URL (llm.endpoint)."
            )
        if timeout_seconds <= 0:
            raise ConfigurationError("LLM timeout must be greater than zero seconds.")
        if max_response_bytes <= 0:
            raise ConfigurationError("LLM max_response_bytes must be greater than zero.")
        if max_output_tokens <= 0:
            raise ConfigurationError("LLM max_output_tokens must be greater than zero.")
        if max_output_bytes <= 0:
            raise ConfigurationError("LLM max_output_bytes must be greater than zero.")
        if token_budget <= 0:
            raise ConfigurationError("LLM token_budget must be greater than zero.")
        if max_retries < 0:
            raise ConfigurationError("LLM max_retries cannot be negative.")

        self.name = clean_name
        self.model = clean_model
        self._base_url = clean_base_url
        self._api_key = api_key.strip() if api_key else None
        self._timeout_seconds = float(timeout_seconds)
        self._max_response_bytes = int(max_response_bytes)
        self._max_output_tokens = int(max_output_tokens)
        self._max_output_bytes = int(max_output_bytes)
        self._token_budget = int(token_budget)
        self._data_sharing_consent = bool(data_sharing_consent)
        self._policy = policy
        self._transport = transport
        self._max_retries = min(int(max_retries), 5)
        self._retry_backoff_seconds = max(float(retry_backoff_seconds), 0.0)
        self._json_mode = bool(json_mode)
        self._json_schema = bool(json_schema)
        path = "/" + endpoint_path.strip("/") if endpoint_path.strip("/") else "/chat/completions"
        self._endpoint_path = path

        # Audit state: deliberately contains no prompts and no API key.
        self._total_tokens_used = 0
        self._request_count = 0
        self._last_metadata: LLMMetadata | None = None
        self._last_usage = LLMUsage()
        # The ledger is what makes the cost caps enforceable: it is per
        # provider instance, so it is per workflow. ``None`` means "no run cap".
        self._cost_budget_cents = cost_budget_cents
        self._ledger = BudgetLedger(
            price_table=price_table if price_table is not None else PriceTable(),
            max_cost_cents_per_run=cost_budget_cents,
        )

    # -- public metadata ---------------------------------------------------

    @property
    def last_metadata(self) -> LLMMetadata | None:
        """Metadata for the most recent successful request (no prompt content)."""
        return self._last_metadata

    @property
    def total_tokens_used(self) -> int:
        return self._total_tokens_used

    @property
    def total_cost_cents(self) -> float:
        """The cost charged to this provider instance so far, in cents."""
        return self._ledger.total_cost_cents

    @property
    def budget_exhausted(self) -> bool:
        """True once a budget was broken and no further call is allowed."""
        return self._ledger.tripped

    @property
    def request_count(self) -> int:
        return self._request_count

    @property
    def endpoint(self) -> str:
        """Base URL with userinfo, query string, and fragment removed."""
        parts = urlsplit(self._base_url)
        netloc = parts.netloc.rsplit("@", 1)[-1]
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))

    def audit_metadata(self) -> dict[str, Any]:
        """Return provider/model/latency/token metadata only.

        Never includes prompts, response bodies, headers, or the API key, so it
        is safe to persist in run reports and logs.
        """
        metadata = self._last_metadata
        usage = self._last_usage
        total_cost_cents = self._ledger.total_cost_cents
        cost_accounting_overflowed = not math.isfinite(total_cost_cents)
        return {
            "provider": self.name,
            "model": self.model,
            "endpoint": self.endpoint,
            "requests": self._request_count,
            "latency_seconds": 0.0 if metadata is None else metadata.latency_seconds,
            "retries_attempted": 0 if metadata is None else metadata.retries_attempted,
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens,
            "total_tokens_used": self._total_tokens_used,
            "token_budget": self._token_budget,
            "estimated_cost_cents": usage.estimated_cost_cents,
            # Keep persisted audit records standards-compliant when the internal
            # ledger uses infinity as its overflow sentinel.
            "total_cost_cents": None if cost_accounting_overflowed else total_cost_cents,
            "cost_accounting_overflowed": cost_accounting_overflowed,
            "cost_budget_cents": self._cost_budget_cents,
        }

    def __repr__(self) -> str:
        return (
            f"OpenAICompatibleProvider(name={self.name!r}, model={self.model!r}, "
            f"endpoint={self.endpoint!r}, consent={self._data_sharing_consent})"
        )

    def health_check(self) -> ProviderHealth:
        """Report static readiness without contacting the endpoint.

        ``repofix doctor`` must be safe to run offline, so this inspects the
        adapter's own gates (consent, endpoint, credentials, remaining budget)
        and reports a named problem instead of performing a request. Silence is
        never treated as health.
        """
        problems: list[str] = []
        if not self._data_sharing_consent:
            problems.append("llm.data_sharing_consent is false; no request would be allowed")
        if not self._endpoint_path:
            problems.append("no completion endpoint is configured")
        if self.name == "openai" and not self._api_key:
            problems.append("no API key is configured for the openai provider")
        if self._token_budget - self._total_tokens_used <= 0:
            problems.append("the per-run token budget is exhausted")
        if (
            self._cost_budget_cents is not None
            and self._cost_budget_cents >= 0
            and self._ledger.total_cost_cents >= self._cost_budget_cents
        ):
            problems.append("the per-run cost budget is exhausted")
        detail = "; ".join(problems) or f"ready: {self.endpoint}{self._endpoint_path}"
        return ProviderHealth(
            ok=not problems, provider=self.name, model=self.model, detail=detail
        )

    # -- governance --------------------------------------------------------

    def _assert_request_allowed(self, policy: DataSharingPolicy | None) -> None:
        """Fail before constructing a client unless consent and policy allow it."""
        if not self._data_sharing_consent:
            raise PolicyViolationError(
                f"Refusing to contact external LLM provider '{self.name}': "
                "llm.data_sharing_consent is false. Review docs/llm.md and set "
                "data_sharing_consent = true before sending code to a provider. "
                "No network request was made."
            )
        effective_policy = policy or self._policy
        if effective_policy is not None:
            effective_policy.assert_provider_allowed(self.name)

    def redact_prompt(self, prompt: str) -> str:
        """Redact secret-like values from an untrusted prompt before transmission."""
        redacted = redact_text(prompt)
        redacted = redact_string(redacted)
        if self._api_key:
            redacted = redacted.replace(self._api_key, "[REDACTED_API_KEY]")
        return redacted

    def sanitize_context(
        self, files: dict[str, str], policy: DataSharingPolicy | None = None
    ) -> dict[str, str]:
        """Apply the repository's existing path-exclusion + secret redaction rules."""
        effective_policy = policy or self._policy or DataSharingPolicy()
        sanitized = sanitize_context_for_prompt(files, policy=effective_policy)
        return {path: self.redact_prompt(content) for path, content in sanitized.items()}

    # -- request construction ---------------------------------------------

    def _payload(self, prompt: str, schema: dict[str, Any] | None, max_tokens: int) -> dict[str, Any]:
        system_content = _SYSTEM_PROMPT
        if schema is not None:
            system_content = (
                f"{_SYSTEM_PROMPT}\nThe JSON object must match this JSON schema exactly:\n"
                f"{json.dumps(schema, separators=(',', ':'), sort_keys=True)}"
            )
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_content},
                {"role": "user", "content": self.redact_prompt(prompt)},
            ],
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if self._json_mode:
            if schema is not None and self._json_schema:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "codemend_output",
                        "strict": True,
                        "schema": schema,
                    },
                }
            else:
                payload["response_format"] = {"type": "json_object"}
        return payload

    def _effective_max_tokens(self, requested: int) -> int:
        if requested <= 0:
            raise ConfigurationError("Requested max_tokens must be greater than zero.")
        remaining = self._token_budget - self._total_tokens_used
        if remaining <= 0:
            raise BudgetExceededError(
                f"LLM token budget exhausted: {self._total_tokens_used} of "
                f"{self._token_budget} tokens used."
            )
        return min(int(requested), self._max_output_tokens, remaining)

    # -- transport ---------------------------------------------------------

    def _request_once(
        self, payload: dict[str, Any], timeout_seconds: float
    ) -> tuple[bytes, float]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        started = time.perf_counter()
        try:
            with (
                httpx.Client(
                    timeout=timeout_seconds,
                    transport=self._transport,
                    follow_redirects=False,
                ) as client,
                client.stream(
                    "POST",
                    f"{self._base_url}{self._endpoint_path}",
                    json=payload,
                    headers=headers,
                ) as response,
            ):
                status = response.status_code
                if status in (401, 403):
                    raise AuthenticationError(
                        f"Provider '{self.name}' rejected the configured credentials "
                        f"(HTTP {status}). Verify llm.api_key / AUTOFIX_LLM_API_KEY."
                    )
                if status == 429 or 500 <= status <= 599:
                    raise ProviderFailureError(
                        f"Provider '{self.name}' is unavailable (HTTP {status}). "
                        "Retry later or switch llm.provider explicitly."
                    )
                if status >= 400:
                    raise ProviderFailureError(
                        f"Provider '{self.name}' rejected the request (HTTP {status})."
                    )
                body = self._read_bounded(response)
                return body, time.perf_counter() - started
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"Provider '{self.name}' timed out after {timeout_seconds:.1f}s."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderFailureError(
                f"Could not reach LLM provider '{self.name}': {type(exc).__name__}."
            ) from exc

    def _output_budget(self) -> OutputBudget:
        return OutputBudget(
            max_bytes=self._max_output_bytes, max_tokens=self._max_output_tokens
        )

    def _read_bounded(self, response: httpx.Response) -> bytes:
        chunks = bytearray()
        for chunk in response.iter_bytes():
            chunks.extend(chunk)
            if len(chunks) > self._max_response_bytes:
                raise MalformedResponseError(
                    f"Provider response exceeded the {self._max_response_bytes}-byte limit."
                )
        return bytes(chunks)

    # -- decoding ----------------------------------------------------------

    @staticmethod
    def _strip_json_fences(text: str) -> str:
        stripped = text.strip()
        if not stripped.startswith("```"):
            return stripped
        lines = stripped.splitlines()
        if len(lines) < 3 or not lines[-1].strip().startswith("```"):
            return stripped
        return "\n".join(lines[1:-1]).strip()

    @staticmethod
    def _content_to_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(cast(str, part["text"]))
            return "".join(parts)
        return ""

    def _decode_envelope(self, body: bytes) -> dict[str, Any]:
        try:
            decoded = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MalformedResponseError("Provider returned a non-JSON response body.") from exc
        if not isinstance(decoded, dict):
            raise MalformedResponseError("Provider response envelope must be a JSON object.")
        return cast(dict[str, Any], decoded)

    def _extract_content(self, envelope: dict[str, Any]) -> str:
        choices = envelope.get("choices")
        if not isinstance(choices, list) or not choices:
            raise MalformedResponseError("Provider response contained no choices.")
        first = choices[0]
        if not isinstance(first, dict):
            raise MalformedResponseError("Provider response choice was not an object.")
        message = first.get("message")
        if not isinstance(message, dict):
            raise MalformedResponseError("Provider response choice had no message object.")
        text = self._strip_json_fences(self._content_to_text(message.get("content")))
        if not text:
            raise MalformedResponseError("Provider returned an empty completion.")
        return text

    @staticmethod
    def _parse_usage(envelope: dict[str, Any]) -> LLMUsage:
        raw = envelope.get("usage")
        if not isinstance(raw, dict):
            return LLMUsage()

        def _as_int(value: Any) -> int:
            if isinstance(value, bool):
                return 0
            if isinstance(value, int):
                return max(value, 0)
            if isinstance(value, float):
                return max(int(value), 0)
            return 0

        prompt_tokens = _as_int(raw.get("prompt_tokens"))
        completion_tokens = _as_int(raw.get("completion_tokens"))
        total_tokens = _as_int(raw.get("total_tokens"))
        return LLMUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens or prompt_tokens + completion_tokens,
        )

    def _parse_content_json(self, content: str) -> dict[str, Any]:
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise MalformedResponseError(
                "Provider completion was not valid JSON."
            ) from exc
        if not isinstance(parsed, dict):
            raise MalformedResponseError("Provider completion JSON must be an object.")
        return cast(dict[str, Any], parsed)

    # -- completion plumbing ----------------------------------------------

    def _chat(
        self,
        prompt: str,
        schema: dict[str, Any] | None,
        *,
        max_tokens: int,
        timeout_seconds: float,
    ) -> tuple[dict[str, Any], LLMUsage, float, int]:
        payload = self._payload(prompt, schema, max_tokens)
        attempts = 0
        body: bytes | None = None
        latency = 0.0

        while True:
            try:
                body, latency = self._request_once(payload, timeout_seconds)
                break
            except ProviderFailureError as exc:
                if attempts >= self._max_retries or isinstance(exc, ProviderTimeoutError):
                    raise
                delay = self._retry_backoff_seconds * (2**attempts)
                attempts += 1
                time.sleep(min(delay, 5.0))

        if body is None:  # pragma: no cover - defensive, loop guarantees assignment
            raise ProviderFailureError(f"Provider '{self.name}' returned no response.")

        envelope = self._decode_envelope(body)
        content = self._extract_content(envelope)
        # Bound the completion before parsing it: an oversized payload is a
        # rejection, not something to truncate into validity.
        check_output_budget(content, self._output_budget(), field_path="provider completion")
        parsed = self._parse_content_json(content)
        usage = self._parse_usage(envelope)
        return parsed, usage, latency, attempts

    def _preflight_cost(
        self,
        *,
        prompt: str,
        schema: dict[str, Any] | None,
        max_tokens: int,
        budget: BudgetConfig,
    ) -> float:
        """Refuse the call when its worst case already breaks a cap.

        The estimate is deliberately pessimistic: the completion is priced at
        the maximum the request may produce, so a call that cannot stay under
        the cap is never sent. Returns the estimated cost in cents.
        """
        estimated_prompt_tokens = estimate_tokens(prompt) + estimate_tokens(
            json.dumps(schema or {}, separators=(",", ":"), sort_keys=True)
        )
        return self._ledger.preflight(
            model=self.model,
            estimated_prompt_tokens=estimated_prompt_tokens,
            max_completion_tokens=max_tokens,
            max_cost_cents=budget.max_cost_cents,
        )

    def _record_usage(
        self,
        usage: LLMUsage,
        latency: float,
        attempts: int,
        budget: BudgetConfig,
    ) -> LLMMetadata:
        self._request_count += 1
        self._total_tokens_used += usage.total_tokens
        metadata = LLMMetadata(
            provider=self.name,
            model=self.model,
            latency_seconds=latency,
            retries_attempted=attempts,
            fallback_used=False,
        )
        self._last_metadata = metadata
        self._last_usage = usage
        # The reported usage is charged first: the money was spent, and the
        # cost cap is the breach an operator can act on. The token cap is
        # checked afterwards, so a call that broke both says so about the cost.
        usage.estimated_cost_cents = self._ledger.settle(
            model=self.model,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            max_cost_cents=budget.max_cost_cents,
        )
        if self._total_tokens_used > self._token_budget:
            self._ledger.trip("the per-run token budget is exhausted")
            raise BudgetExceededError(
                f"LLM token budget exceeded: {self._total_tokens_used} used, "
                f"budget {self._token_budget}."
            )
        return metadata

    # -- public protocol ---------------------------------------------------

    def complete_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        max_tokens: int = 2048,
        timeout: int = 60,
    ) -> dict[str, Any]:
        """Send one JSON-mode completion and return the parsed object.

        Raises:
            PolicyViolationError: consent/policy gate failed (no network call).
            AuthenticationError: HTTP 401/403 (exit 7).
            ProviderFailureError: HTTP 429/5xx or transport failure.
            ProviderTimeoutError: request timed out.
            MalformedResponseError: non-JSON, wrong envelope, or oversized body.
            BudgetExceededError: token budget exhausted.
        """
        self._assert_request_allowed(None)
        if timeout <= 0:
            raise ConfigurationError("LLM timeout must be greater than zero seconds.")
        effective_max_tokens = self._effective_max_tokens(max_tokens)
        effective_timeout = min(float(timeout), self._timeout_seconds)
        budget = BudgetConfig(
            max_tokens=effective_max_tokens, timeout_seconds=effective_timeout
        )
        self._preflight_cost(
            prompt=prompt, schema=schema, max_tokens=effective_max_tokens, budget=budget
        )
        parsed, usage, latency, attempts = self._chat(
            prompt,
            schema,
            max_tokens=effective_max_tokens,
            timeout_seconds=effective_timeout,
        )
        self._record_usage(usage, latency, attempts, budget)
        return validate_provider_payload(parsed)

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        budget: BudgetConfig | None = None,
        policy: DataSharingPolicy | None = None,
    ) -> LLMResponse[T]:
        """Send one completion and validate the JSON against ``schema``."""
        effective_budget = budget or BudgetConfig()
        self._assert_request_allowed(policy)
        if effective_budget.timeout_seconds <= 0:
            raise ConfigurationError("LLM timeout must be greater than zero seconds.")

        effective_max_tokens = self._effective_max_tokens(effective_budget.max_tokens)
        effective_timeout = min(
            float(effective_budget.timeout_seconds), self._timeout_seconds
        )
        self._preflight_cost(
            prompt=prompt,
            schema=schema.model_json_schema(),
            max_tokens=effective_max_tokens,
            budget=effective_budget,
        )
        parsed, usage, latency, attempts = self._chat(
            prompt,
            schema.model_json_schema(),
            max_tokens=effective_max_tokens,
            timeout_seconds=effective_timeout,
        )
        metadata = self._record_usage(usage, latency, attempts, effective_budget)
        validated = validate_provider_output(parsed, schema)
        return LLMResponse(
            parsed=validated,
            raw_content=parsed,
            usage=usage,
            metadata=metadata,
        )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def build_llm_provider(
    config: AutoFixConfig | LLMConfig,
    *,
    transport: httpx.BaseTransport | None = None,
) -> LLMProvider:
    """Build the provider declared by configuration.

    Mapping:

    * ``mock`` -> :class:`MockLLMProvider` (deterministic, no network)
    * ``none`` -> :class:`NullLLMProvider` (no provider at all; ``--no-model``)
    * ``openai`` / ``custom`` / ``ollama`` -> :class:`OpenAICompatibleProvider`
    * ``anthropic`` -> :class:`ConfigurationError` (explicitly unsupported)
    * anything else -> :class:`ConfigurationError`

    There is no fallback: if a real provider is configured but cannot be built
    (missing consent, key, or endpoint), this raises instead of returning mock.
    """
    llm_config: LLMConfig = config.llm if isinstance(config, AutoFixConfig) else config
    provider_name = (llm_config.provider or "").strip().lower()

    if not provider_name:
        raise ConfigurationError(
            "llm.provider must be one of: mock, openai, custom, ollama, opencode."
        )

    if provider_name == "mock":
        return MockLLMProvider(model=(llm_config.model or "mock").strip() or "mock")

    if provider_name == NO_MODEL_PROVIDER:
        # ``--no-model`` and a disabled [provider] section land here. This is
        # deliberately not the test double: see NullLLMProvider. No provider is
        # contacted and no model output is fabricated.
        return NullLLMProvider()

    if provider_name == "opencode":
        # A local CLI provider, not an HTTP endpoint: it has its own consent
        # check and its own health probe, so it is built before the HTTP
        # provider rules apply.
        from autofix_os.llm.opencode import build_opencode_provider

        return build_opencode_provider(
            model=(llm_config.model or "").strip() or "default",
            timeout_seconds=float(max(int(llm_config.request_timeout_seconds), 1)),
            data_sharing_consent=bool(llm_config.data_sharing_consent),
            price_table=PriceTable.from_config(llm_config),
            cost_budget_cents=llm_config.cost_ceiling_cents,
        )

    if provider_name in UNSUPPORTED_PROVIDERS:
        raise ConfigurationError(
            f"Provider '{provider_name}' is not implemented. This release supports "
            "OpenAI-compatible HTTP endpoints only (openai, custom, ollama) plus "
            "the deterministic mock provider. Configure one of those instead; no "
            "silent fallback to mock is performed."
        )

    if provider_name not in SUPPORTED_HTTP_PROVIDERS:
        raise ConfigurationError(
            f"Unknown LLM provider '{provider_name}'. Expected one of: mock, openai, "
            "custom, ollama."
        )

    if not llm_config.data_sharing_consent:
        raise PolicyViolationError(
            f"Provider '{provider_name}' is an external/hosted provider but "
            "llm.data_sharing_consent is false. No provider was constructed and no "
            "network request was made. Review docs/llm.md, then set "
            "data_sharing_consent = true."
        )

    endpoint = (llm_config.endpoint or "").strip() or DEFAULT_BASE_URLS.get(provider_name, "")
    if not endpoint:
        raise ConfigurationError(
            f"Provider '{provider_name}' requires an explicit llm.endpoint base URL "
            "(for example http://127.0.0.1:11434/v1 for Ollama)."
        )

    api_key = (llm_config.api_key or "").strip() or None
    if provider_name == "openai" and api_key is None:
        raise ConfigurationError(
            "Provider 'openai' requires llm.api_key (or AUTOFIX_LLM_API_KEY / "
            "OPENAI_API_KEY). No network request was made."
        )

    token_budget = max(int(llm_config.token_budget_per_run), 1)
    return OpenAICompatibleProvider(
        provider_name=provider_name,
        model=llm_config.model,
        base_url=endpoint,
        api_key=api_key,
        timeout_seconds=float(max(int(llm_config.request_timeout_seconds), 1)),
        token_budget=token_budget,
        data_sharing_consent=llm_config.data_sharing_consent,
        max_output_tokens=min(DEFAULT_MAX_OUTPUT_TOKENS, token_budget),
        transport=transport,
        price_table=PriceTable.from_config(llm_config),
        cost_budget_cents=llm_config.cost_ceiling_cents,
        json_schema=llm_config.structured_output == "json_schema",
    )
