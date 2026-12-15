"""The opencode provider runs a host CLI with a scrubbed child environment.

The CLI is an operator-installed binary, but it is still a child process on this
host: it gets the allowlisted environment (no ``*_KEY``/``*TOKEN``/``AWS_*``/
``SSH*``), so a credential that happens to be exported cannot be picked up just
because the provider was selected.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from autofix_os.config.schema import LLMConfig
from autofix_os.llm import opencode
from autofix_os.llm.budget import PriceTable
from autofix_os.llm.contract import ProviderContractError
from autofix_os.llm.llm import BudgetConfig
from autofix_os.llm.opencode import OpenCodeCLIProvider


def _capture(
    monkeypatch: pytest.MonkeyPatch,
    stdout: str = '{"ok": 1}',
    stderr: str = "",
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def record_invocation(argv: Any, kwargs: dict[str, Any]) -> None:  # noqa: ANN401
        captured.update(kwargs)
        captured["argv"] = argv
        if "--file" in argv:
            prompt_path = Path(argv[argv.index("--file") + 1])
            captured["prompt_path"] = str(prompt_path)
            captured["prompt_content"] = prompt_path.read_text(encoding="utf-8")
            captured["prompt_exists_during_call"] = prompt_path.is_file()

    def fake_run(argv: Any, **kwargs: Any) -> SimpleNamespace:  # noqa: ANN401, ARG001
        record_invocation(argv, kwargs)
        return SimpleNamespace(returncode=0, stdout=stdout, stderr=stderr)

    class FakeProcess:
        def __init__(self) -> None:
            self.stdout = io.BytesIO(stdout.encode("utf-8"))
            self.stderr = io.BytesIO(stderr.encode("utf-8"))
            self.returncode = 0

        def wait(self, timeout: float | None = None) -> int:  # noqa: ARG002
            return self.returncode

        def terminate(self) -> None:
            captured["terminated"] = True
            self.returncode = -15

        def kill(self) -> None:
            captured["killed"] = True
            self.returncode = -9

    def fake_popen(argv: Any, **kwargs: Any) -> FakeProcess:  # noqa: ANN401
        record_invocation(argv, kwargs)
        return FakeProcess()

    monkeypatch.setattr(opencode.subprocess, "run", fake_run)
    monkeypatch.setattr(opencode.subprocess, "Popen", fake_popen)
    return captured


def test_provider_exposes_public_cost_accounting(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture(monkeypatch, stdout='{"ok": true}')
    provider = OpenCodeCLIProvider(
        model="test-model",
        data_sharing_consent=True,
        price_table=PriceTable.from_flat_rate(0.01),
    )
    assert provider.total_cost_cents == 0.0

    response = provider.generate_structured(
        "return a small JSON response",
        _LiveOpenCodePayload,
        budget=BudgetConfig(max_tokens=64, timeout_seconds=5, max_cost_cents=100.0),
    )

    assert response.parsed.ok is True
    assert response.usage.estimated_cost_cents > 0
    assert provider.total_cost_cents == pytest.approx(response.usage.estimated_cost_cents)
    assert captured["prompt_exists_during_call"] is True


def test_provider_cost_accounting_accumulates_across_completions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _capture(monkeypatch, stdout='{"ok": true}')
    provider = OpenCodeCLIProvider(
        model="test-model",
        data_sharing_consent=True,
        price_table=PriceTable.from_flat_rate(0.01),
    )
    budget = BudgetConfig(max_tokens=64, timeout_seconds=5, max_cost_cents=100.0)

    first = provider.generate_structured("first task", _LiveOpenCodePayload, budget=budget)
    second = provider.generate_structured("second task", _LiveOpenCodePayload, budget=budget)

    expected_total = first.usage.estimated_cost_cents + second.usage.estimated_cost_cents
    assert first.usage.estimated_cost_cents > 0
    assert second.usage.estimated_cost_cents > 0
    assert provider.total_cost_cents == pytest.approx(expected_total)
    assert provider.total_cost_cents > first.usage.estimated_cost_cents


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


@pytest.mark.parametrize(
    ("stdout", "stderr", "expected"),
    [
        ("", "", None),
        ("   \n", "", None),
        ("   \n", "OpenCode 1.2.3\n", "OpenCode 1.2.3"),
        ("\x1b[31mOpenCode 1.2.3\x1b[0m\n", "", "OpenCode 1.2.3"),
        ("\x00 \x1b[0m", "", None),
    ],
)
def test_version_probe_handles_empty_or_whitespace_output(
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
    stderr: str,
    expected: str | None,
) -> None:
    _capture(monkeypatch, stdout=stdout, stderr=stderr)
    provider = OpenCodeCLIProvider(data_sharing_consent=True)
    assert provider.version() == expected


def test_version_probe_rejects_oversized_output(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture(monkeypatch, stdout="v" * 5000)

    provider = OpenCodeCLIProvider(data_sharing_consent=True)

    assert provider.version() is None
    assert captured.get("killed") is True


def test_invoke_attaches_redacted_prompt_file_and_deletes_it_after_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-do-not-include")
    captured = _capture(monkeypatch)

    provider = OpenCodeCLIProvider(data_sharing_consent=True)
    provider._invoke("diagnose with sk-secret-do-not-include", 5.0, max_tokens=100)

    argv = captured["argv"]
    assert argv[1:6] == ["run", "--model", "default", "--format", "json"]
    assert "--file" in argv
    assert captured["prompt_exists_during_call"] is True
    assert "sk-secret-do-not-include" not in captured["prompt_content"]
    # The shared SECRET_PATTERNS contract deliberately uses one neutral marker.
    assert captured["prompt_content"] == "diagnose with [REDACTED]"
    assert captured.get("input") is None
    assert not Path(captured["prompt_path"]).exists()


@pytest.mark.parametrize("max_output_bytes", [0, -1, True, 1.5, "10"])
def test_provider_rejects_invalid_output_limit(max_output_bytes: Any) -> None:
    with pytest.raises(ValueError, match="max_output_bytes must be a positive integer"):
        OpenCodeCLIProvider(
            data_sharing_consent=True,
            max_output_bytes=max_output_bytes,
        )


@pytest.mark.parametrize(
    ("stdout", "stderr"),
    [
        ("x" * 11, ""),
        ("", "x" * 11),
        ("x" * 6, "y" * 5),
    ],
)
def test_invoke_kills_child_when_combined_output_exceeds_cap(
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
    stderr: str,
) -> None:
    captured = _capture(monkeypatch, stdout=stdout, stderr=stderr)

    provider = OpenCodeCLIProvider(
        data_sharing_consent=True,
        max_output_bytes=10,
    )
    with pytest.raises(ProviderContractError) as excinfo:
        provider._invoke("small prompt", 5.0, max_tokens=100)

    assert excinfo.value.reason.value == "output_too_large"
    assert captured.get("killed") is True


def test_parse_accepts_open_code_newline_delimited_text_events() -> None:
    provider = OpenCodeCLIProvider(data_sharing_consent=True)
    events = [
        {
            "type": "text",
            "part": {"id": "msg-part", "type": "text", "text": '{"ok":'},
        },
        {
            "type": "text",
            "part": {"id": "msg-part", "type": "text", "text": '{"ok": true}'},
        },
        {
            "type": "step_finish",
            "part": {"type": "step-finish", "reason": "stop"},
        },
    ]

    assert provider._parse("\n".join(json.dumps(event) for event in events)) == {"ok": True}


class _LiveOpenCodePayload(BaseModel):
    ok: bool


def test_call_history_redacts_prompt_before_retaining_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = OpenCodeCLIProvider(data_sharing_consent=True)
    monkeypatch.setattr(
        provider,
        "_invoke",
        lambda prompt, timeout, *, max_tokens: ({"ok": True}, '{"ok": true}'),
    )
    prompt = "Inspect this config; API key is sk-secret-do-not-include"

    response = provider.generate_structured(
        prompt,
        _LiveOpenCodePayload,
        budget=BudgetConfig(max_tokens=512, timeout_seconds=5),
    )

    assert response.parsed.ok is True
    retained_prompt = provider.call_history[-1]["prompt"]
    assert "sk-secret-do-not-include" not in retained_prompt
    # main's shared SECRET_PATTERNS contract emits one neutral marker.
    assert "[REDACTED]" in retained_prompt


@pytest.mark.skipif(
    os.environ.get("AUTOFIX_LIVE_OPENCODE_TESTS") != "1",
    reason="set AUTOFIX_LIVE_OPENCODE_TESTS=1 to run the authenticated OpenCode CLI test",
)
def test_opencode_cli_live_completion() -> None:
    executable = os.environ.get("REPOFIX_OPENCODE_BIN")
    model = os.environ.get("AUTOFIX_OPENCODE_MODEL")
    if not executable or not model:
        pytest.skip("the live lane did not discover a usable OpenCode executable/model")

    provider = OpenCodeCLIProvider(
        model=model,
        executable=executable,
        timeout_seconds=180,
        data_sharing_consent=True,
        price_table=PriceTable.from_config(LLMConfig()),
    )
    health = provider.health_check()
    assert health.ok, "OpenCode CLI did not report a usable version"

    response = provider.generate_structured(
        "Return exactly a JSON object with one field, ok, set to true. Do not include markdown.",
        _LiveOpenCodePayload,
        budget=BudgetConfig(max_tokens=512, timeout_seconds=180, max_cost_cents=100.0),
    )
    assert response.parsed.ok is True
    assert response.usage.total_tokens > 0
    assert response.metadata.provider == "opencode"
