"""The opencode provider runs a host CLI with a scrubbed child environment.

The CLI is an operator-installed binary, but it is still a child process on this
host: it gets the allowlisted environment (no ``*_KEY``/``*TOKEN``/``AWS_*``/
``SSH*``), so a credential that happens to be exported cannot be picked up just
because the provider was selected.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from autofix_os.llm import opencode
from autofix_os.llm.llm import ProviderUnavailableError
from autofix_os.llm.opencode import OpenCodeCLIProvider


def _capture(monkeypatch: pytest.MonkeyPatch, stdout: str = '{"ok": 1}') -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_run(argv: Any, **kwargs: Any) -> SimpleNamespace:  # noqa: ANN401, ARG001
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(opencode.subprocess, "run", fake_run)
    return captured


def test_invoke_scrubs_credentials_from_the_child_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak-aws")
    monkeypatch.setenv("OPENAI_API_KEY", "leak-openai")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    captured = _capture(monkeypatch)

    provider = OpenCodeCLIProvider(data_sharing_consent=True)
    provider._invoke("prompt", 5.0, max_tokens=100)

    env = captured["env"]
    assert env["PATH"]
    for leaked in ("AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY", "SSH_AUTH_SOCK"):
        assert leaked not in env
    assert "leak-aws" not in " ".join(env.values())


def test_version_probe_scrubs_the_environment_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "leak-gh")
    captured = _capture(monkeypatch, stdout="1.2.3\n")

    provider = OpenCodeCLIProvider(data_sharing_consent=True)
    assert provider.version() == "1.2.3"
    assert "GITHUB_TOKEN" not in captured["env"]

def test_parse_opencode_newline_delimited_text_events() -> None:
    events = [
        {"type": "step_start", "sessionID": "ses_test", "timestamp": 1},
        {
            "type": "text",
            "sessionID": "ses_test",
            "timestamp": 2,
            "part": {"type": "text", "text": '{"ok": '},
        },
        {
            "type": "text",
            "sessionID": "ses_test",
            "timestamp": 3,
            "part": {"type": "text", "text": "true}"},
        },
        {
            "type": "step_finish",
            "sessionID": "ses_test",
            "timestamp": 4,
            "part": {"type": "step-finish", "reason": "stop"},
        },
    ]
    stdout = "\\n".join(json.dumps(event) for event in events)

    provider = OpenCodeCLIProvider(data_sharing_consent=True)

    assert provider._parse(stdout) == {"ok": True}


def test_parse_single_opencode_text_event() -> None:
    stdout = json.dumps(
        {
            "type": "text",
            "sessionID": "ses_test",
            "timestamp": 1,
            "part": {"type": "text", "text": '{"ok": true}'},
        }
    )
    provider = OpenCodeCLIProvider(data_sharing_consent=True)

    assert provider._parse(stdout) == {"ok": True}


def test_parse_opencode_event_stream_without_text_fails_closed() -> None:
    events = [
        {"type": "step_start", "sessionID": "ses_test", "timestamp": 1},
        {
            "type": "step_finish",
            "sessionID": "ses_test",
            "timestamp": 2,
            "part": {"type": "step-finish", "reason": "stop"},
        },
    ]
    stdout = "\\n".join(json.dumps(event) for event in events)
    provider = OpenCodeCLIProvider(data_sharing_consent=True)

    with pytest.raises(ProviderUnavailableError, match="no text completion"):
        provider._parse(stdout)
