"""``repofix doctor`` must report the provider adapter's health, not only its configuration.

A configuration that looks complete does not prove the provider is usable: the
``opencode`` CLI may not be installed at all, and a local endpoint may have no
API key by design. These tests drive the real adapters (no network request is
ever made) and assert that an unusable provider is downgraded to a warning
while a healthy provider stays ``ok``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from autofix_os.cli.doctor import check_llm_provider
from autofix_os.config.schema import AutoFixConfig, LLMConfig


def _config(**overrides: Any) -> AutoFixConfig:
    options: dict[str, Any] = {
        "provider": "opencode",
        "model": "unit-test-model",
        "data_sharing_consent": True,
    }
    options.update(overrides)
    return AutoFixConfig(llm=LLMConfig(**options))


def test_provider_whose_adapter_is_not_usable_is_reported_as_a_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The opencode CLI is missing: the adapter says so, so doctor must not say ok."""
    missing_cli = tmp_path / "no-such-opencode-binary"
    monkeypatch.setenv("REPOFIX_OPENCODE_BIN", str(missing_cli))

    result = check_llm_provider(_config())

    assert result.status == "warning"
    assert result.details is not None
    assert str(missing_cli) in result.details


def test_healthy_provider_is_still_reported_as_ok() -> None:
    """A complete, consented HTTP provider passes the adapter's own health check."""
    result = check_llm_provider(
        _config(
            provider="openai",
            api_key="sk-unit-test-key",
            endpoint="https://api.openai.com/v1",
        )
    )

    assert result.status == "ok"
    assert result.details is not None
    assert "ready" in result.details


def test_provider_that_cannot_be_built_is_a_warning_with_the_reason() -> None:
    """A provider the runtime cannot build is reported, not raised."""
    result = check_llm_provider(
        _config(provider="openai", api_key=None, endpoint="https://api.openai.com/v1")
    )

    assert result.status == "warning"
    assert "api_key" in result.message


def test_no_model_provider_is_still_reported_as_ok() -> None:
    """The deterministic --no-model path stays untouched."""
    result = check_llm_provider(_config(provider="none"))

    assert result.status == "ok"
