"""Unit tests for the OpenAI-compatible LLM provider.

Every request is served by ``httpx.MockTransport``: these tests open no
sockets, contact no real endpoint, and use no real API keys. The adapter is
therefore exercised end to end (request construction, HTTP status handling,
response decoding, schema validation, redaction, budgeting, metadata) against
an in-process fake provider.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from autofix_os.config.schema import AutoFixConfig, LLMConfig
from autofix_os.diagnosis.engine import DiagnosisEngine
from autofix_os.domain.errors import (
    AuthenticationError,
    ConfigurationError,
    PolicyViolationError,
)
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm.llm import (
    BudgetConfig,
    BudgetExceededError,
    DataPolicyViolationError,
    DataSharingPolicy,
    MockLLMProvider,
    NullLLMProvider,
    OutputValidationError,
)
from autofix_os.llm.openai_compat import (
    DEFAULT_BASE_URLS,
    MalformedResponseError,
    OpenAICompatibleProvider,
    ProviderFailureError,
    ProviderTimeoutError,
    build_llm_provider,
)
from autofix_os.planning.engine import PlanningEngine
from autofix_os.schemas.diagnosis import DiagnosisReport
from autofix_os.schemas.planning import RepairPlan

Handler = Callable[[httpx.Request], httpx.Response]

API_KEY = "sk-unit-test-0123456789abcdefghijklmnopqrstuvwxyz"
ENDPOINT = "http://fake-provider.invalid/v1"
MODEL = "unit-test-model"

VALID_DIAGNOSIS: dict[str, Any] = {
    "finding_id": "F-001",
    "rule_id": "RULE-001",
    "assessment": "valid",
    "confidence": 0.92,
    "explanation": "The argument can be null at this call site.",
    "supporting_evidence": ["scanner evidence", "call graph"],
    "recommended_action": "proceed_to_plan",
    "root_cause": {
        "summary": "Missing null guard",
        "failure_mechanism": "AttributeError on None",
        "affected_components": ["parser"],
        "affected_files": ["src/app.py"],
        "affected_symbols": ["parse"],
    },
}

VALID_PLAN: dict[str, Any] = {
    "finding_id": "F-001",
    "strategy": "Add a null guard before the dereference.",
    "rationale": "Minimal change that preserves existing behaviour.",
    "proposed_changes": [
        {
            "file_path": "src/app.py",
            "change_type": "modify",
            "description": "Guard against None",
            "estimated_lines_changed": 2,
        }
    ],
    "verification_plan": [
        {"step_name": "scanner_rescan", "check_type": "scanner_rescan", "required": True}
    ],
    "potential_side_effects": [],
    "rollback_criteria": ["Any regression test fails"],
    "estimated_risk": "low",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def completion_response(
    content: str,
    *,
    prompt_tokens: int = 12,
    completion_tokens: int = 8,
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-unit-test",
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        },
    )


def json_completion(payload: dict[str, Any], **kwargs: Any) -> httpx.Response:
    return completion_response(json.dumps(payload), **kwargs)


def make_provider(handler: Handler, **overrides: Any) -> OpenAICompatibleProvider:
    options: dict[str, Any] = {
        "provider_name": "openai",
        "model": MODEL,
        "base_url": ENDPOINT,
        "api_key": API_KEY,
        "data_sharing_consent": True,
        "transport": httpx.MockTransport(handler),
    }
    options.update(overrides)
    return OpenAICompatibleProvider(**options)


def make_config(**overrides: Any) -> LLMConfig:
    options: dict[str, Any] = {
        "provider": "openai",
        "model": MODEL,
        "api_key": API_KEY,
        "endpoint": ENDPOINT,
        "data_sharing_consent": True,
    }
    options.update(overrides)
    return LLMConfig(**options)


# ---------------------------------------------------------------------------
# Consent / policy gate
# ---------------------------------------------------------------------------


def test_consent_gate_blocks_generate_structured_with_zero_network_calls() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return json_completion(VALID_DIAGNOSIS)

    provider = make_provider(handler, data_sharing_consent=False)
    with pytest.raises(PolicyViolationError) as excinfo:
        provider.generate_structured("diagnose this finding", DiagnosisReport)

    assert calls == []
    assert excinfo.value.exit_code == ExitCode.POLICY_VIOLATION
    assert "consent" in str(excinfo.value).lower()
    assert API_KEY not in str(excinfo.value)


def test_consent_gate_blocks_low_level_complete_structured() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return json_completion(VALID_DIAGNOSIS)

    provider = make_provider(handler, data_sharing_consent=False)
    with pytest.raises(PolicyViolationError):
        provider.complete_structured("diagnose", DiagnosisReport.model_json_schema())
    assert calls == []


def test_policy_allowlist_blocks_request_before_network() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return json_completion(VALID_DIAGNOSIS)

    provider = make_provider(handler)
    policy = DataSharingPolicy(allow_external_providers=False)
    with pytest.raises(DataPolicyViolationError):
        provider.generate_structured("diagnose", DiagnosisReport, policy=policy)
    assert calls == []


def test_default_policy_allows_newly_supported_local_providers() -> None:
    policy = DataSharingPolicy()
    policy.assert_provider_allowed("custom")
    policy.assert_provider_allowed("ollama")
    policy.assert_provider_allowed("openai")


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def test_default_config_is_no_model_and_never_the_test_double() -> None:
    """The runtime default is "no model", not a fabricated one."""
    config = AutoFixConfig()
    assert config.llm.provider == "none"

    provider = build_llm_provider(config)
    assert isinstance(provider, NullLLMProvider)
    assert provider.name == "none"


def test_factory_returns_mock_for_mock_provider() -> None:
    provider = build_llm_provider(LLMConfig(provider="mock", model="mock-unit"))
    assert isinstance(provider, MockLLMProvider)
    assert provider.name == "fake"


def test_factory_requires_consent_before_building_real_provider() -> None:
    with pytest.raises(PolicyViolationError) as excinfo:
        build_llm_provider(make_config(data_sharing_consent=False))
    assert excinfo.value.exit_code == ExitCode.POLICY_VIOLATION


def test_factory_builds_real_provider_and_never_substitutes_mock() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return json_completion(VALID_DIAGNOSIS)

    provider = build_llm_provider(make_config(), transport=httpx.MockTransport(handler))
    assert isinstance(provider, OpenAICompatibleProvider)
    assert not isinstance(provider, MockLLMProvider)

    response = provider.generate_structured("diagnose", DiagnosisReport)
    assert response.parsed.finding_id == "F-001"
    assert len(calls) == 1


def test_factory_rejects_anthropic_explicitly() -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        build_llm_provider(make_config(provider="anthropic"))
    message = str(excinfo.value).lower()
    assert "not implemented" in message
    assert "mock" in message


def test_factory_rejects_unknown_provider() -> None:
    with pytest.raises(ConfigurationError):
        build_llm_provider(make_config(provider="definitely-not-a-provider"))


def test_factory_requires_explicit_endpoint_for_custom_provider() -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        build_llm_provider(make_config(provider="custom", endpoint=None))
    assert "endpoint" in str(excinfo.value).lower()


def test_factory_requires_api_key_for_openai() -> None:
    with pytest.raises(ConfigurationError):
        build_llm_provider(make_config(api_key=None))


def test_factory_uses_documented_defaults_for_openai_and_ollama() -> None:
    openai_provider = build_llm_provider(make_config(endpoint=None))
    assert isinstance(openai_provider, OpenAICompatibleProvider)
    assert openai_provider.endpoint == DEFAULT_BASE_URLS["openai"]

    ollama_provider = build_llm_provider(
        make_config(provider="ollama", endpoint=None, api_key=None)
    )
    assert isinstance(ollama_provider, OpenAICompatibleProvider)
    assert ollama_provider.endpoint == DEFAULT_BASE_URLS["ollama"]


# ---------------------------------------------------------------------------
# HTTP error mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403])
def test_auth_status_maps_to_authentication_error_exit_7(status: int) -> None:
    provider = make_provider(lambda request: httpx.Response(status))
    with pytest.raises(AuthenticationError) as excinfo:
        provider.generate_structured("diagnose", DiagnosisReport)

    assert excinfo.value.exit_code == ExitCode.AUTH_OR_PROVIDER_FAILURE
    assert str(excinfo.value).find(API_KEY) == -1


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_rate_limit_and_server_errors_map_to_provider_failure(status: int) -> None:
    provider = make_provider(lambda request: httpx.Response(status))
    with pytest.raises(ProviderFailureError) as excinfo:
        provider.generate_structured("diagnose", DiagnosisReport)

    assert not isinstance(excinfo.value, AuthenticationError)
    assert excinfo.value.exit_code == ExitCode.AUTH_OR_PROVIDER_FAILURE
    assert str(status) in str(excinfo.value)


def test_other_4xx_maps_to_provider_failure() -> None:
    provider = make_provider(lambda request: httpx.Response(400))
    with pytest.raises(ProviderFailureError):
        provider.generate_structured("diagnose", DiagnosisReport)


def test_timeout_maps_to_deterministic_provider_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout", request=request)

    provider = make_provider(handler, timeout_seconds=5.0)
    with pytest.raises(ProviderTimeoutError) as excinfo:
        provider.generate_structured("diagnose", DiagnosisReport)
    assert "timed out" in str(excinfo.value).lower()


def test_transport_error_maps_to_provider_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider = make_provider(handler)
    with pytest.raises(ProviderFailureError):
        provider.generate_structured("diagnose", DiagnosisReport)


# ---------------------------------------------------------------------------
# Malformed / invalid output
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "<html>not json</html>",
        "{broken",
        json.dumps([1, 2, 3]),
        json.dumps({"choices": []}),
        json.dumps({"choices": [{"message": {"content": "not json"}}]}),
    ],
)
def test_malformed_response_is_a_typed_error(body: str) -> None:
    provider = make_provider(lambda request: httpx.Response(200, text=body))
    with pytest.raises(MalformedResponseError):
        provider.generate_structured("diagnose", DiagnosisReport)


def test_schema_invalid_output_is_a_typed_error() -> None:
    incomplete = dict(VALID_DIAGNOSIS)
    del incomplete["explanation"]

    provider = make_provider(lambda request: json_completion(incomplete))
    with pytest.raises(OutputValidationError) as excinfo:
        provider.generate_structured("diagnose", DiagnosisReport)
    assert "explanation" in str(excinfo.value)
    assert excinfo.value.exit_code == ExitCode.AUTH_OR_PROVIDER_FAILURE


def test_response_byte_cap_is_enforced() -> None:
    provider = make_provider(
        lambda request: json_completion(VALID_DIAGNOSIS), max_response_bytes=64
    )
    with pytest.raises(MalformedResponseError) as excinfo:
        provider.generate_structured("diagnose", DiagnosisReport)
    assert "limit" in str(excinfo.value).lower()


def test_token_budget_is_enforced() -> None:
    provider = make_provider(
        lambda request: json_completion(VALID_DIAGNOSIS, prompt_tokens=80, completion_tokens=40),
        token_budget=10,
    )
    with pytest.raises(BudgetExceededError):
        provider.generate_structured("diagnose", DiagnosisReport)


# ---------------------------------------------------------------------------
# Valid structured output
# ---------------------------------------------------------------------------


def test_valid_diagnosis_response_parses_with_metadata() -> None:
    provider = make_provider(
        lambda request: json_completion(VALID_DIAGNOSIS, prompt_tokens=21, completion_tokens=13)
    )
    response = provider.generate_structured(
        "diagnose", DiagnosisReport, budget=BudgetConfig(max_tokens=512, timeout_seconds=10)
    )

    assert isinstance(response.parsed, DiagnosisReport)
    assert response.parsed.assessment.value == "valid"
    assert response.parsed.root_cause is not None
    assert response.parsed.root_cause.summary == "Missing null guard"
    assert response.usage.prompt_tokens == 21
    assert response.usage.completion_tokens == 13
    assert response.usage.total_tokens == 34
    assert response.metadata.provider == "openai"
    assert response.metadata.model == MODEL
    assert response.metadata.latency_seconds >= 0.0
    assert response.metadata.fallback_used is False
    assert response.raw_content == VALID_DIAGNOSIS


def test_valid_repair_plan_response_parses() -> None:
    provider = make_provider(lambda request: json_completion(VALID_PLAN))
    response = provider.generate_structured("plan the repair", RepairPlan)

    assert isinstance(response.parsed, RepairPlan)
    assert response.parsed.finding_id == "F-001"
    assert response.parsed.proposed_changes[0].file_path == "src/app.py"


def test_complete_structured_returns_dict_and_strips_code_fences() -> None:
    fenced = f"```json\n{json.dumps(VALID_DIAGNOSIS)}\n```"
    provider = make_provider(lambda request: completion_response(fenced))
    raw = provider.complete_structured("diagnose", DiagnosisReport.model_json_schema())
    assert raw["finding_id"] == "F-001"


# ---------------------------------------------------------------------------
# Request contract + redaction
# ---------------------------------------------------------------------------


def test_request_body_contract() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["headers"] = dict(request.headers)
        return json_completion(VALID_DIAGNOSIS)

    provider = make_provider(handler)
    provider.complete_structured(
        "diagnose", DiagnosisReport.model_json_schema(), max_tokens=321
    )

    body = captured["body"]
    assert body["model"] == MODEL
    assert body["temperature"] == 0
    assert body["stream"] is False
    assert body["max_tokens"] == 321
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0]["role"] == "system"
    assert "json schema" in body["messages"][0]["content"].lower()
    assert body["messages"][1]["role"] == "user"
    assert captured["headers"]["authorization"] == f"Bearer {API_KEY}"


def test_redaction_removes_secret_values_from_request_body() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["raw"] = request.content.decode("utf-8")
        return json_completion(VALID_DIAGNOSIS)

    github_token = "ghp_" + "A" * 36
    other_api_key = "sk-live-" + "b" * 32
    prompt = (
        f"Fix this code.\napi_key = '{other_api_key}'\n"
        f"GITHUB_TOKEN={github_token}\npassword = 'hunter2'\n"
        f"Authorization: Bearer abcdefghijklmnop\nconfigured={API_KEY}\n"
    )

    provider = make_provider(handler)
    provider.complete_structured(prompt, DiagnosisReport.model_json_schema())

    sent_user_message = captured["body"]["messages"][1]["content"]
    raw_body = captured["raw"]

    for secret in (github_token, other_api_key, "hunter2", "abcdefghijklmnop", API_KEY):
        assert secret not in sent_user_message
        assert secret not in raw_body
    assert "[REDACTED" in sent_user_message
    assert "Fix this code." in sent_user_message


def test_sanitize_context_excludes_paths_and_redacts_secrets() -> None:
    provider = make_provider(lambda request: json_completion(VALID_DIAGNOSIS))
    files = {
        "src/app.py": "token = 'ghp_" + "C" * 36 + "'\npassword = 'hunter2'\n",
        ".env": "DATABASE_PASSWORD=supersecret\n",
        "secrets/key.pem": "-----BEGIN PRIVATE KEY-----\nabc\n",
    }
    sanitized = provider.sanitize_context(files)

    assert ".env" not in sanitized
    assert "secrets/key.pem" not in sanitized
    assert "hunter2" not in sanitized["src/app.py"]
    assert "ghp_" not in sanitized["src/app.py"]


# ---------------------------------------------------------------------------
# Metadata, keys, retries
# ---------------------------------------------------------------------------


def test_audit_metadata_never_exposes_prompts_or_api_key() -> None:
    prompt = "CONFIDENTIAL-PROMPT-MARKER: fix the parser"
    provider = make_provider(lambda request: json_completion(VALID_DIAGNOSIS))
    provider.generate_structured(prompt, DiagnosisReport)

    audit = provider.audit_metadata()
    rendered = json.dumps(audit)

    assert "CONFIDENTIAL-PROMPT-MARKER" not in rendered
    assert API_KEY not in rendered
    assert API_KEY not in repr(provider)
    assert audit["provider"] == "openai"
    assert audit["model"] == MODEL
    assert audit["endpoint"] == ENDPOINT
    assert audit["requests"] == 1
    assert audit["prompt_tokens"] == 12
    assert audit["completion_tokens"] == 8
    assert audit["total_tokens"] == 20
    assert audit["token_budget"] > 0
    assert "messages" not in rendered
    assert "content" not in rendered


def test_bounded_retry_recovers_from_transient_500() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(500)
        return json_completion(VALID_DIAGNOSIS)

    provider = make_provider(handler, max_retries=1, retry_backoff_seconds=0.0)
    response = provider.generate_structured("diagnose", DiagnosisReport)

    assert len(calls) == 2
    assert response.metadata.retries_attempted == 1
    assert response.parsed.finding_id == "F-001"


def test_default_is_no_retry() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500)

    provider = make_provider(handler)
    with pytest.raises(ProviderFailureError):
        provider.generate_structured("diagnose", DiagnosisReport)
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# Engine wiring
# ---------------------------------------------------------------------------


def test_diagnosis_and_planning_engines_work_with_http_provider() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        system_message = body["messages"][0]["content"]
        if "DiagnosisReport" in system_message:
            return json_completion(VALID_DIAGNOSIS)
        return json_completion(VALID_PLAN)

    provider = make_provider(handler)
    finding = SimpleNamespace(
        id="F-001",
        rule_id="RULE-001",
        category="quality",
        title="Null dereference",
        severity="high",
        description="Possible None dereference",
        path=None,
        line_start=None,
    )

    diagnosis = DiagnosisEngine(provider).diagnose_finding(finding)
    assert isinstance(diagnosis, DiagnosisReport)
    assert diagnosis.finding_id == "F-001"

    plan = PlanningEngine(provider).create_repair_plan(diagnosis, finding)
    assert isinstance(plan, RepairPlan)
    assert plan.finding_id == "F-001"
    assert any(step.check_type == "diff_policy" for step in plan.verification_plan)
def test_repair_service_builds_provider_through_factory(tmp_path: Any) -> None:
    """Guard the application wiring: no model by default, real when configured."""
    from autofix_os.application.repair_service import RepairService
    from autofix_os.config.schema import AutoFixConfig

    default_service = RepairService(
        config=AutoFixConfig(),
        artifacts_dir=tmp_path / "artifacts-default",
        worktrees_dir=tmp_path / "worktrees-default",
    )
    # The runtime default is "no model": the deterministic test double is never
    # stood in unasked, and the no-model provider refuses to produce output.
    assert isinstance(default_service.llm_provider, NullLLMProvider)

    mock_service = RepairService(
        config=AutoFixConfig(llm=LLMConfig(provider="mock", model="mock-unit")),
        artifacts_dir=tmp_path / "artifacts-mock",
        worktrees_dir=tmp_path / "worktrees-mock",
    )
    # "mock" stays available, but only as an explicit opt-in.
    assert isinstance(mock_service.llm_provider, MockLLMProvider)

    consented = AutoFixConfig(
        llm=LLMConfig(
            provider="openai",
            model=MODEL,
            api_key=API_KEY,
            endpoint=ENDPOINT,
            data_sharing_consent=True,
        )
    )
    real_service = RepairService(
        config=consented,
        artifacts_dir=tmp_path / "artifacts-real",
        worktrees_dir=tmp_path / "worktrees-real",
    )
    assert isinstance(real_service.llm_provider, OpenAICompatibleProvider)

    unconsented = AutoFixConfig(
        llm=LLMConfig(
            provider="openai",
            model=MODEL,
            api_key=API_KEY,
            endpoint=ENDPOINT,
            data_sharing_consent=False,
        )
    )
    blocked_service = RepairService(
        config=unconsented,
        artifacts_dir=tmp_path / "artifacts-blocked",
        worktrees_dir=tmp_path / "worktrees-blocked",
    )
    # Construction must not fail: report-only runs never diagnose, so a bad
    # [llm] section must not block scanning. The gate fires on first use.
    with pytest.raises(PolicyViolationError):
        _ = blocked_service.llm_provider

