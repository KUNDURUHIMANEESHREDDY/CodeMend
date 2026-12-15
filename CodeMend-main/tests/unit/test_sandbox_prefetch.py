"""The controlled dependency prefetch, hardened.

The judging container denies network egress and has a read-only root
filesystem, so a repository whose test dependencies are not already in the
image cannot be judged there. The terminal production spec (section 7.1)
allows exactly this shape: "Deny network egress by default. If dependency
retrieval is required, use an explicit, limited policy or a controlled
prefetch/cache step."

The prefetch is that step, and it must never run repository-controlled code on
the host. A requirements file is pip's *options* file: handed to pip as
``--requirement``, a repository could name another index, turn TLS off, point
at a local path or a URL, or force an sdist to be prepared -- which runs the
package's build backend on the host, as the operator. So the dependency source
is parsed here, only strict ``name==version`` pins are accepted, the wheels
are resolved with ``--only-binary=:all:`` (no build backend ever runs), the
resolution happens for the *container's* platform, the resolver runs with the
project's environment allowlist (no inherited credentials), and the container
installs from a generated, hash-locked file.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from autofix_os.config.schema import AutoFixConfig
from autofix_os.sandbox.executor import ProcessExecutor
from autofix_os.sandbox.prefetch import (
    PrefetchError,
    UnsafeRequirementError,
    find_dependency_source,
    parse_requirements,
    prefetch_dependencies,
)
from autofix_os.scanners.broker import ExecutionResult

#: The platform the sandbox image runs on, not the host's.
MANYLINUX = "manylinux_2_17_x86_64"
PYTHON_VERSION = "3.11"


class _RecordingRunner:
    """Records the resolver argv and the environment it was given."""

    def __init__(self, *, exit_code: int = 0, stderr: str = "") -> None:
        self.calls: list[tuple[list[str], Path, dict[str, str]]] = []
        self.exit_code = exit_code
        self.stderr = stderr

    def __call__(
        self, argv: Sequence[str], cwd: Path, env: dict[str, str]
    ) -> ExecutionResult:
        args = [str(part) for part in argv]
        self.calls.append((args, Path(cwd), dict(env)))
        if self.exit_code == 0:
            # The resolver produced wheels: the lock is written from them.
            dest = Path(args[args.index("--dest") + 1])
            dest.mkdir(parents=True, exist_ok=True)
            for spec in args:
                if "==" in spec and not spec.startswith("-"):
                    name, _, version = spec.partition("==")
                    (dest / f"{name}-{version}-py3-none-any.whl").write_bytes(b"wheel")
        return ExecutionResult(
            exit_code=self.exit_code,
            stdout="",
            stderr=self.stderr,
            timed_out=False,
            duration_seconds=0.01,
            command=[str(part) for part in argv],
        )


class _NoRuntimeBroker:
    """A broker with no usable runtime.

    The prefetch resolves in a container by default; these tests drive the
    host path (the operator's explicit opt-in) because they assert on the
    resolution ARGV, not on a container run.
    """

    image = "autofix-sandbox:scanner-tools"

    def runtime_ready(self) -> tuple[bool, str]:
        return False, "no container runtime in this test"


def _resolve(
    repo: Path,
    wheelhouse: Path,
    runner: _RecordingRunner,
    **kwargs: Any,
) -> Any:
    return prefetch_dependencies(
        repo,
        wheelhouse,
        runner=runner,
        broker=kwargs.pop("broker", _NoRuntimeBroker()),
        allow_host=kwargs.pop("allow_host", True),
        platform=kwargs.pop("platform", MANYLINUX),
        python_version=kwargs.pop("python_version", PYTHON_VERSION),
        implementation=kwargs.pop("implementation", "cp"),
        abi=kwargs.pop("abi", "cp311"),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# The dependency source is parsed here, never handed to pip as a file
# ---------------------------------------------------------------------------


def test_a_strict_pin_is_accepted() -> None:
    """``name==version`` is the only form the prefetch resolves."""
    pins = parse_requirements("pytest==8.0.0\n# a comment\n\n", "requirements.txt")

    assert [(pin.name, pin.version) for pin in pins] == [("pytest", "8.0.0")]


@pytest.mark.parametrize(
    "line",
    [
        "--extra-index-url https://evil.example/simple",
        "--index-url https://evil.example/simple",
        "--find-links /tmp/evil",
        "--trusted-host evil.example",
        "--no-binary :all:",
        "-c /etc/pip.conf",
        "--pre",
        "-e .",
        "--editable ../other",
        "pkg @ https://evil.example/pkg.whl",
        "./local/path",
        "/abs/path",
        "name>=1.0",
        "name",
        "name==1.0; python_version < '3.11'",
    ],
)
def test_everything_but_a_strict_pin_is_refused(line: str) -> None:
    """The offending line is named: a repository cannot choose the syntax."""
    with pytest.raises(UnsafeRequirementError) as excinfo:
        parse_requirements(f"# header\n{line}\n", "requirements.txt")

    message = str(excinfo.value)
    assert "requirements.txt:2" in message
    assert line.strip()[:20] in message


def test_a_refused_line_is_an_error_with_a_name() -> None:
    """The refusal is a typed error, not a warning."""
    assert issubclass(UnsafeRequirementError, PrefetchError)


# ---------------------------------------------------------------------------
# The resolution: no build backend, the container's platform, no credentials
# ---------------------------------------------------------------------------


def test_the_repository_file_is_never_handed_to_pip(tmp_path: Path) -> None:
    """The repository's requirements file is not pip's options file."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    runner = _RecordingRunner()

    _resolve(repo, tmp_path / "wheelhouse", runner)

    argv = runner.calls[0][0]
    assert "--requirement" not in argv
    assert not any(str(repo / "requirements.txt") in part for part in argv)


def test_the_resolution_never_prepares_a_source_distribution(tmp_path: Path) -> None:
    """``--only-binary=:all:`` means no build backend ever runs."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    runner = _RecordingRunner()

    _resolve(repo, tmp_path / "wheelhouse", runner)

    argv = runner.calls[0][0]
    assert "--only-binary=:all:" in argv


def test_the_wheels_are_resolved_for_the_container(tmp_path: Path) -> None:
    """The target platform is the image's, not the host's."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    runner = _RecordingRunner()

    _resolve(repo, tmp_path / "wheelhouse", runner)

    argv = runner.calls[0][0]
    assert "--platform" in argv
    assert argv[argv.index("--platform") + 1] == MANYLINUX
    assert "--python-version" in argv
    assert argv[argv.index("--python-version") + 1] == PYTHON_VERSION
    assert "--implementation" in argv
    assert "--abi" in argv
    assert "pytest==8.0.0" in argv


def test_the_resolver_runs_without_the_operator_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The resolver gets the project's allowlist, not the operator's env."""
    monkeypatch.setenv("PIP_INDEX_URL", "https://evil.example/simple")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak")
    monkeypatch.setenv("OPENAI_API_KEY", "leak")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    runner = _RecordingRunner()

    _resolve(repo, tmp_path / "wheelhouse", runner)

    env = runner.calls[0][2]
    assert "PIP_INDEX_URL" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "OPENAI_API_KEY" not in env
    assert env.get("PATH")


def test_the_wheelhouse_is_emptied_before_the_resolution(tmp_path: Path) -> None:
    """A stale wheelhouse must not satisfy a requirement."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    stale = wheelhouse / "stale-1.0-py3-none-any.whl"
    stale.write_bytes(b"stale")

    _resolve(repo, wheelhouse, _RecordingRunner())

    assert not stale.exists()


def test_the_generated_file_is_hash_locked(tmp_path: Path) -> None:
    """The container installs from a generated, hash-locked file."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    wheelhouse = tmp_path / "wheelhouse"

    def _runner(argv: Sequence[str], cwd: Path, env: dict[str, str]) -> ExecutionResult:
        wheelhouse.mkdir(parents=True, exist_ok=True)
        (wheelhouse / "pytest-8.0.0-py3-none-any.whl").write_bytes(b"wheel")
        return ExecutionResult(
            exit_code=0,
            stdout="",
            stderr="",
            timed_out=False,
            duration_seconds=0.01,
            command=[str(part) for part in argv],
        )

    result = _resolve(repo, wheelhouse, _runner)

    lock = wheelhouse / result.lock_name
    assert lock.exists()
    text = lock.read_text(encoding="utf-8")
    digest = hashlib.sha256(b"wheel").hexdigest()
    assert "pytest==8.0.0" in text
    assert f"--hash=sha256:{digest}" in text
    # The manifest records what was resolved, for the audit trail.
    manifest = json.loads(
        (wheelhouse / result.manifest_name).read_text(encoding="utf-8")
    )
    assert manifest["source"] == "requirements.txt"
    assert manifest["files"][0]["sha256"] == digest
    assert manifest["platform"] == MANYLINUX


def test_a_resolution_failure_names_the_requirement(tmp_path: Path) -> None:
    """A failed resolution names the requirement and pip's own message."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("nosuchpackage==9.9\n", encoding="utf-8")
    runner = _RecordingRunner(
        exit_code=1,
        stderr=(
            "ERROR: Could not find a version that satisfies the requirement "
            "nosuchpackage==9.9 (from versions: none)"
        ),
    )

    with pytest.raises(PrefetchError) as excinfo:
        _resolve(repo, tmp_path / "wheelhouse", runner)

    message = str(excinfo.value)
    assert "nosuchpackage" in message
    assert "Could not find a version" in message


# ---------------------------------------------------------------------------
# The opt-in, and the host runtime's refusal
# ---------------------------------------------------------------------------


def test_the_prefetch_is_off_by_default() -> None:
    """Nothing is downloaded unless the operator asked for it."""
    config = AutoFixConfig()
    assert config.sandbox.prefetch_dependencies is False
    assert config.sandbox.prefetch_venv_mb == 256
    assert config.sandbox.prefetch_platform == MANYLINUX
    assert config.sandbox.prefetch_python_version == PYTHON_VERSION


def test_a_repository_with_nothing_to_resolve_says_so(tmp_path: Path) -> None:
    """No requirements and no pyproject is not an error."""
    repo = tmp_path / "repo"
    repo.mkdir()
    runner = _RecordingRunner()

    result = _resolve(repo, tmp_path / "wheelhouse", runner)

    assert result.status == "nothing-to-prefetch"
    assert "nothing to prefetch" in result.detail.lower()
    assert runner.calls == []


def test_the_host_runtime_refuses_to_pretend(tmp_path: Path) -> None:
    """The trusted-local runtime has no prefetched environment to offer."""
    from autofix_os.sandbox.prefetch import PrefetchedEnvironment

    environment = PrefetchedEnvironment(
        wheelhouse=tmp_path / "wheelhouse",
        source="requirements.txt",
        venv_root=tmp_path / "venv",
    )
    with pytest.raises(PrefetchError) as excinfo:
        ProcessExecutor().prepare_prefetched_environment(environment, tmp_path)

    message = str(excinfo.value).lower()
    assert "host" in message or "process" in message


def test_the_dependency_source_is_found(tmp_path: Path) -> None:
    """``requirements*.txt`` wins over ``pyproject.toml``."""
    (tmp_path / "requirements.txt").write_text("pytest==8.0.0\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    assert find_dependency_source(tmp_path) == "requirements.txt"

    other = tmp_path / "other"
    other.mkdir()
    (other / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    assert find_dependency_source(other) == "pyproject.toml"
