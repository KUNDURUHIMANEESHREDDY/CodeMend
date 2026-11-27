"""Explicit, sandboxed before/after behavioral probe for pinned Git snapshots.

No host-side repository-code execution, arbitrary shell commands, network,
GitHub writes, or model-generated review comments. The same digest-checked,
trusted probe is run on both versions. A positive result means only that this
probe reproduced its specific failure condition, not that all bugs were found.
"""
from __future__ import annotations

import contextlib
import hashlib
import re
import secrets
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from autofix_os.github.cross_file_review import _trusted_checkout

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@:-]{2,180}$")
_MAX_PROBE_BYTES = 16_384
_RUN_TIMEOUT = 40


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


def _validate_probe(path: Path, expected_sha256: str) -> Path:
    if not _SHA256.fullmatch(expected_sha256):
        raise ValueError("trusted probe SHA256 must be 64 lowercase hexadecimal digits")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_PROBE_BYTES:
        raise ValueError("probe must be a small, regular, trusted file")
    resolved = path.resolve(strict=True)
    if resolved.suffix != ".py":
        raise ValueError("behavior probe must be a Python script")
    if hashlib.sha256(resolved.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError("probe content does not match pinned SHA256")
    return resolved


def _process(args: list[str], timeout: int) -> subprocess.CompletedProcess[bytes]:
    if args[:3] == ["docker", "image", "inspect"]:
        return subprocess.run(args, capture_output=True, check=False, shell=False, timeout=timeout)
    # Untrusted container output never enters the host review process.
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
    execute: bool = False,
    regression_exit: int = 20,
    runner: Callable[[list[str], int], subprocess.CompletedProcess[bytes]] = _process,
) -> IsolatedProbeResult:
    """Compare an identical probe on two clean Git snapshots, Docker-only.

    An explicitly opted-in caller must supply a preloaded trusted image and a
    trusted, digest-pinned probe that returns 0 for pass and regression_exit
    only for its specific observed failure. Infrastructure errors fail closed.
    """
    start = time.monotonic()
    before = _trusted_checkout(baseline_root, baseline_sha)
    after = _trusted_checkout(changed_root, changed_sha)
    if baseline_sha.lower() == changed_sha.lower():
        raise ValueError("before and after commits must be distinct")
    script = _validate_probe(probe, probe_sha256)
    if script.is_relative_to(before) or script.is_relative_to(after):
        raise ValueError("trusted probe must live outside either untrusted checkout")
    if not _IMAGE.fullmatch(image):
        raise ValueError("image must be a concrete local Docker image reference")
    if not 10 <= regression_exit <= 99:
        raise ValueError("regression exit code must be 10 through 99")

    def result(status: str, old: int | None = None, new: int | None = None,
               image_id: str | None = None) -> IsolatedProbeResult:
        return IsolatedProbeResult(
            status, old, new, image_id, probe_sha256,
            round(time.monotonic() - start, 2),
        )

    if not execute:
        return result("execution_not_authorized")
    try:
        inspect = runner(["docker", "image", "inspect", "--format", "{{.Id}}", image], 12)
    except (OSError, subprocess.TimeoutExpired):
        return result("container_unavailable")
    image_id = (inspect.stdout or b"").decode("ascii", "replace").strip()
    if inspect.returncode != 0 or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        return result("container_unavailable")

    # Always pin to the already-local image ID, not an updateable tag.
    shared = [
        "docker", "run", "--rm", "--pull", "never",
        "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "64", "--memory", "256m", "--cpus", "1",
        "--user", "65534:65534",
        "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=32m",
        "--mount", f"type=bind,source={script},target=/trusted_probe.py,readonly",
        "--workdir", "/workspace", "--entrypoint", "python",
    ]

    def one_snapshot(root: Path) -> int | None:
        name = "autofix-probe-" + secrets.token_hex(8)
        command = [
            *shared, "--name", name,
            "--mount", f"type=bind,source={root},target=/workspace,readonly",
            image_id, "-I", "-B", "/trusted_probe.py",
        ]
        try:
            response = runner(command, _RUN_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired):
            # Best-effort cleanup if the Docker CLI disappears mid-run.
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                runner(["docker", "rm", "-f", name], 10)
            return None
        return response.returncode if response.returncode not in {125, 126, 127} else None

    old = one_snapshot(before)
    if old != 0:
        return result("baseline_not_passing", old, image_id=image_id)
    new = one_snapshot(after)
    if new == regression_exit:
        status = "trusted_probe_regression_observed"
    elif new == 0:
        status = "no_regression_observed_by_probe"
    else:
        status = "head_inconclusive"
    return result(status, old, new, image_id)
