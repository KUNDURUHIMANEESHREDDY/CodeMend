"""Offline behavioral verifier tests; never start Docker or import PR code."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any

import pytest

from autofix_os.github.api import GitHubAPIError
from autofix_os.github.isolated_behavior import verify_isolated_behavior


def git(root: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, check=True, timeout=10,
    )
    return r.stdout.strip()


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, Any]:
    repos = []
    for i in (0, 1):
        root = tmp_path / f"repo{i}"
        root.mkdir()
        git(root, "init", "-q")
        (root / "app.py").write_text(f"number={i}\n", encoding="utf-8")
        git(root, "add", ".")
        git(root, "-c", "user.name=Tests", "-c",
            "user.email=tests@example.invalid", "commit", "-qm", "initial")
        repos.append((root, git(root, "rev-parse", "HEAD")))
    probe = tmp_path / "probe.py"
    probe.write_text("raise SystemExit(0)\n", encoding="utf-8")
    return dict(
        baseline_root=repos[0][0],
        baseline_sha=repos[0][1],
        changed_root=repos[1][0],
        changed_sha=repos[1][1],
        probe=probe,
        probe_sha256=hashlib.sha256(probe.read_bytes()).hexdigest(),
        image="python:3.13-slim",
    )


class FakeRunner:
    def __init__(self, exits: list[int | None]):
        self.calls: list[tuple[list[str], int]] = []
        self.exits = list(exits)

    def __call__(
        self, args: list[str], timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((args, timeout))
        if args[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(
                args, 0, stdout=b"sha256:" + b"a" * 64 + b"\n"
            )
        if args[:3] == ["docker", "rm", "-f"]:
            return subprocess.CompletedProcess(args, 0)
        assert args[:2] == ["docker", "run"]
        code = self.exits.pop(0)
        if code is None:
            raise subprocess.TimeoutExpired(args, timeout)
        return subprocess.CompletedProcess(args, code)


def test_default_is_read_only_and_makes_no_calls(inputs: dict[str, Any]) -> None:
    runner = FakeRunner([0, 20])
    result = verify_isolated_behavior(**inputs, runner=runner)
    assert result.status == "execution_not_authorized"
    assert result.comments_posted == 0 and runner.calls == []


def test_trusted_probe_observed_regression_and_isolation_flags(
    inputs: dict[str, Any],
) -> None:
    runner = FakeRunner([0, 20])
    result = verify_isolated_behavior(**inputs, execute=True, runner=runner)
    assert result.status == "trusted_probe_regression_observed"
    assert (result.baseline_exit, result.changed_exit) == (0, 20)
    assert result.image_id == "sha256:" + "a" * 64
    assert result.comments_posted == 0
    assert len(runner.calls) == 3
    for args, _ in runner.calls[1:]:
        assert "--network" in args and args[args.index("--network") + 1] == "none"
        assert "--read-only" in args and "--cap-drop" in args and "--pull" in args
        assert args[args.index("--user") + 1] == "65534:65534"
        assert args[-4:] == ["sha256:" + "a" * 64, "-I", "-B", "/trusted_probe.py"]
        assert len([x for x in args if "readonly" in x]) >= 2
        assert "/workspace" in " ".join(args)


def test_unrecognized_head_failure_is_inconclusive(inputs: dict[str, Any]) -> None:
    report = verify_isolated_behavior(**inputs, execute=True, runner=FakeRunner([0, 1]))
    assert report.status == "head_inconclusive"


def test_regression_does_not_exist_if_both_pass(inputs: dict[str, Any]) -> None:
    report = verify_isolated_behavior(**inputs, execute=True, runner=FakeRunner([0, 0]))
    assert report.status == "no_regression_observed_by_probe"


def test_baseline_must_pass_before_head_runs(inputs: dict[str, Any]) -> None:
    runner = FakeRunner([30, 20])
    report = verify_isolated_behavior(**inputs, execute=True, runner=runner)
    assert report.status == "baseline_not_passing"
    assert report.changed_exit is None
    assert len(runner.calls) == 2


def test_timeout_is_inconclusive_and_cleanup_attempted(inputs: dict[str, Any]) -> None:
    runner = FakeRunner([0, None])
    report = verify_isolated_behavior(**inputs, execute=True, runner=runner)
    assert report.status == "head_inconclusive"
    assert any(args[:3] == ["docker", "rm", "-f"] for args, _ in runner.calls)


def test_probe_digest_mismatch_refuses_before_docker(inputs: dict[str, Any]) -> None:
    runner = FakeRunner([0, 20])
    inputs["probe_sha256"] = "a" * 64
    with pytest.raises(ValueError, match="probe content"):
        verify_isolated_behavior(**inputs, execute=True, runner=runner)
    assert runner.calls == []


def test_cannot_use_probe_inside_untrusted_checkout(inputs: dict[str, Any]) -> None:
    probe = inputs["baseline_root"] / "app.py"
    inputs["probe"] = probe
    inputs["probe_sha256"] = hashlib.sha256(probe.read_bytes()).hexdigest()
    with pytest.raises(ValueError):
        verify_isolated_behavior(**inputs)


def test_fails_closed_on_wrong_base_sha(inputs: dict[str, Any]) -> None:
    inputs["baseline_sha"] = "0" * 40
    with pytest.raises(GitHubAPIError):
        verify_isolated_behavior(**inputs)


def test_fail_closed_when_docker_inspection_unavailable(inputs: dict[str, Any]) -> None:
    class Missing:
        def __call__(self, args: list[str], timeout: int) -> subprocess.CompletedProcess[bytes]:
            return subprocess.CompletedProcess(args, 1, stdout=b"")
    report = verify_isolated_behavior(**inputs, execute=True, runner=Missing())
    assert report.status == "container_unavailable"
