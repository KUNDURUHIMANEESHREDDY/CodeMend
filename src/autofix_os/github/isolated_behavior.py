"""Opt-in, no-network Docker behavior oracle: trusted probe on two pinned snapshots.

No arbitrary shell commands, no host PR-code execution and no automatic comments.
A regression is observed ONLY when the same digest-checked probe passes at
baseline and returns its *designated regression exit code* at the PR head.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from autofix_os.github.cross_file_review import _trusted_checkout

_SHA = re.compile(r"^[0-9a-f]{64}$")
_IMAGE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/@:-]{2,180}$")
_MAX_PROBE_BYTES = 16_384
_MAX_RUN_SECONDS = 40


@dataclass(frozen=True)
class IsolatedProbeResult:
    status: str
    baseline_exit: int | None
    changed_exit: int | None
    image_id: str | None
    probe_sha256: str
    elapsed_seconds: float
    comments_posted: int = 0

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _validate_probe(path: Path, expected_digest: str) -> Path:
    if not _SHA.fullmatch(expected_digest):
        raise ValueError("expected trusted probe SHA256 must be 64 lowercase hex characters")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_PROBE_BYTES:
        raise ValueError("probe must be an existing, small, regular trusted file")
    resolved = path.resolve(strict=True)
    if resolved.suffix != ".py":
        raise ValueError("behavior probes must be Python scripts")
    actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
    if actual != expected_digest:
        raise ValueError("probe content changed; digest mismatch")
    return resolved


def _process(args: list[str], timeout: int) -> subprocess.CompletedProcess[bytes]:
    # Docker image inspection is trusted metadata. Probe stdout/stderr from
    # untrusted repository code are never captured by the host process.
    if args[:3] == ["docker", "image", "inspect"]:
        return subprocess.run(
            args, capture_output=True, check=False, shell=False, timeout=timeout,
        )
    return subprocess.run(
        args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=False, shell=False, timeout=timeout,
    )


def verify_isolated_behavior(
    *,
    baseline_root: Path,
    baseline_sha: str,
    changed_root: Path,
    changed_sha: str,
    probe: Path,
    probe_sha256: str,
    image: str,
    regression_exit: int = 20,
    execute: bool = False,
    runner: Callable[[list[str], int], subprocess.CompletedProcess[bytes]] = _process,
) -> IsolatedProbeResult:
    """Compare an identical trusted probe on two clean Git snapshots.

    Workloads run only within a restricted container if execute=True. A
    positive outcome demonstrates the behavior asserted by the chosen probe,
    not proof of all issues or general CodeRabbit-level correctness.
    """
    start = time.monotonic()
    before = _trusted_checkout(baseline_root, baseline_sha)
    after = _trusted_checkout(changed_root, changed_sha)
    script = _validate_probe(probe, probe_sha256)
    if not _IMAGE.fullmatch(image) or image.startswith(("-", ".")):
        raise ValueError("Docker image must be a concrete local image name or ID")
    if not 10 <= regression_exit <= 99:
        raise ValueError("regression_exit must be a distinct, controlled failure code 10..99")
    if not execute:
        return IsolatedProbeResult(
            "execution_not_authorized", None, None, None,
            probe_sha256, round(time.monotonic() - start, 2),
        )
    try:
        inspect = runner(["docker", "image", "inspect", "--format", "{{.Id}}", image], 12)
    except (OSError, subprocess.TimeoutExpired):
        return IsolatedProbeResult(
            "container_unavailable", None, None, None,
            probe_sha256, round(time.monotonic() - start, 2),
        )
    image_id = (inspect.stdout or b"").decode("ascii", "replace").strip()
    if inspect.returncode != 0 or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        return IsolatedProbeResult(
            "container_unavailable", None, None, None,
            probe_sha256, round(time.monotonic() - start, 2),
        )
    # Pin the run to the inspected image ID: a local tag could change.
    # --pull never prevents surprise downloads.
    # Restrictive host/container boundary. Probe itself must be user-trusted.
    base = [
        "docker", "run", "--rm", "--pull", "never",
        "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "64", "--memory", "256m", "--cpus", "1",
        "--user", "65534:65534",
        "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=32m",
        "--mount", f"type=bind,source={script},target=/trusted_probe.py,readonly",
        "--workdir", "/workspace",
        "--entrypoint", "python",
    ]

    def run_snapshot(root: Path) -> int | None:
        command = [
            *base,
            "--mount", f"type=bind,source={root},target=/workspace,readonly",
            image_id, "-I", "-B", "/trusted_probe.py",
        ]
        try:
            result = runner(command, _MAX_RUN_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.returncode

    old = run_snapshot(before)
    if old != 0:
        return IsolatedProbeResult(
            "baseline_not_passing", old, None, image_id,
            probe_sha256, round(time.monotonic() - start, 2),
        )
    new = run_snapshot(after)
    if new == regression_exit:
        status = "trusted_probe_regression_observed"
    elif new == 0:
        status = "no_regression_observed_by_probe"
    else:
        status = "head_inconclusive"
    return IsolatedProbeResult(
        status, old, new, image_id,
        probe_sha256, round(time.monotonic() - start, 2),
    )
