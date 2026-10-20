"""Build the sandbox image and prove the real container execution path.

The container path is only worth what it can be shown to do. These two
operations make it checkable on the host that runs it:

* :func:`build_sandbox_image` builds ``docker/sandbox-image/Dockerfile`` with
  the docker CLI. A missing CLI or an unreachable daemon is a named failure
  (exit 9), never a silent success and never a fallback build on the host.
* :func:`prove_sandbox` runs a repository's own test suite **inside** the
  container, through the same preflight and the same executor the repair
  uses, and reports what happened.

A successful proof is therefore evidence about the production path, not about
a parallel implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from autofix_os.config.schema import AutoFixConfig
from autofix_os.domain.errors import RepositoryError, SandboxError
from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.executor import build_executor
from autofix_os.sandbox.preflight import require_repair_sandbox
from autofix_os.security.path_safety import PathSafetyError, validate_repo_path

#: The image the operator builds once; the configuration defaults to it.
DEFAULT_IMAGE = "autofix-sandbox:scanner-tools"

#: Where the sandbox Dockerfile lives, relative to the repository root.
IMAGE_CONTEXT = Path("docker") / "sandbox-image"

#: The verdicts a proof can end in.
PROVEN = "proven"
SUITE_FAILED = "suite_failed"
SUITE_COULD_NOT_RUN = "suite_could_not_run"

#: pytest exit codes that mean "the suite ran and failed" (1) and "the suite
#: could not run at all": 2 (interrupted or a collection error), 3 (internal
#: error), 4 (usage error) and 5 (nothing collected). A collection error is
#: not a failing suite - it is usually the image missing the repository's
#: dependencies - and it proves nothing.
PYTEST_FAILED = 1
PYTEST_COULD_NOT_RUN = (2, 3, 4, 5)


@dataclass(frozen=True)
class SandboxProof:
    """What the proof observed on this host."""

    image: str
    runtime: str
    command: list[str]
    exit_code: int
    verdict: str
    detail: str
    timed_out: bool = False

    @property
    def proven(self) -> bool:
        """True only when the suite really ran inside the container and passed."""
        return self.verdict == PROVEN

    def to_dict(self) -> dict[str, object]:
        return {
            "image": self.image,
            "runtime": self.runtime,
            "command": list(self.command),
            "exit_code": self.exit_code,
            "verdict": self.verdict,
            "detail": self.detail,
            "timed_out": self.timed_out,
        }


def image_context_dir() -> Path:
    """The directory holding the sandbox Dockerfile."""
    return Path(__file__).resolve().parents[3] / IMAGE_CONTEXT


def repository_pytest_argv(test_dirs: Sequence[str]) -> list[str]:
    """The hardened pytest argv the repair and the verifier use.

    The repository's own pytest configuration is untrusted input: ``addopts``,
    ``python_files``, ``python_classes`` and ``python_functions`` are
    overridden so a patch cannot neuter the suite that grades it, and the
    test directory is named explicitly so ``testpaths`` cannot redirect the
    run.
    """
    return [
        "-m",
        "pytest",
        "-q",
        "-o",
        "addopts=",
        "-o",
        "python_files=test_*.py *_test.py",
        "-o",
        "python_classes=Test*",
        "-o",
        "python_functions=test*",
        *test_dirs,
    ]


def test_directories(repo: Path) -> list[str]:
    """The repository's own test directories, if it has any."""
    return [name for name in ("tests", "test") if (repo / name).is_dir()]


def validated_repo(repo: Path) -> Path:
    """Validate the repository the proof runs against.

    The proof executes the repository's own code, so the target is the trust
    boundary: a protected system location is refused, exactly as a scan
    refuses it.
    """
    try:
        return validate_repo_path(repo, allowed_roots=[])
    except PathSafetyError as exc:
        raise RepositoryError(
            f"Refusing to run the sandbox proof against {repo}: {exc}"
        ) from exc


def build_sandbox_image(image: str = DEFAULT_IMAGE, timeout: int = 1800) -> str:
    """Build the sandbox image with the docker CLI.

    A missing CLI or an unreachable daemon is a named failure with the
    sandbox exit code; a build that fails is a named failure too. There is
    no host-side fallback: the image exists so the container path can be
    exercised for real.
    """
    context = image_context_dir()
    dockerfile = context / "Dockerfile"
    if not dockerfile.exists():
        raise SandboxError(
            f"The sandbox Dockerfile is not available in this installation "
            f"({dockerfile}). Build the image yourself, or point --image at an "
            "image that already exists."
        )
    broker = ContainerSandboxBroker(image=image)
    ready, detail = broker.runtime_ready()
    if not ready:
        raise SandboxError(
            f"The sandbox image '{image}' cannot be built: {detail} "
            f"{broker.runtime_remediation()}"
        )
    returncode, output = broker.build_image(context=context, image=image, timeout=timeout)
    if returncode != 0:
        raise SandboxError(
            f"Building the sandbox image '{image}' failed (docker build exited "
            f"{returncode}): {output.strip()[-500:]}"
        )
    return image


def prove_sandbox(
    config: AutoFixConfig,
    repo: Path,
    image: str | None = None,
    timeout: int = 900,
) -> SandboxProof:
    """Run a repository's own test suite inside the container, for real.

    The path is the production one: the same fail-closed preflight, the same
    executor and the same hardened collection settings the repair uses. The
    verdict is ``proven`` only when the suite really ran inside the container
    and passed; a suite that fails inside the container is a failing suite,
    not a tooling error.
    """
    target = validated_repo(repo)
    if str(config.sandbox.runtime) == "process":
        # The proof is about the *container* path. Host execution is not a
        # proof of it, and reporting one as the other would be a lie.
        raise SandboxError(
            "The sandbox proof runs the container path, but sandbox.runtime is "
            "'process' (trusted-local host execution). Set sandbox.runtime = 'docker' "
            "to prove the container path."
        )
    directories = test_directories(target)
    if not directories:
        raise RepositoryError(
            f"Refusing to claim a sandbox proof for {target}: it has no test "
            "directory (tests/ or test/) to run."
        )
    if image:
        config.sandbox.docker_image = image
    # The same fail-closed preflight the repair uses: an unusable runtime is
    # refused, never silently replaced by host execution.
    require_repair_sandbox(config)
    executor = build_executor(config)
    command = list(executor.python_command(*repository_pytest_argv(directories)))
    result = executor.run(command, cwd=target, timeout=timeout, writable=True)

    if result.timed_out:
        return SandboxProof(
            image=config.sandbox.docker_image,
            runtime=executor.runtime,
            command=command,
            exit_code=result.exit_code,
            verdict=SUITE_FAILED,
            detail=f"the suite timed out after {timeout}s inside the container",
            timed_out=True,
        )
    if result.exit_code == 0:
        return SandboxProof(
            image=config.sandbox.docker_image,
            runtime=executor.runtime,
            command=command,
            exit_code=result.exit_code,
            verdict=PROVEN,
            detail=(
                "the repository's own test suite ran inside the container and passed"
            ),
        )
    output = (result.stderr or result.stdout or "").strip()
    last_line = output.splitlines()[-1] if output else "no output"
    if result.exit_code in PYTEST_COULD_NOT_RUN:
        # The suite never ran: a collection error (usually the image missing
        # the repository's dependencies), an interrupted run, a usage error
        # or nothing collected. That is neither a failing suite nor a proof.
        return SandboxProof(
            image=config.sandbox.docker_image,
            runtime=executor.runtime,
            command=command,
            exit_code=result.exit_code,
            verdict=SUITE_COULD_NOT_RUN,
            detail=(
                "the suite could not be collected inside the image (the image does "
                "not carry the repository's dependencies): " + last_line
            ),
        )
    return SandboxProof(
        image=config.sandbox.docker_image,
        runtime=executor.runtime,
        command=command,
        exit_code=result.exit_code,
        verdict=SUITE_FAILED,
        detail=(
            "the suite ran inside the container and failed (that is a failing "
            f"suite, not a tooling error): {last_line}"
        ),
    )
