"""The real provider, over a real socket, against a loopback server.

The unit tests drive the adapter through an in-process ``httpx.MockTransport``.
This file exercises the same adapter over a REAL HTTP connection: a loopback
``http.server`` speaks the OpenAI-compatible ``/chat/completions`` shape and the
provider talks to it with ``httpx``. No vendor account, no outbound network and
no credential but a fake one.

What this proves, and what it does not: the request/response contract, the
redaction of the context, the schema instruction, the schema validation, the
typed error mapping and the consent gate are exercised over a real transport.
Vendor-specific behaviour (a real vendor's own quirks) is still unproven.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from autofix_os.domain.errors import PolicyViolationError
from autofix_os.llm.llm import OutputValidationError
from autofix_os.llm.openai_compat import (
    MalformedResponseError,
    OpenAICompatibleProvider,
)
from autofix_os.schemas.diagnosis import DiagnosisReport

#: A fake key. It is never a real credential and is not sent anywhere but the
#: loopback server.
FAKE_KEY = "test-key"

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


def _envelope(content: str) -> dict[str, Any]:
    """An OpenAI-compatible response envelope around *content*."""
    return {
        "id": "chatcmpl-loopback",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    }


class _Handler(BaseHTTPRequestHandler):
    """Records every request and answers with the server's canned body."""

    protocol_version = "HTTP/1.0"

    def do_POST(self) -> None:  # noqa: N802 - the http.server API
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        server = self.server
        server.requests.append(  # type: ignore[attr-defined]
            {
                "path": self.path,
                "headers": dict(self.headers),
                "body": json.loads(raw.decode("utf-8")) if raw else {},
            }
        )
        body = server.response_body  # type: ignore[attr-defined]
        self.send_response(server.status)  # type: ignore[attr-defined]
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        """Keep the test output quiet."""


@pytest.fixture()
def loopback() -> Iterator[ThreadingHTTPServer]:
    """A loopback HTTP server on an ephemeral port, shut down on exit."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []  # type: ignore[attr-defined]
    server.status = 200  # type: ignore[attr-defined]
    server.response_body = json.dumps(_envelope(json.dumps(VALID_DIAGNOSIS))).encode(
        "utf-8"
    )  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _provider(
    server: ThreadingHTTPServer, *, consent: bool = True
) -> OpenAICompatibleProvider:
    """A provider pointed at the loopback server."""
    host, port = server.server_address[:2]
    assert host == "127.0.0.1", "the test server must only listen on loopback"
    return OpenAICompatibleProvider(
        provider_name="custom",
        model="loopback-model",
        base_url=f"http://{host}:{port}/v1",
        api_key=FAKE_KEY,
        data_sharing_consent=consent,
    )


def test_the_request_carries_the_redacted_context_and_the_schema_instruction(
    loopback: ThreadingHTTPServer,
) -> None:
    """Over real HTTP: the body is the contract, and the secrets are gone."""
    provider = _provider(loopback)
    github_token = "ghp_" + "A" * 36
    api_key = "sk-live-" + "b" * 32
    prompt = f"Fix this.\nGITHUB_TOKEN={github_token}\napi_key = '{api_key}'\n"

    provider.complete_structured(prompt, DiagnosisReport.model_json_schema())

    assert len(loopback.requests) == 1  # type: ignore[attr-defined]
    request = loopback.requests[0]  # type: ignore[attr-defined]
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"

    system = request["body"]["messages"][0]
    user = request["body"]["messages"][1]
    assert system["role"] == "system"
    assert "The JSON object must match this JSON schema exactly" in system["content"]
    assert "finding_id" in system["content"]
    assert user["role"] == "user"
    # The context is carried, and the secrets in it are redacted.
    assert "Fix this." in user["content"]
    assert github_token not in user["content"]
    assert api_key not in user["content"]
    assert "[REDACTED]" in user["content"]


def test_the_response_is_parsed_and_schema_validated(
    loopback: ThreadingHTTPServer,
) -> None:
    """A real response is decoded and validated against the schema."""
    provider = _provider(loopback)

    response = provider.generate_structured("diagnose this finding", DiagnosisReport)

    assert isinstance(response.parsed, DiagnosisReport)
    assert response.parsed.finding_id == "F-001"
    assert response.metadata.provider == "custom"
    assert response.usage.total_tokens == 18
    assert provider.request_count == 1


def test_a_malformed_response_is_rejected_with_the_typed_error(
    loopback: ThreadingHTTPServer,
) -> None:
    """A broken completion is a typed rejection, not a silent success."""
    provider = _provider(loopback)

    loopback.response_body = b"not json at all"  # type: ignore[attr-defined]
    with pytest.raises(MalformedResponseError):
        provider.complete_structured("diagnose this finding", DiagnosisReport.model_json_schema())

    # JSON, but not the schema: a typed validation rejection. The schema is
    # enforced by ``generate_structured``; ``complete_structured`` only parses.
    loopback.response_body = json.dumps(_envelope(json.dumps({"finding_id": "F-001"}))).encode(
        "utf-8"
    )  # type: ignore[attr-defined]
    with pytest.raises(OutputValidationError):
        provider.generate_structured("diagnose this finding", DiagnosisReport)


def test_the_consent_gate_refuses_without_sending_a_request(
    loopback: ThreadingHTTPServer,
) -> None:
    """Without consent the provider refuses before the socket is used."""
    provider = _provider(loopback, consent=False)

    with pytest.raises(PolicyViolationError):
        provider.complete_structured("diagnose this finding", DiagnosisReport.model_json_schema())

    assert loopback.requests == []  # type: ignore[attr-defined]


def test_the_audit_metadata_never_contains_the_api_key(
    loopback: ThreadingHTTPServer,
) -> None:
    """The key is in the request header and nowhere else."""
    provider = _provider(loopback)

    provider.complete_structured("diagnose this finding", DiagnosisReport.model_json_schema())

    metadata = provider.audit_metadata()
    assert FAKE_KEY not in json.dumps(metadata)
    assert FAKE_KEY not in repr(provider)
    assert metadata["requests"] == 1
    assert metadata["provider"] == "custom"
