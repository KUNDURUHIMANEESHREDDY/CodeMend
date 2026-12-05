"""Controlled dependency prefetch: resolve a repository's dependencies on the host.

The judging container denies network egress and runs with a read-only root
filesystem, so a repository whose test dependencies are not already in the
image cannot be judged there. The terminal production spec (section 7.1)
allows exactly this shape: "Deny network egress by default. If dependency
retrieval is required, use an explicit, limited policy or a controlled
prefetch/cache step."

This module is that step, and it is written so that it can never run
repository-controlled code on the host:

* the dependency source is parsed **here**, never handed to pip as a file --
  a requirements file is pip's *options* file, and a repository could name
  another index, turn TLS off, point at a local path or a URL, or ask for an
  editable install;
* only strict ``name==version`` pins are accepted; every other form is
  refused with the offending line named;
* the wheels are resolved with ``--only-binary=:all:``, so no sdist is ever
  prepared and no build backend ever runs on the host;
* the resolution targets the *container's* platform, python version and ABI,
  not the host's;
* the resolver runs with the project's positive environment allowlist, so it
  inherits no credential, no ``PIP_*`` configuration and no cloud credential;
* the wheelhouse is operator-owned (never inside the target repository), is
  emptied at the start of every prefetch, and the resolution is recorded as a
  SHA256-locked file plus a manifest.

Nothing is downloaded unless the operator asked for it: the prefetch is
opt-in (``sandbox.prefetch_dependencies``) and is driven by the explicit
``autofix sandbox prefetch`` command.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from autofix_os.domain.errors import AutoFixError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.sandbox.container_broker import ContainerPolicy, ContainerSandboxBroker
from autofix_os.scanners.broker import ExecutionResult
from autofix_os.security.env import build_child_env
from autofix_os.security.path_safety import PathSafetyError, validate_repo_path

#: The requirements files that name a repository's dependencies.
REQUIREMENTS_GLOB = "requirements*.txt"

#: Where the wheelhouse is mounted inside the resolution container.
CONTAINER_WHEELHOUSE = "/wheelhouse"

#: The environment the resolution container gets: the positive allowlist's
#: essentials plus the operator's index. No PIP_* configuration, no tokens, no
#: cloud keys, no SSH agent -- the container reaches the index and nothing else.
CONTAINER_ENV_ALLOWLIST: tuple[str, ...] = (
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "TEMP",
    "TMP",
)

#: The project file that names a repository's dependencies.
PROJECT_FILE = "pyproject.toml"

#: The generated, hash-locked file the container installs from.
LOCK_FILE_NAME = "requirements.lock"

#: The manifest that records what was resolved (the audit trail).
MANIFEST_FILE_NAME = "prefetch-manifest.json"

#: A package name, as PEP 503 allows it.
_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: An exact version, without the characters a shell or a path would use.
_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+!-]*$")

#: The host resolver: an argv, the directory it runs in, and its environment.
Resolver = Callable[[Sequence[str], Path, dict[str, str]], ExecutionResult]

#: How long the host resolution may take.
RESOLVER_TIMEOUT_SECONDS = 900


class PrefetchError(AutoFixError):
    """A dependency resolution or installation that failed, by name.

    It is never swallowed: a judging run that cannot build the environment
    the operator asked for must not fall back to the image's own packages,
    because that would grade the patch against a different environment.
    """

    exit_code = ExitCode.SCANNER_OR_CHECK_FAILURE


class UnsafeRequirementError(PrefetchError):
    """A dependency line that is not a strict pin, named with its line."""


@dataclass(frozen=True)
class RequirementPin:
    """One strict dependency pin: a name and an exact version."""

    name: str
    version: str

    @property
    def spec(self) -> str:
        """The pin as pip sees it."""
        return f"{self.name}=={self.version}"


@dataclass(frozen=True)
class PrefetchResult:
    """What the prefetch resolved, and where it put it."""

    repo: Path
    wheelhouse: Path
    source: str
    status: str
    files: tuple[str, ...] = ()
    detail: str = ""
    #: The generated, hash-locked file the container installs from.
    lock_name: str = LOCK_FILE_NAME
    #: The manifest that records the resolution.
    manifest_name: str = MANIFEST_FILE_NAME
    #: Where the resolution ran: ``container`` (the normal path) or ``host``
    #: (the operator's explicit opt-in). A host resolution is a different
    #: claim, so the result, the manifest and the CLI output name it.
    resolved_on: str = "container"
    #: The package index the wheels were resolved from: the provenance of the
    #: bytes is part of the record.
    index_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo": str(self.repo),
            "wheelhouse": str(self.wheelhouse),
            "source": self.source,
            "status": self.status,
            "files": list(self.files),
            "detail": self.detail,
            "lock": str(self.wheelhouse / self.lock_name),
            "manifest": str(self.wheelhouse / self.manifest_name),
            "resolved_on": self.resolved_on,
            "index_url": self.index_url,
            "index_host": _index_host(self.index_url),
        }


@dataclass(frozen=True)
class PrefetchedEnvironment:
    """A resolved, offline-installable dependency set for one judging run.

    The wheelhouse is mounted read-only into the container. The virtualenv is
    created *inside* the container on a writable mount, so the interpreter and
    the wheels always match the container's platform.
    """

    wheelhouse: Path
    source: str
    #: The generated, hash-locked file the container installs from.
    lock_name: str = LOCK_FILE_NAME
    #: The host directory the virtualenv is created in. It is mounted writable
    #: into the container, so the environment survives the container that
    #: built it and the judging run can use it.
    venv_root: Path = Path(".")
    #: The writable area the environment needs, in bytes.
    min_bytes: int = 256 * 1024 * 1024
    container_wheelhouse: str = "/autofix-wheelhouse"
    container_venv: str = "/autofix-venv-store"

    @property
    def interpreter(self) -> str:
        """The interpreter the judging run must use."""
        return f"{self.container_venv}/bin/python"

    @property
    def lock_path(self) -> str:
        """The generated lock file, as the container sees it."""
        return f"{self.container_wheelhouse}/{self.lock_name}"

    def mounts(self) -> list[tuple[str, str, str]]:
        """The mounts the environment needs.

        The wheelhouse is mounted read-only: the container installs from it
        and never writes to it. The virtualenv area is a writable bind mount,
        not the noexec scratch space: the interpreter has to run there, and a
        noexec mount would break loading the C extensions of the installed
        packages.
        """
        return [
            (str(self.wheelhouse), self.container_wheelhouse, "ro"),
            (str(self.venv_root), self.container_venv, "rw"),
        ]

    def install_argv(self) -> list[str]:
        """The offline install command, run inside the container.

        The install never reaches the network: ``--no-index`` means pip may
        only use the wheelhouse, and ``--require-hashes`` means it may only
        install the exact files the host resolved.
        """
        return [
            self.interpreter,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--require-hashes",
            f"--find-links={self.container_wheelhouse}",
            "-r",
            self.lock_path,
        ]


def find_dependency_source(repo: Path) -> str | None:
    """The dependency source of *repo*: a requirements file or a project.

    ``requirements*.txt`` wins over ``pyproject.toml``: it is the explicit
    list of what the suite needs. ``None`` means the repository declares no
    dependencies to resolve.
    """
    repo = Path(repo)
    exact = repo / "requirements.txt"
    if exact.is_file():
        return exact.name
    requirements = sorted(p.name for p in repo.glob(REQUIREMENTS_GLOB) if p.is_file())
    if requirements:
        return requirements[0]
    if (repo / PROJECT_FILE).is_file():
        return PROJECT_FILE
    return None


def parse_requirements(text: str, source: str) -> tuple[RequirementPin, ...]:
    """Parse *text* into strict pins, refusing anything else.

    A requirements file is a command-line syntax. Handed to pip, a repository
    could name another index, turn TLS verification off, point at a local
    path or a URL, or ask for an editable install -- and any sdist it names
    would be *prepared* on this host, running the package's build backend as
    the operator. So only ``name==version`` pins are accepted, and every
    other form is refused with the offending line named.
    """
    pins: list[RequirementPin] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-"):
            raise UnsafeRequirementError(
                f"{source}:{number}: the option line {line!r} is refused: a "
                "dependency source may not carry pip options"
            )
        if "@" in line or "://" in line:
            raise UnsafeRequirementError(
                f"{source}:{number}: the direct reference {line!r} is refused: "
                "only name==version pins are resolved"
            )
        if line.startswith((".", "/", "~")) or (len(line) > 1 and line[1] == ":"):
            raise UnsafeRequirementError(
                f"{source}:{number}: the path requirement {line!r} is refused: "
                "only name==version pins are resolved"
            )
        if "==" not in line:
            raise UnsafeRequirementError(
                f"{source}:{number}: {line!r} is not a strict pin: only "
                "name==version is resolved"
            )
        name, _, version = line.partition("==")
        name = name.strip()
        version = version.strip()
        if not _NAME_PATTERN.match(name) or not _VERSION_PATTERN.match(version):
            raise UnsafeRequirementError(
                f"{source}:{number}: {line!r} is not a strict pin: only "
                "name==version is resolved"
            )
        pins.append(RequirementPin(name=name, version=version))
    return tuple(pins)


def parse_project(repo: Path) -> tuple[RequirementPin, ...]:
    """The strict pins a ``pyproject.toml`` project declares.

    The project itself is never built on the host: the container runs the
    repository's own code from the worktree. Only its third-party
    dependencies are resolved, and only when they are strict pins.
    """
    project = Path(repo) / PROJECT_FILE
    try:
        data = tomllib.loads(project.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PrefetchError(f"could not read {project}: {exc}") from exc
    section = data.get("project") or {}
    declared: list[str] = list(section.get("dependencies") or [])
    for group in (section.get("optional-dependencies") or {}).values():
        declared.extend(list(group or []))
    pins: list[RequirementPin] = []
    for index, entry in enumerate(declared, 1):
        pins.extend(
            parse_requirements(f"{entry}\n", f"{PROJECT_FILE}: dependency {index}")
        )
    return tuple(pins)


def _sha256(path: Path) -> str:
    """The SHA-256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize(name: str) -> str:
    """The canonical package name (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _wheel_identity(name: str) -> tuple[str, str]:
    """The package name and version a wheel file name carries."""
    stem = name.split("-")[0:2]
    if len(stem) == 2:
        return stem[0], stem[1]
    return (name, "")


def _empty_wheelhouse(wheelhouse: Path) -> None:
    """Empty the wheelhouse: a stale wheel must not satisfy a requirement."""
    if not wheelhouse.exists():
        return
    for entry in wheelhouse.iterdir():
        if entry.is_file():
            entry.unlink()
        else:  # pragma: no cover - the wheelhouse is a flat directory
            import shutil

            shutil.rmtree(entry, ignore_errors=True)


def _host_runner(argv: Sequence[str], cwd: Path, env: dict[str, str]) -> ExecutionResult:
    """Run the resolver on the host, with the project's environment allowlist.

    The resolver must not inherit the operator's environment: a ``PIP_*``
    variable, an index credential, a cloud key or an SSH agent would all
    travel with it. The allowlist is the project's positive list, the same one
    the sandboxed runners use.
    """
    args = [str(part) for part in argv]
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RESOLVER_TIMEOUT_SECONDS,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise PrefetchError(
            f"the dependency resolution of {cwd} timed out after "
            f"{RESOLVER_TIMEOUT_SECONDS}s"
        ) from exc
    except OSError as exc:
        raise PrefetchError(
            f"could not start the dependency resolver for {cwd}: {exc}"
        ) from exc
    return ExecutionResult(
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        timed_out=False,
        duration_seconds=0.0,
        command=args,
    )


def _output_message(returncode: int, output: str) -> str:
    """The resolver's own words about the failure."""
    text = (output or "").strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return f"the resolver exited with code {returncode}"
    return " ".join(lines[-3:])[:400]


def _resolve_on_host(
    pins: Sequence[RequirementPin],
    wheelhouse: Path,
    *,
    repo: Path,
    runner: Resolver | None = None,
    python: str | None = None,
    platform: str = "",
    python_version: str = "",
    implementation: str = "cp",
    abi: str = "cp311",
) -> tuple[int, str]:
    """Resolve the pins on the HOST -- the operator's explicit opt-in only.

    The host path resolves for the *target* platform, so the wheels are the
    ones the image can install, and it still refuses to prepare a source
    distribution: no build backend runs on the host either.
    """
    interpreter = python or sys.executable
    wheelhouse.mkdir(parents=True, exist_ok=True)
    argv = [
        interpreter,
        # -P keeps the working directory off sys.path: `python -m pip` would
        # otherwise import a repository-controlled pip.py as the operator.
        "-P",
        "-m",
        "pip",
        "download",
        "--only-binary=:all:",
        "--dest",
        str(wheelhouse),
        "--platform",
        platform,
        "--python-version",
        python_version,
        "--implementation",
        implementation,
        "--abi",
        abi,
        *(pin.spec for pin in pins),
    ]
    env = build_child_env()
    # A neutral cwd: the repository is untrusted input, never the place the
    # resolver is started from.
    result = (runner or _host_runner)(argv, wheelhouse, env)
    return (result.exit_code, (result.stderr or "") + (result.stdout or ""))


def _seal_wheelhouse(wheelhouse: Path, files: Sequence[Path]) -> None:
    """Make the resolved wheelhouse read-only for everyone after resolution."""
    if sys.platform == "win32":
        return  # Windows enforces access through ACLs, not POSIX modes
    for path in files:
        with contextlib.suppress(OSError):
            path.chmod(0o444)
    with contextlib.suppress(OSError):
        wheelhouse.chmod(0o755)


def write_lock(
    wheelhouse: Path,
    pins: Sequence[RequirementPin],
    files: Sequence[Path],
    *,
    index_url: str = "",
    resolved_at: str = "",
) -> Path:
    """Write the generated, hash-locked file the container installs from.

    The header records the provenance of the bytes: the index they came from,
    and when. A wheel without that record cannot be traced back to where it
    was fetched.
    """
    lines: list[str] = []
    if index_url:
        lines.append(
            f"# resolved from {index_url} (host {_index_host(index_url)})"
            + (f" at {resolved_at}" if resolved_at else "")
        )
    for path in sorted(files):
        name, version = _wheel_identity(path.name)
        digest = _sha256(path)
        lines.append(f"{_normalize(name)}=={version} --hash=sha256:{digest}")
    resolved = {line.split("==", 1)[0] for line in lines}
    for pin in pins:
        if _normalize(pin.name) not in resolved:
            raise PrefetchError(
                f"the resolver did not produce a wheel for {pin.spec}; the "
                "dependency cannot be installed offline"
            )
    lock = wheelhouse / LOCK_FILE_NAME
    lock.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lock


def write_manifest(
    wheelhouse: Path,
    *,
    repo: Path,
    source: str,
    platform: str,
    python_version: str,
    implementation: str,
    abi: str,
    files: Sequence[Path],
    resolved_on: str = "container",
    index_url: str = "",
) -> Path:
    """Record what was resolved, so the prefetch is auditable.

    The provenance of a wheel is "this index, over TLS, at this time", so the
    index and the moment are on the record, not just the file names.
    """
    manifest = {
        "repo": str(repo),
        "source": source,
        "platform": platform,
        "python_version": python_version,
        "implementation": implementation,
        "abi": abi,
        "resolved_at": datetime.now(UTC).isoformat(),
        # Where the bytes came from: the index URL and the host it points at.
        "index_url": index_url,
        "index_host": _index_host(index_url),
        # Where the resolution ran: the container is the normal path, the host
        # is the operator's explicit opt-in. A host resolution is a different
        # claim, so it is on the record.
        "resolved_on": resolved_on,
        "files": [
            {
                "name": path.name,
                "sha256": _sha256(path),
                "size": path.stat().st_size,
            }
            for path in sorted(files)
        ],
    }
    target = wheelhouse / MANIFEST_FILE_NAME
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return target


def prefetch_policy(network: str) -> ContainerPolicy:
    """The policy the RESOLUTION container runs under.

    The honest boundary, measured on this host: a Docker bridge does NOT
    restrict egress. The container can reach the package index -- it must, or
    nothing resolves -- and it can equally reach any other host the host can
    reach. The broker has no per-host restriction (no proxy, no network
    policy), so "the index and nothing else" is not something this code can
    promise, and promising it would be a claim nobody measured.

    What does bound the resolution container:

    * it carries no credentials: the environment is the project's positive
      allowlist, and the index URL is the only package-related variable in it;
    * it sees no host filesystem except the wheelhouse it fills;
    * its root filesystem is read-only, it runs non-root with every capability
      dropped, with no-new-privileges, and it is bounded in memory, CPU and
      processes;
    * it executes no repository code: the dependency source is parsed here, only
      strict ``name==version`` pins are handed to pip, and
      ``--only-binary=:all:`` means no source distribution is ever prepared.
      The remaining exposure is pip's own parser, not the repository's code.

    ``disabled`` is the only posture with no egress at all, and the prefetch
    refuses under it: a resolution that cannot reach an index is not a
    resolution. The JUDGING run keeps its own, network-denied policy.
    """
    mode = str(network or "disabled").strip().lower()
    if mode == "disabled":
        raise PrefetchError(
            "the prefetch needs egress to the package index, and "
            "sandbox.network = 'disabled' allows none: the container would have "
            "no way to resolve anything. Use sandbox.network = 'enabled' (a "
            "Docker bridge, which does NOT restrict egress to a host list), or "
            "resolve the dependencies yourself."
        )
    if mode == "enabled":
        network_mode = "bridge"
    else:
        raise PrefetchError(
            f"the network policy {network!r} is not implemented for the prefetch "
            "run: the container broker cannot restrict egress to a list of "
            "hosts, and unrestricted egress is not what an allowlist means. Use "
            "sandbox.network = 'enabled'."
        )
    return ContainerPolicy(
        network_mode=network_mode,
        read_only_root=True,
        cap_drop=["ALL"],
        security_opt=["no-new-privileges:true"],
    )


def _index_host(index_url: str) -> str:
    """The host an index URL points at."""
    if not index_url:
        return ""
    try:
        return urlparse(index_url).hostname or ""
    except ValueError:  # pragma: no cover - urlparse is very forgiving
        return ""


def _require_tls_index(index_url: str) -> None:
    """Refuse an index that is not served over TLS.

    A wheel is only as trustworthy as the connection it came over: the hash
    lock records what was FETCHED, so a downgraded fetch would be recorded as
    trusted. A local mirror is the one exception.
    """
    if not index_url:
        return
    parsed = urlparse(index_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        return
    if host in {"localhost", "127.0.0.1", "::1"}:
        return
    raise PrefetchError(
        f"the package index {index_url!r} is not served over TLS: the wheels "
        "would be fetched over a connection anyone on the path can rewrite. "
        "Use an https:// index URL."
    )


def _container_env(index_url: str = "") -> dict[str, str]:
    """The environment the resolution container gets.

    It is the project's positive allowlist, reduced to what the resolver needs,
// plus the operator's index. Nothing else travels: no ``PIP_*``
    configuration, no tokens, no cloud keys, no SSH agent.
    """
    base = build_child_env()
    env = {key: base[key] for key in CONTAINER_ENV_ALLOWLIST if key in base}
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_NO_INPUT"] = "1"
    if index_url:
        env["PIP_INDEX_URL"] = index_url
    return env


def _pip_download_argv(pins: Sequence[RequirementPin], dest: str) -> list[str]:
    """The pip invocation, run inside the container.

    The pins are ours: the repository's file was parsed here and is never handed
    to pip, so it cannot smuggle an option, a path or a URL into the command
    line. ``--only-binary=:all:`` means no source distribution is ever prepared,
// so no build backend runs anywhere.
    """
    return [
        "python",
        "-m",
        "pip",
        "download",
        "--only-binary=:all:",
        "--dest",
        dest,
        *(pin.spec for pin in pins),
    ]


def _resolve_in_container(
    pins: Sequence[RequirementPin],
    wheelhouse: Path,
    *,
    broker: ContainerSandboxBroker,
    policy: ContainerPolicy,
    image: str,
    index_url: str,
    timeout: int,
) -> tuple[int, str]:
    """Resolve *pins* inside a disposable container.

    The container sees the wheelhouse and nothing else: the target repository is
    not mounted, because the pins travel in the command line. The host only
    orchestrates -- it never runs pip and never fetches anything.
    """
    scratch = Path(tempfile.mkdtemp(prefix="autofix-prefetch-"))
    try:
        command = broker.build_docker_command(
            command=_pip_download_argv(pins, CONTAINER_WHEELHOUSE),
            cwd=scratch,
            env_overrides=_container_env(index_url),
            writable=True,
            mounts=[(str(wheelhouse), CONTAINER_WHEELHOUSE, "rw")],
            policy=policy,
            image=image or None,
        )
        return broker.run_captured(command, timeout=timeout)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def prefetch_dependencies(
    repo: Path,
    wheelhouse: Path,
    *,
    platform: str,
    python_version: str,
    implementation: str = "cp",
    abi: str = "cp311",
    broker: ContainerSandboxBroker | None = None,
    policy: ContainerPolicy | None = None,
    image: str = "",
    network: str = "disabled",
    index_url: str = "",
    allow_host: bool = False,
    runner: Resolver | None = None,
    python: str | None = None,
    timeout: int = RESOLVER_TIMEOUT_SECONDS,
) -> PrefetchResult:
    """Resolve *repo*'s dependencies into *wheelhouse*.

    The resolution runs in a disposable container: the host only orchestrates
    and never fetches a dependency. If no container runtime is usable the
    prefetch refuses, unless the operator explicitly allowed the host path
    (``allow_host``) -- and then the result, the manifest and the CLI output
    say that the resolution ran on the host.
    """
    try:
        validate_repo_path(Path(repo).resolve(), allowed_roots=[])
    except PathSafetyError as exc:
        raise PrefetchError(f"refusing to prefetch {repo}: {exc}") from exc
    repo = Path(repo).resolve()
    wheelhouse = Path(wheelhouse).resolve()
    if wheelhouse.is_relative_to(repo):
        # A wheelhouse inside the repository is a TOCTOU hole: the repository
        # could rewrite a wheel between the resolution and the install, and the
        # container would install what the repository put there.
        raise PrefetchError(
            f"refusing to write the wheelhouse inside the repository: {wheelhouse}. "
            "The repository could replace a wheel between the resolution and the "
            "install. Put the wheelhouse under the operator's data directory."
        )

    source = find_dependency_source(repo)
    if source is None:
        return PrefetchResult(
            repo=repo,
            wheelhouse=wheelhouse,
            source="",
            status="nothing-to-prefetch",
            detail=(
                "the repository declares no requirements*.txt and no pyproject.toml: "
                "there is nothing to prefetch"
            ),
        )

    if source.endswith(".txt"):
        pins = parse_requirements(
            (repo / source).read_text(encoding="utf-8"), source
        )
    else:
        pins = parse_project(repo)
    if not pins:
        return PrefetchResult(
            repo=repo,
            wheelhouse=wheelhouse,
            source=source,
            status="nothing-to-prefetch",
            detail=(
                f"{source} declares no dependency to resolve: there is nothing to "
                "prefetch"
            ),
        )

    # The wheelhouse is operator-owned and fresh: a stale wheel must never
    # satisfy a requirement.
    wheelhouse.mkdir(parents=True, exist_ok=True)
    # The resolution container runs as an unprivileged user, so the wheelhouse
    # has to be writable by it: it is a cache directory under the operator's
    # data dir, never anything else.
    with contextlib.suppress(OSError):  # a filesystem without POSIX modes
        wheelhouse.chmod(0o777)
    _empty_wheelhouse(wheelhouse)

    # The resolution runs in a disposable container. The host only orchestrates:
    # it never runs pip and never fetches a dependency.
    if broker is not None:
        container = broker
    elif image:
        container = ContainerSandboxBroker(image=image)
    else:
        container = ContainerSandboxBroker()
    ready, reason = container.runtime_ready()
    resolved_on = "container"
    _require_tls_index(index_url)
    if ready:
        returncode, output = _resolve_in_container(
            pins,
            wheelhouse,
            broker=container,
            policy=policy or prefetch_policy(network),
            image=image or container.image,
            index_url=index_url,
            timeout=timeout,
        )
    else:
        if not allow_host:
            raise PrefetchError(
                f"the prefetch needs a container runtime to resolve {source}: "
                f"{reason}. The host path is off by default; set "
                "sandbox.prefetch_on_host = true to resolve on the host instead."
            )
        # The operator's explicit opt-in: the host resolves. It is on the record.
        resolved_on = "host"
        returncode, output = _resolve_on_host(
            pins,
            wheelhouse,
            repo=repo,
            runner=runner,
            python=python,
            platform=platform,
            python_version=python_version,
            implementation=implementation,
            abi=abi,
        )
    if returncode != 0:
        raise PrefetchError(
            f"could not resolve the dependencies of {source} in {repo}: "
            f"{_output_message(returncode, output)}"
        )

    files = tuple(path for path in sorted(wheelhouse.iterdir()) if path.is_file())
    resolved_at = datetime.now(UTC).isoformat()
    write_lock(
        wheelhouse,
        pins,
        files,
        index_url=index_url,
        resolved_at=resolved_at,
    )
    write_manifest(
        wheelhouse,
        repo=repo,
        source=source,
        platform=platform,
        python_version=python_version,
        implementation=implementation,
        abi=abi,
        files=files,
        resolved_on=resolved_on,
        index_url=index_url,
    )
    # Resolution is over: nothing needs to write here again. The resolution
    # container ran as an unprivileged user, so the directory was world
    # writable; a local user could otherwise swap a wheel between now and the
    # judging install. The host has already hashed these exact files into the
    # lock, so a later substitution no longer matches it anyway.
    _seal_wheelhouse(wheelhouse, files)
    return PrefetchResult(
        repo=repo,
        wheelhouse=wheelhouse,
        source=source,
        status="resolved",
        resolved_on=resolved_on,
        index_url=index_url,
        files=tuple(path.name for path in files),
        detail=(
            f"resolved {len(files)} file(s) from {source} into {wheelhouse}; the "
            "judging container installs them with --no-index --require-hashes"
        ),
    )


def build_environment(
    result: PrefetchResult,
    venv_root: Path,
    min_bytes: int = 256 * 1024 * 1024,
) -> PrefetchedEnvironment:
    """The environment a judging run uses for a resolved *result*."""
    if result.status != "resolved":
        raise PrefetchError(
            f"there is no prefetched environment to build: {result.detail}"
        )
    venv_root = Path(venv_root).resolve()
    repo = Path(result.repo).resolve()
    if venv_root.is_relative_to(repo):
        # Same reason as the wheelhouse: the environment the judging run uses
        # must not be something the repository can rewrite.
        raise PrefetchError(
            f"refusing to build the prefetched environment inside the repository: "
            f"{venv_root}. Put it under the operator's data directory."
        )
    return PrefetchedEnvironment(
        wheelhouse=result.wheelhouse,
        source=result.source,
        lock_name=result.lock_name,
        venv_root=venv_root,
        min_bytes=min_bytes,
    )
