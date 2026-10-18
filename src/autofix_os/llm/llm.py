"""LLM provider abstraction, budgets, data governance, and test doubles."""

from __future__ import annotations

import fnmatch
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Generic, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class LLMError(Exception):
    """Base exception for LLM operations."""


class BudgetExceededError(LLMError):
    """Raised when token, cost, or time budget is exceeded."""


class DataPolicyViolationError(LLMError):
    """Raised when a request violates data sharing or provider policy."""


class OutputValidationError(LLMError):
    """Raised when model output fails schema validation."""


class RateLimitError(LLMError):
    """Raised when LLM provider rate limits requests."""


class ProviderUnavailableError(LLMError):
    """Raised when provider cannot be contacted."""


# ---------------------------------------------------------------------------
# Data Models & Metrics
# ---------------------------------------------------------------------------


@dataclass
class LLMUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_cents: float = 0.0

    def __post_init__(self):
        if self.total_tokens == 0:
            self.total_tokens = self.prompt_tokens + self.completion_tokens


@dataclass
class LLMMetadata:
    provider: str
    model: str
    latency_seconds: float = 0.0
    retries_attempted: int = 0
    fallback_used: bool = False
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class LLMResponse(Generic[T]):
    parsed: T
    raw_content: dict[str, Any] | str | None = None
    usage: LLMUsage = field(default_factory=LLMUsage)
    metadata: LLMMetadata = field(
        default_factory=lambda: LLMMetadata(provider="unknown", model="unknown")
    )


# ---------------------------------------------------------------------------
# Budget & Policy Configurations
# ---------------------------------------------------------------------------


@dataclass
class BudgetConfig:
    max_tokens: int = 4096
    timeout_seconds: float = 60.0
    max_cost_cents: float = 100.0
    max_retries: int = 3
    retry_backoff_factor: float = 0.5


@dataclass
class DataSharingPolicy:
    allow_external_providers: bool = True
    allowed_providers: list[str] = field(
        default_factory=lambda: ["fake", "openai", "anthropic", "azure", "local"]
    )
    excluded_paths: list[str] = field(
        default_factory=lambda: [".env*", "*.pem", "*.key", "secrets/*", "*secret*"]
    )
    redact_secrets: bool = True
    max_code_context_lines: int = 500

    def assert_provider_allowed(self, provider_name: str) -> None:
        if not self.allow_external_providers and provider_name.lower() not in ("fake", "local"):
            raise DataPolicyViolationError(
                f"External providers are disabled by policy; '{provider_name}' rejected."
            )
        if self.allowed_providers and provider_name.lower() not in [
            p.lower() for p in self.allowed_providers
        ]:
            raise DataPolicyViolationError(
                f"Provider '{provider_name}' is not in approved providers list: {self.allowed_providers}"
            )


# ---------------------------------------------------------------------------
# Provider Protocol & Base
# ---------------------------------------------------------------------------


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str

    def complete_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        max_tokens: int = 2048,
        timeout: int = 60,
    ) -> dict[str, Any]:
        """Low-level completion returning raw dict matching JSON schema."""
        ...

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        budget: BudgetConfig | None = None,
        policy: DataSharingPolicy | None = None,
    ) -> LLMResponse[T]:
        """High-level completion returning validated Pydantic model with metrics."""
        ...


# ---------------------------------------------------------------------------
# Output Validation & Sanitization Helpers
# ---------------------------------------------------------------------------


def validate_model_output(raw_output: dict[str, Any], schema: type[T]) -> T:
    """Validate untrusted model dictionary against expected Pydantic schema."""
    try:
        return schema.model_validate(raw_output)
    except ValidationError as err:
        raise OutputValidationError(f"Model output failed schema validation: {err}") from err


_SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9_]{36,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----"),
    re.compile(r"-----BEGIN CERTIFICATE-----[\s\S]*?-----END CERTIFICATE-----"),
]


def sanitize_context_for_prompt(
    files: dict[str, str], policy: DataSharingPolicy | None = None
) -> dict[str, str]:
    """Filter excluded paths and redact sensitive content before sending to LLM."""
    if policy is None:
        policy = DataSharingPolicy()

    sanitized: dict[str, str] = {}
    for path, content in files.items():
        norm_path = path.replace("\\", "/")
        filename = norm_path.split("/")[-1]

        # Check path exclusions
        is_excluded = False
        for pattern in policy.excluded_paths:
            if fnmatch.fnmatch(norm_path, pattern) or fnmatch.fnmatch(filename, pattern):
                is_excluded = True
                break
        if is_excluded:
            continue

        file_content = content
        if policy.redact_secrets:
            for pat in _SECRET_PATTERNS:
                file_content = pat.sub("[REDACTED_SECRET]", file_content)

        # Check line limit
        lines = file_content.splitlines()
        if len(lines) > policy.max_code_context_lines:
            file_content = "\n".join(lines[: policy.max_code_context_lines]) + "\n... [TRUNCATED]"

        sanitized[norm_path] = file_content

    return sanitized


# ---------------------------------------------------------------------------
# Implementations: FakeLLMProvider & FallbackLLMProvider
# ---------------------------------------------------------------------------


class FakeLLMProvider:
    """Configurable test double for LLM provider."""

    def __init__(
        self,
        response: dict[str, Any] | None = None,
        responses: list[dict[str, Any]] | None = None,
        prompt_tokens: int = 20,
        completion_tokens: int = 15,
        model: str = "fake-default",
        name: str = "fake",
        cost_per_token_cents: float = 0.0001,
    ):
        self.name = name
        self.model = model
        self._response = response or {}
        self._responses = list(responses) if responses else []
        self._default_prompt_tokens = prompt_tokens
        self._default_completion_tokens = completion_tokens
        self._cost_per_token_cents = cost_per_token_cents
        self.call_history: list[dict[str, Any]] = []

    def _invoke_raw(
        self, prompt: str, schema: dict[str, Any], budget: BudgetConfig
    ) -> dict[str, Any]:
        """Hook for subclasses to simulate errors or custom logic."""
        if self._responses:
            return dict(self._responses.pop(0))
        return dict(self._response)

    def complete_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        max_tokens: int = 2048,
        timeout: int = 60,
    ) -> dict[str, Any]:
        budget = BudgetConfig(max_tokens=max_tokens, timeout_seconds=timeout)
        return self._invoke_raw(prompt, schema, budget)

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        budget: BudgetConfig | None = None,
        policy: DataSharingPolicy | None = None,
    ) -> LLMResponse[T]:
        if budget is None:
            budget = BudgetConfig()
        if policy is not None:
            policy.assert_provider_allowed(self.name)

        start_time = time.perf_counter()
        json_schema = schema.model_json_schema()

        retries = 0
        last_error: Exception | None = None
        raw_dict: dict[str, Any] | None = None

        while retries <= budget.max_retries:
            try:
                raw_dict = self._invoke_raw(prompt, json_schema, budget)
                break
            except RateLimitError as exc:
                last_error = exc
                retries += 1
                if retries > budget.max_retries:
                    raise
                time.sleep(budget.retry_backoff_factor * retries)
            except Exception as exc:
                raise exc

        if raw_dict is None and last_error:
            raise last_error

        latency = time.perf_counter() - start_time
        if latency > budget.timeout_seconds:
            raise BudgetExceededError(
                f"LLM request timed out after {latency:.2f}s (budget: {budget.timeout_seconds}s)"
            )

        total_tokens = self._default_prompt_tokens + self._default_completion_tokens
        if total_tokens > budget.max_tokens:
            raise BudgetExceededError(
                f"LLM token budget exceeded: {total_tokens} > {budget.max_tokens}"
            )

        cost_cents = total_tokens * self._cost_per_token_cents
        if cost_cents > budget.max_cost_cents:
            raise BudgetExceededError(
                f"LLM cost budget exceeded: {cost_cents:.2f} > {budget.max_cost_cents:.2f} cents"
            )

        parsed = validate_model_output(raw_dict or {}, schema)
        usage = LLMUsage(
            prompt_tokens=self._default_prompt_tokens,
            completion_tokens=self._default_completion_tokens,
            total_tokens=total_tokens,
            estimated_cost_cents=cost_cents,
        )
        metadata = LLMMetadata(
            provider=self.name,
            model=self.model,
            latency_seconds=latency,
            retries_attempted=retries,
            fallback_used=False,
        )

        self.call_history.append(
            {
                "prompt": prompt,
                "parsed": parsed,
                "usage": usage,
                "metadata": metadata,
            }
        )

        return LLMResponse(
            parsed=parsed,
            raw_content=raw_dict,
            usage=usage,
            metadata=metadata,
        )


class FallbackLLMProvider:
    """Wrapper that tries primary provider and falls back to alternatives upon failure."""

    def __init__(
        self,
        primary: LLMProvider,
        fallbacks: list[LLMProvider],
        policy: DataSharingPolicy | None = None,
    ):
        self.primary = primary
        self.fallbacks = fallbacks
        self.policy = policy or DataSharingPolicy()
        self.name = primary.name
        self.model = primary.model

    def complete_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        max_tokens: int = 2048,
        timeout: int = 60,
    ) -> dict[str, Any]:
        providers = [self.primary, *self.fallbacks]
        for provider in providers:
            try:
                self.policy.assert_provider_allowed(provider.name)
                return provider.complete_structured(
                    prompt, schema, max_tokens=max_tokens, timeout=timeout
                )
            except Exception:
                continue
        raise ProviderUnavailableError("All LLM providers in fallback chain failed")

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        budget: BudgetConfig | None = None,
        policy: DataSharingPolicy | None = None,
    ) -> LLMResponse[T]:
        effective_policy = policy or self.policy
        providers = [self.primary, *self.fallbacks]

        last_error: Exception | None = None
        for i, provider in enumerate(providers):
            try:
                effective_policy.assert_provider_allowed(provider.name)
                resp = provider.generate_structured(
                    prompt, schema, budget=budget, policy=effective_policy
                )
                if i > 0:
                    resp.metadata.fallback_used = True
                return resp
            except Exception as exc:
                last_error = exc
                continue

        raise ProviderUnavailableError(
            f"All LLM providers in fallback chain failed. Last error: {last_error}"
        ) from last_error
