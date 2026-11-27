"""Offline tests for isolated replay; fake Docker runner, no container required."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

from autofix_os.github.isolated_behavior import verify_isolated_behavior

IMAGE_SHA = "sha256:" + "a" * 64


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, timeout=12, check=True,
    )
    return result.stdout.strip()


def _repository(root: Path, content: str) -> tuple[Path, str]:
    root.mkdir()
    _git(root, "init", "-q")
    (root / "data.py").write_text(content, encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "-c", "user.name=Benchmark", "-c",
         "user.email=benchmark@example.invalid", "commit", "-qm", "snapshot")
    return root, _git(root, "rev-parse", "HEAD")


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, object]:
    old_root, old_sha = _repository(tmp_path / "before", "value = 'old'\n")
    new_root, new_sha = _repository(tmp_path / "after", "value = 'new'\n")
    script = tmp_path / "approved_probe.py"
    script.write_text("raise SystemExit(0)\n", encoding="utf-8")
    return {
        "baseline_root": old_root, "baseline_sha": old_sha,
        "changed_root": new_root, "changed_sha": new_sha,
        "probe": script,
        "probe_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
        "image": "python:3.13-slim",
    }


class FakeDocker:
    def __init__(
        self,
        exits: list[int] | None = None,
        *,
        inspect_exit: int = 0,
        timeout_at: int | None = None,
    ) -> None:
        self.exits = list(exits if exits is not None else [0, 20])
        self.inspect_exit = inspect_exit
        self.timeout_at = timeout_at
        self.calls: list[list[str]] = []

    def __call__(
        self, args: list[str], timeout: int
    ) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(args)
        if self.timeout_at == len(self.calls):
            raise subprocess.TimeoutExpired(args, timeout)
        if args[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(
                args, self.inspect_exit,
                stdout=(IMAGE_SHA + "\n").encode("ascii"),
            )
        return subprocess.CompletedProcess(args, self.exits.pop(0))


def test_preview_never_launches_container(inputs: dict[str, object]) -> None:
    runner = FakeDocker()
    result = verify_isolated_behavior(**inputs, runner=runner)
    assert result.status == "execution_not_authorized"
    assert result.comments_posted == 0
    assert runner.calls == []


def test_regression_requires_explicit_baseline_pass(inputs: dict[str, object]) -> None:
    runner = FakeDocker()
    result = verify_isolated_behavior(**inputs, runner=runner, execute=True)
    assert result.status == "trusted_probe_regression_observed"
    assert result.image_id == IMAGE_SHA
    assert (result.baseline_exit, result.changed_exit) == (0, 20)
    assert len(runner.calls) == 3
    for command in runner.calls[1:]:
        assert command[command.index("--network") + 1] == "none"
        assert command[command.index("--pull") + 1] == "never"
        assert command[command.index("--cap-drop") + 1] == "ALL"
        assert command[command.index("--security-opt") + 1] == "no-new-privileges"
        assert "--read-only" in command
        assert command[-4:] == [IMAGE_SHA, "-I", "-B", "/trusted_probe.py"]
        assert "--privileged" not in command
        assert "docker.sock" not in " ".join(command)
        assert "readonly" in " ".join(command)
    # Identical image and probe; only the mounted snapshot changes.
    assert runner.calls[1] != runner.calls[2]


def test_no_new_error_is_not_a_regression(inputs: dict[str, object]) -> None:
    result = verify_isolated_behavior(
        **inputs, runner=FakeDocker([0, 0]), execute=True,
    )
    assert result.status == "no_regression_observed_by_probe"


def test_baseline_failure_stops_before_head(inputs: dict[str, object]) -> None:
    runner = FakeDocker([30, 20])
    result = verify_isolated_behavior(**inputs, runner=runner, execute=True)
    assert result.status == "baseline_not_passing"
    assert result.changed_exit is None
    assert len(runner.calls) == 2


def test_unknown_head_failure_is_inconclusive(inputs: dict[str, object]) -> None:
    result = verify_isolated_behavior(
        **inputs, runner=FakeDocker([0, 33]), execute=True,
    )
    assert result.status == "head_inconclusive"


def test_timed_out_head_is_inconclusive(inputs: dict[str, object]) -> None:
    result = verify_isolated_behavior(
        **inputs, runner=FakeDocker(timeout_at=3), execute=True,
    )
    assert result.status == "head_inconclusive"
    assert result.changed_exit is None


def test_missing_image_does_not_run_probe(inputs: dict[str, object]) -> None:
    runner = FakeDocker(inspect_exit=1)
    result = verify_isolated_behavior(**inputs, runner=runner, execute=True)
    assert result.status == "container_unavailable"
    assert len(runner.calls) == 1


def test_modified_probe_content_fails_closed(inputs: dict[str, object]) -> None:
    inputs["probe_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="digest"):
        verify_isolated_behavior(**inputs)


def test_unverified_head_sha_fails_closed(inputs: dict[str, object]) -> None:
    inputs["changed_sha"] = "f" * 40
    with pytest.raises(Exception, match="HEAD|SHA|base"):
        verify_isolated_behavior(**inputs)


def test_untracked_checkout_fails_closed(inputs: dict[str, object]) -> None:
    root = inputs["baseline_root"]
    assert isinstance(root, Path)
    (root / "untracked.py").write_text("value = 1\n", encoding="utf-8")
    with pytest.raises(Exception, match="uncommitted|untracked"):
        verify_isolated_behavior(**inputs)


@pytest.mark.parametrize("bad_code", [0, 9, 100, 255])
def test_unsafe_regression_exit_code_rejected(
    inputs: dict[str, object], bad_code: int,
) -> None:
    with pytest.raises(ValueError, match="regression_exit"):
        verify_isolated_behavior(**inputs, regression_exit=bad_code)


@pytest.mark.parametrize("bad_image", ["--privileged", "../host", "img with spaces"])
def test_image_arg_injection_rejected(
    inputs: dict[str, object], bad_image: str,
) -> None:
    inputs["image"] = bad_image
    with pytest.raises(ValueError, match="image"):
        verify_isolated_behavior(**inputs)
