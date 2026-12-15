"""The prefetch's network posture, per configured value.

A Docker bridge does not restrict egress: the resolution container may reach
the package index (it must) and also any other host the host can reach. The
broker cannot restrict egress to a list of hosts, so the posture is stated
honestly: ``enabled`` is an unrestricted bridge, and ``disabled`` -- the only
posture with no egress at all -- refuses the prefetch outright rather than
resolving nothing.
"""

from __future__ import annotations

import os

import pytest

from autofix_os.sandbox.prefetch import (
    PrefetchError,
    _container_env,
    prefetch_policy,
)


def test_the_enabled_posture_is_an_unrestricted_bridge() -> None:
    """What the container gets when the operator enables the network."""
    policy = prefetch_policy("enabled")

    assert policy.network_mode == "bridge"
    # The rest of the containment does not depend on the network.
    assert policy.read_only_root is True
    assert policy.user == "1000:1000"
    assert policy.cap_drop == ["ALL"]
    assert "no-new-privileges:true" in policy.security_opt
    assert policy.memory_limit
    assert policy.cpu_limit
    assert policy.pids_limit > 0


def test_the_disabled_posture_refuses_the_prefetch() -> None:
    """No egress means no resolution: the prefetch says so instead of pretending."""
    with pytest.raises(PrefetchError) as excinfo:
        prefetch_policy("disabled")

    message = str(excinfo.value)
    assert "disabled" in message
    assert "index" in message


def test_the_allowlist_posture_is_refused_by_name() -> None:
    """The broker cannot restrict egress to a list, so that value is not offered."""
    with pytest.raises(PrefetchError) as excinfo:
        prefetch_policy("allowlist")

    message = str(excinfo.value)
    assert "allowlist" in message
    assert "not implemented" in message


def test_the_container_gets_the_index_url_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The index travels; the operator's credentials and PIP_* config do not."""
    monkeypatch.setenv("PIP_INDEX_URL", "https://operator.example/simple")
    monkeypatch.setenv("PIP_EXTRA_INDEX_URL", "https://operator.example/extra")
    monkeypatch.setenv("PIP_CONFIG_FILE", "/etc/pip.conf")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak")
    monkeypatch.setenv("OPENAI_API_KEY", "leak")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("HOME", os.path.expanduser("~"))

    env = _container_env("https://pypi.example/simple")

    assert env["PIP_INDEX_URL"] == "https://pypi.example/simple"
    assert "PIP_EXTRA_INDEX_URL" not in env
    assert "PIP_CONFIG_FILE" not in env
    for key in env:
        assert "TOKEN" not in key.upper()
        assert "SECRET" not in key.upper()
        assert "AWS" not in key.upper()
        assert "SSH" not in key.upper()
        assert "KEY" not in key.upper()


def test_an_index_without_tls_is_refused() -> None:
    """A wheel is only as trustworthy as the connection it came over."""
    from autofix_os.sandbox.prefetch import _require_tls_index

    with pytest.raises(PrefetchError) as excinfo:
        _require_tls_index("http://pypi.example/simple")

    assert "TLS" in str(excinfo.value)
    # A local mirror is the one exception.
    _require_tls_index("http://localhost:8000/simple")
    _require_tls_index("https://pypi.example/simple")
