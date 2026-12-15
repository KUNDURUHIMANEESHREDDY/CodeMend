"""Repair must not silently execute untrusted tests on the host."""

from __future__ import annotations

import pytest

from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import SandboxError
from autofix_os.sandbox import preflight
from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.preflight import (
    ContainerProbe,
    probe_container_sandbox,
    require_repair_sandbox,
)


def test_default_runtime_is_docker() -> None:
    assert AutoFixConfig().sandbox.runtime == "docker"


def test_explicit_process_runtime_is_allowed_and_reported() -> None:
    config = AutoFixConfig()
    config.sandbox.runtime = "process"
    assert require_repair_sandbox(config) == "process"


def test_docker_runtime_is_refused_when_the_runtime_is_not_usable(monkeypatch) -> None:
    monkeypatch.setattr(
        preflight,
        "probe_container_sandbox",
        lambda config: ContainerProbe(False, "The Docker daemon is not responding."),
    )
    with pytest.raises(SandboxError, match="not usable"):
        require_repair_sandbox(AutoFixConfig())


def test_docker_runtime_is_accepted_when_the_runtime_is_ready(monkeypatch) -> None:
    monkeypatch.setattr(
        preflight,
        "probe_container_sandbox",
        lambda config: ContainerProbe(True, "Docker runtime ready (image=python:3.11-slim)."),
    )
    assert require_repair_sandbox(AutoFixConfig()) == "docker"


def test_probe_names_each_missing_precondition(monkeypatch) -> None:
    config = AutoFixConfig()

    monkeypatch.setattr(ContainerSandboxBroker, "binary_available", lambda self: False)
    assert "not found" in probe_container_sandbox(config).detail

    monkeypatch.setattr(ContainerSandboxBroker, "binary_available", lambda self: True)
    monkeypatch.setattr(ContainerSandboxBroker, "is_available", lambda self: False)
    assert "daemon" in probe_container_sandbox(config).detail

    monkeypatch.setattr(ContainerSandboxBroker, "is_available", lambda self: True)
    monkeypatch.setattr(ContainerSandboxBroker, "image_present", lambda self, image=None: False)
    probe = probe_container_sandbox(config)
    assert probe.available is False
    assert "image" in probe.detail

    monkeypatch.setattr(ContainerSandboxBroker, "image_present", lambda self, image=None: True)
    probe = probe_container_sandbox(config)
    assert probe.available is True
    assert "ready" in probe.detail
