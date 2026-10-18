"""Unit tests for provider-independent LLM interface, budgets, and governance."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, Field

from autofix_os.llm.llm import (
    BudgetConfig,
    BudgetExceededError,
    DataPolicyViolationError,
    DataSharingPolicy,
    FallbackLLMProvider,
    FakeLLMProvider,
    LLMError,
    LLMMetadata,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    OutputValidationError,
    RateLimitError,
    sanitize_context_for_prompt,
    validate_model_output,
)


class SampleDiagnosisSchema(BaseModel):
    is_valid: bool
    root_cause: str
    confidence: float = Field(ge=0.0, le=1.0)


def test_fake_llm_provider_basic_backward_compatibility():
    payload = {"is_valid": True, "root_cause": "Null pointer", "confidence": 0.9}
    provider = FakeLLMProvider(response=payload)
    assert provider.name == "fake"
    result = provider.complete_structured("prompt", SampleDiagnosisSchema.model_json_schema())
    assert result == payload


def test_fake_llm_provider_with_typed_response():
    payload = {"is_valid": True, "root_cause": "Buffer overflow", "confidence": 0.85}
    provider = FakeLLMProvider(
        response=payload,
        prompt_tokens=50,
        completion_tokens=20,
        model="fake-smart-v1",
    )
    resp = provider.generate_structured(
        prompt="diagnose issue",
        schema=SampleDiagnosisSchema,
    )
    assert isinstance(resp, LLMResponse)
    assert resp.parsed.is_valid is True
    assert resp.parsed.root_cause == "Buffer overflow"
    assert resp.parsed.confidence == 0.85
    assert resp.usage.prompt_tokens == 50
    assert resp.usage.completion_tokens == 20
    assert resp.metadata.provider == "fake"
    assert resp.metadata.model == "fake-smart-v1"


def test_validate_model_output_success_and_failure():
    valid_data = {"is_valid": True, "root_cause": "logic bug", "confidence": 0.7}
    validated = validate_model_output(valid_data, SampleDiagnosisSchema)
    assert validated.is_valid is True
    assert validated.confidence == 0.7

    # Missing required field
    with pytest.raises(OutputValidationError) as exc:
        validate_model_output({"is_valid": True}, SampleDiagnosisSchema)
    assert "root_cause" in str(exc.value)

    # Invalid range for confidence
    with pytest.raises(OutputValidationError):
        validate_model_output(
            {"is_valid": True, "root_cause": "bad", "confidence": 1.5},
            SampleDiagnosisSchema,
        )


def test_budget_enforcement_token_limit():
    provider = FakeLLMProvider(
        response={"is_valid": True, "root_cause": "ok", "confidence": 1.0},
        prompt_tokens=1000,
        completion_tokens=500,
    )
    # Budget allows max 1000 tokens total
    budget = BudgetConfig(max_tokens=800, timeout_seconds=10)
    with pytest.raises(BudgetExceededError) as exc:
        provider.generate_structured(
            prompt="diagnose",
            schema=SampleDiagnosisSchema,
            budget=budget,
        )
    assert "token budget exceeded" in str(exc.value).lower()


def test_bounded_retries_on_transient_error():
    # Provider fails twice with RateLimitError then succeeds
    call_count = 0

    class FlakyProvider(FakeLLMProvider):
        def _invoke_raw(self, prompt: str, schema: dict, budget: BudgetConfig) -> dict:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise RateLimitError("Rate limit hit")
            return {"is_valid": True, "root_cause": "recovered", "confidence": 0.9}

    provider = FlakyProvider()
    budget = BudgetConfig(max_retries=3, retry_backoff_factor=0.01)
    resp = provider.generate_structured(
        prompt="diagnose",
        schema=SampleDiagnosisSchema,
        budget=budget,
    )
    assert resp.parsed.root_cause == "recovered"
    assert call_count == 3
    assert resp.metadata.retries_attempted == 2


def test_fallback_provider_when_primary_fails():
    primary = FakeLLMProvider(response=None)
    # Configure primary to fail
    def fail_call(*args, **kwargs):
        raise RateLimitError("OpenAI quota exceeded")
    primary.complete_structured = fail_call  # type: ignore

    secondary = FakeLLMProvider(
        response={"is_valid": True, "root_cause": "fallback succeeded", "confidence": 0.8},
        model="anthropic-fallback",
    )
    secondary.name = "anthropic"

    fallback_provider = FallbackLLMProvider(
        primary=primary,
        fallbacks=[secondary],
    )

    resp = fallback_provider.generate_structured(
        prompt="diagnose",
        schema=SampleDiagnosisSchema,
    )
    assert resp.parsed.root_cause == "fallback succeeded"
    assert resp.metadata.provider == "anthropic"
    assert resp.metadata.fallback_used is True


def test_data_sharing_policy_blocks_external_provider_when_disabled():
    external_provider = FakeLLMProvider(response={})
    external_provider.name = "openai"

    policy = DataSharingPolicy(allow_external_providers=False)
    with pytest.raises(DataPolicyViolationError) as exc:
        policy.assert_provider_allowed(external_provider.name)
    assert "external providers are disabled" in str(exc.value).lower()


def test_sanitize_context_for_prompt_path_exclusions_and_secrets():
    policy = DataSharingPolicy(
        excluded_paths=[".env*", "*.pem", "secrets/*"],
        redact_secrets=True,
    )
    files = {
        "src/app.py": "def main():\n    token = 'ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890'\n    return 42\n",
        ".env": "DATABASE_PASSWORD=supersecret\n",
        "secrets/cert.pem": "-----BEGIN CERTIFICATE-----\nabc\n",
        "src/utils.py": "def helper(): return True\n",
    }

    sanitized = sanitize_context_for_prompt(files, policy=policy)
    # Excluded files are omitted
    assert ".env" not in sanitized
    assert "secrets/cert.pem" not in sanitized
    assert "src/utils.py" in sanitized
    # Secret pattern in app.py is redacted
    assert "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890" not in sanitized["src/app.py"]
    assert "[REDACTED_SECRET]" in sanitized["src/app.py"]
