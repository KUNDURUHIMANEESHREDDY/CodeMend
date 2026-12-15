"""Provider-enforced structured output is opt-in and falls back safely.

``json_object`` only asks the provider to return *some* JSON object; the schema
is enforced client-side afterwards. When the provider supports it, an operator
can request strict ``json_schema`` enforcement instead. The default must stay
``json_object`` so OpenAI-compatible servers that do not implement
``json_schema`` keep working.
"""

from __future__ import annotations

from typing import Any

from autofix_os.llm.openai_compat import OpenAICompatibleProvider

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"finding_id": {"type": "string"}},
    "required": ["finding_id"],
    "additionalProperties": False,
}


def _provider(**kwargs: Any) -> OpenAICompatibleProvider:
    options: dict[str, Any] = {
        "provider_name": "openai",
        "model": "test-model",
        "base_url": "http://127.0.0.1:9/v1",
        "api_key": "test-key",
        "data_sharing_consent": True,
    }
    options.update(kwargs)
    return OpenAICompatibleProvider(**options)


def test_default_json_mode_stays_json_object() -> None:
    payload = _provider()._payload("prompt", SCHEMA, 100)
    assert payload["response_format"] == {"type": "json_object"}


def test_strict_schema_mode_sends_the_schema_to_the_provider() -> None:
    payload = _provider(json_schema=True)._payload("prompt", SCHEMA, 100)
    response_format = payload["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"] == SCHEMA


def test_strict_schema_mode_without_a_schema_is_still_json_object() -> None:
    payload = _provider(json_schema=True)._payload("prompt", None, 100)
    assert payload["response_format"] == {"type": "json_object"}
