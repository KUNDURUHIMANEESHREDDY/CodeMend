"""Doctor diagnostic checks for AutoFix OS."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from autofix_os.audit.audit import (
    CHAIN_STATE_UNVERIFIABLE,
    MISSING_KEY_REASON,
    AuditAnchor,
    verify_chain_rows,
)
from autofix_os.audit.chain_key import KEY_ENV_VAR, chain_key_path
from autofix_os.config.paths import AppPaths
from autofix_os.config.schema import AutoFixConfig
from autofix_os.llm.contract import ProviderHealth
from autofix_os.llm.llm import NO_MODEL_PROVIDER
from autofix_os.llm.openai_compat import build_llm_provider
from autofix_os.sandbox.container_broker import ContainerSandboxBroker
from autofix_os.sandbox.preflight import probe_container_sandbox
from autofix_os.telemetry.logging import sanitize_terminal_string

CheckStatus = Literal["ok", "warning", "error", "skipped"]


@runtime_checkable
class _HealthReportingProvider(Protocol):
    """A provider adapter that can report its own readiness.

    The ``LLMProvider`` protocol has no health check, so doctor asks for the
    capability structurally instead of assuming every adapter has one.
    """

    def health_check(self) -> ProviderHealth: ...


@dataclass
class DiagnosticResult:
    category: str
    name: str
    status: CheckStatus
    message: str
    details: str | None = None
    remediation: str | None = None


def check_python_environment() -> DiagnosticResult:
    major, minor, micro = sys.version_info[:3]
    version_str = f"{major}.{minor}.{micro}"
    if major < 3 or (major == 3 and minor < 11):
        return DiagnosticResult(
            category="Runtime",
            name="Python",
            status="error",
            message=f"Unsupported Python version: {version_str}",
            remediation="AutoFix OS requires Python 3.11 or newer.",
        )
    return DiagnosticResult(
        category="Runtime",
        name="Python",
        status="ok",
        message=f"Python {version_str} ({sys.executable})",
    )


def check_git() -> DiagnosticResult:
    git_bin = shutil.which("git")
    if not git_bin:
        return DiagnosticResult(
            category="Version Control",
            name="Git",
            status="error",
            message="Git executable not found in PATH",
            remediation="Install Git (https://git-scm.com/) and ensure it is in your PATH.",
        )
    try:
        proc = subprocess.run(
            [git_bin, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        ver = proc.stdout.strip()
        return DiagnosticResult(
            category="Version Control",
            name="Git",
            status="ok",
            message=sanitize_terminal_string(ver),
        )
    except Exception as exc:
        return DiagnosticResult(
            category="Version Control",
            name="Git",
            status="error",
            message=f"Git check failed: {exc}",
        )


def check_container_runtime(config: AutoFixConfig) -> DiagnosticResult:
    """Report the actual repair-execution guarantee, not just Docker presence.

    ``process`` is an explicit trusted-local opt-in and is reported as a warning,
    never as isolation. ``docker`` is reported as PASS only when the runtime is
    genuinely usable, because every repository test, compiler and patch-tool
    command is routed through it.
    """
    runtime = str(config.sandbox.runtime)
    if runtime == "process":
        return DiagnosticResult(
            category="Sandbox",
            name="Repair Execution",
            status="warning",
            message="Process runtime explicitly selected: repository tests run on the host",
            details="This is not a hostile-code isolation boundary. Use only for trusted local repositories.",
            remediation="Set sandbox.runtime='docker' to run repository tests, compilers and patch tools in a disposable container.",
        )

    probe = probe_container_sandbox(config)
    if not probe.available:
        return DiagnosticResult(
            category="Sandbox",
            name="Repair Execution",
            status="error",
            message=f"sandbox.runtime=docker is not usable: {probe.detail}",
            details="Report-only scanning still works. Repair and independent verification refuse to execute repository tests on the host.",
            remediation=probe.remediation,
        )
    return DiagnosticResult(
        category="Sandbox",
        name="Repair Execution",
        status="ok",
        message="Container-backed execution is ready: repository code runs in a disposable container",
        details=f"{probe.detail} Network disabled, read-only root, capabilities dropped.",
    )

def check_derived_image(config: AutoFixConfig) -> DiagnosticResult:
    """Name the derived sandbox image, when the operator configured one.

    The derived image carries the repository's own dependencies next to the
    scanner tools, so the judging run needs no virtualenv, no bind mount and
    no writable environment area. A derived image that is not present is a
    named precondition failure, like the base image.
    """
    image = config.sandbox.derived_image
    if not image:
        return DiagnosticResult(
            category="Sandbox",
            name="Derived Sandbox Image",
            status="skipped",
            message="No derived sandbox image is configured.",
            details=(
                "The base image carries the scanner tools; a derived image would "
                "carry this repository's dependencies too."
            ),
            remediation="Build one with: autofix sandbox build-image --repo <path>",
        )
    broker = ContainerSandboxBroker(image=image)
    if not broker.binary_available():
        return DiagnosticResult(
            category="Sandbox",
            name="Derived Sandbox Image",
            status="skipped",
            message=(
                f"Docker CLI not found, so the derived sandbox image '{image}' "
                "cannot be checked."
            ),
            details="The Docker CLI is not on PATH; the image check needs it.",
            remediation="Install Docker and re-run doctor.",
        )
    if not broker.image_present():
        return DiagnosticResult(
            category="Sandbox",
            name="Derived Sandbox Image",
            status="error" if str(config.sandbox.runtime) != "process" else "warning",
            message=f"The derived sandbox image '{image}' is not present locally.",
            details=(
                "The judging run would fall back to the base image, where this "
                "repository's dependencies are missing."
            ),
            remediation="Build it with: autofix sandbox build-image --repo <path>",
        )
    return DiagnosticResult(
        category="Sandbox",
        name="Derived Sandbox Image",
        status="ok",
        message=f"The derived sandbox image '{image}' is present.",
        details=(
            "The judging run uses it: the scanner tools and this repository's "
            "dependencies travel in the image, with no virtualenv and no bind mount."
        ),
    )


def check_sandbox_image_digest(config: AutoFixConfig) -> DiagnosticResult:
    """Compare the local sandbox image with the digest the manifest anchors.

    The manifest pins the tool VERSIONS and the image's DIGEST. A tag can be
    moved; a digest cannot -- so the digest is what makes the manifest an
    anchor for the image and not only a parity control between the host's
    tools and the image's.
    """
    from autofix_os.domain.errors import ConfigurationError
    from autofix_os.sandbox.prove import manifest_image_digest

    image = str(config.sandbox.docker_image)
    try:
        expected = manifest_image_digest()
    except ConfigurationError as exc:
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Image Digest",
            status="error",
            message=f"The scanner version manifest does not anchor the sandbox image: {exc}",
            details=(
                "The manifest pins the tool versions; the image needs its digest "
                "too, so the build installs from the image the manifest names."
            ),
            remediation=(
                "Record the image's sha256 digest in scanner-versions.toml "
                "([image] sandbox_image_digest)."
            ),
        )
    broker = ContainerSandboxBroker(image=image)
    if not broker.binary_available():
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Image Digest",
            status="skipped",
            message=(
                f"Docker CLI not found, so the digest of '{image}' cannot be checked."
            ),
            details="The Docker CLI is not on PATH; the digest check needs it.",
            remediation="Install Docker and re-run doctor.",
        )
    seen = broker.image_digest(image)
    if seen is None:
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Image Digest",
            status="error",
            message=(
                f"The sandbox image '{image}' is not present locally, so its digest "
                "cannot be checked."
            ),
            details="Without the local image there is nothing to compare with the manifest.",
            remediation=(
                f"Build it with: autofix sandbox build (or: docker build -t {image} "
                "docker/sandbox-image)."
            ),
        )
    if seen != expected:
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Image Digest",
            status="error",
            message=(
                f"The sandbox image '{image}' has the digest {seen}, but "
                f"scanner-versions.toml anchors {expected}."
            ),
            details=(
                "The manifest anchors the image, not only the tool versions: the "
                "derived image is built FROM this digest, so a moved tag must not "
                "change what it installs."
            ),
            remediation=(
                "Rebuild the sandbox image and update [image] sandbox_image_digest "
                "in scanner-versions.toml deliberately, or restore the image the "
                "manifest names."
            ),
        )
    return DiagnosticResult(
        category="Sandbox",
        name="Sandbox Image Digest",
        status="ok",
        message=f"The sandbox image '{image}' is the one the manifest anchors ({expected}).",
        details=(
            "The build installs from this digest, so a moved tag cannot change what "
            "the derived image carries."
        ),
    )


def check_sandbox_image(config: AutoFixConfig) -> DiagnosticResult:
    """Name the configured sandbox image and say how to build it when missing.

    A missing image is a named precondition failure: repair and independent
    verification refuse to execute repository code without it. The check never
    suggests a silent downgrade to host execution. The explicit ``process``
    runtime does not need the image, so there the finding is a warning: the
    operator is told what is missing and how to build it, but the doctor does
    not fail a configuration that deliberately runs trusted code on the host.
    """
    image = str(config.sandbox.docker_image)
    required = str(config.sandbox.runtime) != "process"
    broker = ContainerSandboxBroker(image=image)
    if not broker.binary_available():
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Image",
            status="skipped",
            message=(
                f"Docker CLI not found, so the configured sandbox image '{image}' "
                "cannot be checked."
            ),
            details="The Docker CLI is not on PATH; the image check needs it.",
            remediation="Install Docker and re-run doctor.",
        )
    if not broker.image_present():
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Image",
            status="error" if required else "warning",
            message=f"The configured sandbox image '{image}' is not present locally.",
            details=(
                "Repair and independent verification refuse to execute repository code "
                "without it. This is a named precondition failure, never a silent "
                "downgrade to host execution."
                if required
                else "The configured runtime is 'process', so the image is not required "
                "for the current configuration."
            ),
            remediation=(
                f"Build it with: autofix sandbox build (or: docker build -t {image} "
                "docker/sandbox-image), then prove the path with: autofix sandbox "
                "prove --repo <path>"
            ),
        )
    return DiagnosticResult(
        category="Sandbox",
        name="Sandbox Image",
        status="ok",
        message=f"The configured sandbox image '{image}' is present.",
        details=(
            "The image is present; the container path itself is proven on demand "
            "with: autofix sandbox prove --repo <path>"
        ),
    )


def _resolved_version(binary: str, args: tuple[str, ...]) -> str | None:
    """First line of a tool's version command, sanitized for the terminal."""
    if not args:
        return None
    try:
        proc = subprocess.run(
            [binary, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except Exception:  # noqa: BLE001 - a broken tool must not abort doctor
        return None
    output = (proc.stdout or proc.stderr or "").strip().splitlines()
    return sanitize_terminal_string(output[0]) if output else None


def check_scanners(config: AutoFixConfig | None = None) -> list[DiagnosticResult]:
    """One diagnostic row per registered scanner, derived from the support matrix.

    The list is never hand-maintained: it comes from ``SCANNER_REGISTRY`` and
    ``matrix_entries()``, so a newly registered adapter appears automatically. A
    scanner that belongs to the default enabled set but is missing from PATH is
    an ``error`` (failure class), never merely a warning.
    """
    from autofix_os.scanners.matrix import (
        EXPERIMENTAL_SCANNER_IDS,
        SUPPORTED_SCANNER_IDS,
        matrix_entries,
    )
    from autofix_os.scanners.registry import SCANNER_REGISTRY, canonical_scanner_id, spec_for

    entries = {entry.scanner_id: entry for entry in matrix_entries()}
    configured_optional: set[str] = set()
    configured_required: set[str] = set()
    tool_paths: dict[str, str] = {}
    # The version the manifest pins for each tool; a tool that is not in the
    # manifest is "unpinned" (honest), never a mismatch.
    pinned_versions: dict[str, str] = {}
    try:
        from autofix_os.domain.errors import ConfigurationError
        from autofix_os.sandbox.prove import load_pinned_versions

        pinned_versions = load_pinned_versions()
    except (ConfigurationError, ImportError):
        pinned_versions = {}
    if config is not None:
        configured_optional = {canonical_scanner_id(name) for name in config.scanners.optional}
        configured_required = {
            canonical_scanner_id(name) for name in config.scanners.enabled
        } - configured_optional
        tool_paths = {
            canonical_scanner_id(key): value for key, value in config.scanners.tool_paths.items()
        }

    results: list[DiagnosticResult] = []
    for scanner_id in SCANNER_REGISTRY:
        spec = spec_for(scanner_id)
        if spec is None:
            continue
        entry = entries.get(scanner_id)
        display = spec.display_name or scanner_id
        in_matrix = scanner_id in SUPPORTED_SCANNER_IDS and (entry.supported if entry else True)
        is_experimental = scanner_id in EXPERIMENTAL_SCANNER_IDS or not in_matrix
        tier = "experimental" if is_experimental else "matrix"
        required_by_default = scanner_id in SUPPORTED_SCANNER_IDS
        required = required_by_default or scanner_id in configured_required
        needs_network = bool(spec.requires_network)
        declared_executable = spec.executable or ""
        executable = tool_paths.get(scanner_id) or declared_executable

        version: str | None = None
        if not executable:
            installed = True
            version = "builtin"
        else:
            binary = shutil.which(executable)
            installed = binary is not None
            if binary is not None:
                version = _resolved_version(binary, spec.version_args)

        details = (
            f"id={scanner_id}; tier={tier}; installed={installed}; "
            f"version={version or 'unknown'}; "
            f"pinned={pinned_versions.get(executable, 'unpinned')}; "
            f"required_by_default={required_by_default}; "
            f"required_for_run={required}; requires_network={needs_network}; "
            f"executable={declared_executable or 'builtin'}; category={spec.category}"
        )

        if installed:
            results.append(
                DiagnosticResult(
                    category="Scanners",
                    name=f"{display} ({scanner_id})",
                    status="ok",
                    message=f"available ({version or 'version unknown'})",
                    details=details,
                )
            )
            continue

        status: CheckStatus = "error" if required else "warning"
        remediation = (
            f"Install {display} and ensure `{executable}` is in PATH; it is required by the "
            "default scanner matrix."
            if required
            else f"Optional ({tier}): install {display}, or leave it out of scanners.enabled."
        )
        results.append(
            DiagnosticResult(
                category="Scanners",
                name=f"{display} ({scanner_id})",
                status=status,
                message=f"{display} ({executable}) not found in PATH",
                details=details,
                remediation=remediation,
            )
        )
    return results


def check_scanner_version_parity() -> list[DiagnosticResult]:
    """The host's scanner tools against the version manifest.

    A tool's version is part of its behaviour: the same repository scanned by
    two ruff versions produced a different finding set, so the host and the
    sandbox image must agree. A mismatch is a warning that names the tool,
    both versions and the command that fixes it; when everything matches,
    the check is quiet.
    """
    from autofix_os.domain.errors import ConfigurationError
    from autofix_os.sandbox.prove import (
        MANIFEST_NAME,
        compare_tool_version,
        load_pinned_versions,
        parse_tool_version,
    )

    try:
        pinned = load_pinned_versions()
    except ConfigurationError as exc:
        return [
            DiagnosticResult(
                category="Scanners",
                name="Scanner tool versions",
                status="warning",
                message=f"The scanner version manifest cannot be read: {exc}",
                remediation=(
                    f"Fix {MANIFEST_NAME} at the repository root, or reinstall the "
                    "tools it names."
                ),
            )
        ]

    results: list[DiagnosticResult] = []
    for tool, wanted in pinned.items():
        binary = shutil.which(tool)
        if binary is None:
            # The scanner rows already report a tool that is not installed.
            continue
        actual = parse_tool_version(_resolved_version(binary, ("--version",)) or "")
        if compare_tool_version(actual, wanted) != "mismatch":
            continue
        results.append(
            DiagnosticResult(
                category="Scanners",
                name=f"Scanner tool version: {tool}",
                status="warning",
                message=(
                    f"{tool} {actual or 'unknown'} is installed on the host, but "
                    f"{MANIFEST_NAME} pins {wanted}. The host and the sandbox image "
                    "must agree, or the finding set depends on the runtime."
                ),
                remediation=f"pip install {tool}=={wanted}",
            )
        )
    return results


def check_sandbox_writable_areas(config: AutoFixConfig) -> DiagnosticResult:
    """The container's writable areas: their sizes in force and the venv area.

    An operator can only tell whether a prefetched environment will fit by
    seeing the sizes the container actually gets, so the row states them - and
    says so plainly when the area is too small for a virtualenv.
    """
    from autofix_os.sandbox.container_broker import (
        MINIMUM_VENV_SIZE_MB,
        writable_area_problem,
        writable_area_summary,
    )
    from autofix_os.sandbox.executor import container_policy

    policy = container_policy(config)
    problem = writable_area_problem(policy)
    if problem is not None:
        return DiagnosticResult(
            category="Sandbox",
            name="Sandbox Writable Areas",
            status="error",
            message=problem,
            details=(
                "A prefetched environment is created in a virtualenv inside the "
                "container. An area that cannot hold it fails the run before it "
                "starts."
            ),
            remediation=(
                f"Raise sandbox.prefetch_venv_mb to at least {MINIMUM_VENV_SIZE_MB}."
            ),
        )
    return DiagnosticResult(
        category="Sandbox",
        name="Sandbox Writable Areas",
        status="ok",
        message=writable_area_summary(policy),
        details=(
            "The scratch areas refuse to execute code (noexec, nosuid); the "
            "prefetched environment's area does not, because the interpreter has "
            "to run there."
        ),
    )


def check_github_cli() -> DiagnosticResult:
    gh_bin = shutil.which("gh")
    if not gh_bin:
        return DiagnosticResult(
            category="GitHub",
            name="GitHub CLI (gh)",
            status="warning",
            message="GitHub CLI (gh) not found in PATH",
            remediation="Install GitHub CLI (https://cli.github.com/) to enable GitHub repo scanning and PR publishing.",
        )
    try:
        proc = subprocess.run(
            [gh_bin, "auth", "status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8,
            check=False,
        )
        output = proc.stdout + proc.stderr
        if proc.returncode == 0:
            # Extract logged in account line
            account_line = "Logged in"
            for line in output.splitlines():
                if "Logged in to" in line or "account" in line:
                    account_line = line.strip()
                    break
            return DiagnosticResult(
                category="GitHub",
                name="GitHub CLI (gh)",
                status="ok",
                message=sanitize_terminal_string(account_line),
            )
        else:
            return DiagnosticResult(
                category="GitHub",
                name="GitHub CLI (gh)",
                status="warning",
                message="GitHub CLI installed but not authenticated",
                remediation="Run `gh auth login` to authenticate with your GitHub account.",
            )
    except Exception as exc:
        return DiagnosticResult(
            category="GitHub",
            name="GitHub CLI (gh)",
            status="warning",
            message=f"Failed to check GitHub CLI status: {exc}",
        )


def check_state_and_storage(paths: AppPaths) -> list[DiagnosticResult]:
    results: list[DiagnosticResult] = []

    # 1. Config directory & file
    try:
        paths.config_dir.mkdir(parents=True, exist_ok=True)
        results.append(
            DiagnosticResult(
                category="Storage",
                name="Config Directory",
                status="ok",
                message=str(paths.config_dir),
            )
        )
    except Exception as exc:
        results.append(
            DiagnosticResult(
                category="Storage",
                name="Config Directory",
                status="error",
                message=f"Cannot write config dir: {exc}",
            )
        )

    # 2. Data directory & SQLite database
    try:
        paths.data_dir.mkdir(parents=True, exist_ok=True)
        paths.artifacts_dir.mkdir(parents=True, exist_ok=True)
        paths.worktrees_dir.mkdir(parents=True, exist_ok=True)

        # Test SQLite connection and WAL mode
        con = sqlite3.connect(str(paths.db_path))
        con.execute("PRAGMA journal_mode=WAL;")
        cur = con.execute("PRAGMA journal_mode;")
        journal_mode = cur.fetchone()[0]
        con.close()

        results.append(
            DiagnosticResult(
                category="Storage",
                name="State Database (SQLite WAL)",
                status="ok",
                message=f"{paths.db_path} (journal_mode={journal_mode})",
            )
        )
    except Exception as exc:
        results.append(
            DiagnosticResult(
                category="Storage",
                name="State Database (SQLite WAL)",
                status="error",
                message=f"Database initialization error: {exc}",
                remediation="Ensure the state data directory is writable by your user account.",
            )
        )

    return results


def check_audit_chain(paths: AppPaths) -> DiagnosticResult:
    """Verify the audit hash chain in the local state database.

    This is the reachable verification surface for the tamper-evident audit
    log: it reports the first event whose link or content no longer matches.
    Events written before the chain existed are counted and reported as
    unverifiable (a warning), never as a pass.
    """
    category = "Audit"
    name = "Audit Event Chain"
    if not paths.db_path.exists():
        return DiagnosticResult(
            category=category,
            name=name,
            status="skipped",
            message=f"No state database at {paths.db_path} yet.",
        )
    columns = (
        "id",
        "repository_id",
        "event_type",
        "timestamp",
        "actor",
        "details",
        "prev_hash",
        "entry_hash",
    )
    con: sqlite3.Connection | None = None
    anchors: dict[str, AuditAnchor] = {}
    try:
        con = sqlite3.connect(str(paths.db_path))
        if (
            con.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit_events'"
            ).fetchone()
            is None
        ):
            return DiagnosticResult(
                category=category,
                name=name,
                status="skipped",
                message="No audit_events table has been created yet.",
            )
        rows = con.execute(
            "SELECT id, repository_id, event_type, timestamp, actor, details, "
            "prev_hash, entry_hash FROM audit_events "
            "ORDER BY repository_id, timestamp, id"
        ).fetchall()
        # The anchor is the chain state recorded outside the event table: it
        # is what shows a deleted tail or a wiped table.
        if (
            con.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit_heads'"
            ).fetchone()
            is not None
        ):
            for repository_id, event_count, head_hash in con.execute(
                "SELECT repository_id, event_count, head_hash FROM audit_heads"
            ):
                anchors[str(repository_id)] = AuditAnchor(
                    repository_id=str(repository_id),
                    event_count=int(event_count),
                    head_hash=str(head_hash),
                )
    except sqlite3.Error as exc:
        return DiagnosticResult(
            category=category,
            name=name,
            status="warning",
            message=f"Could not read the audit chain: {exc}",
            remediation="Ensure the state database is readable by this user and not locked.",
        )
    finally:
        if con is not None:
            con.close()

    by_repository: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        record = dict(zip(columns, row, strict=False))
        by_repository.setdefault(str(record["repository_id"]), []).append(record)

    total = 0
    legacy = 0
    # A repository that has an anchor but no events left is exactly the wiped
    # case, so the anchored repositories are checked as well.
    for repository_id in sorted(set(by_repository) | set(anchors)):
        records = by_repository.get(repository_id, [])
        result = verify_chain_rows(
            records,
            repository_id=repository_id,
            anchor=anchors.get(repository_id),
        )
        total += result.event_count
        legacy += result.legacy_count
        if not result.ok:
            if result.state == CHAIN_STATE_UNVERIFIABLE:
                # A database that only holds pre-chain rows has no chain key
                # yet: the key is created with the first keyed event, so there
                # is nothing that could have been forged. That is a warning.
                # A keyed chain (or an anchor) without the key is a different
                # matter - a writer could have forged the links - and stays an
                # error.
                keyed = (
                    result.hashed_count > 0
                    or anchors.get(repository_id) is not None
                )
                return DiagnosticResult(
                    category=category,
                    name=name,
                    status="error" if keyed else "warning",
                    message=result.reason or MISSING_KEY_REASON,
                    details=(
                        "The chain is signed with a key that is not available, so the "
                        "audit log cannot be verified at all. This is not a pass."
                        if keyed
                        else "No keyed event has been written yet, so the chain key "
                        "does not exist yet either: it is created with the first "
                        "keyed event. These events predate the chain and cannot be "
                        "verified, but nothing could have been forged."
                    ),
                    remediation=(
                        f"Restore the chain key at {chain_key_path()} (or set "
                        f"{KEY_ENV_VAR}); without it the audit log cannot be verified."
                        if keyed
                        else "No action is needed: the chain key appears with the "
                        "first keyed event."
                    ),
                )
            if result.first_broken_event_id is None:
                location = "the recorded anchor"
            else:
                location = f"event {result.first_broken_event_id}"
            return DiagnosticResult(
                category=category,
                name=name,
                status="error",
                message=(
                    f"Audit chain broken for repository {repository_id} at "
                    f"{location}: {result.reason}"
                ),
                details=(
                    f"first_broken_index={result.first_broken_index} "
                    f"events={result.event_count} hashed={result.hashed_count}"
                ),
                remediation=(
                    "The audit log was edited, deleted or restored out of band. Treat the "
                    "database as untrusted and re-run from a clean state."
                ),
            )
    if legacy:
        return DiagnosticResult(
            category=category,
            name=name,
            status="warning",
            message=(
                f"{total} audit event(s) across {len(by_repository)} repository(ies); "
                f"{legacy} predate the hash chain and cannot be verified."
            ),
        )
    return DiagnosticResult(
        category=category,
        name=name,
        status="ok",
        message=(
            f"{total} audit event(s) across {len(by_repository)} repository(ies) "
            "form an intact hash chain."
        ),
    )


def check_llm_provider(config: AutoFixConfig) -> DiagnosticResult:
    """Report the configured provider's *adapter* health, not only its configuration.

    A configuration that looks complete does not prove the provider is usable:
    the ``opencode`` CLI may simply not be installed. The provider is therefore
    built exactly the way the runtime builds it (``build_llm_provider``) and
    asked for its own health. The adapters' health checks are offline -- no
    request is made -- and a provider that cannot even be built is a warning
    with the reason, never a crash.
    """
    llm_cfg = config.llm
    if llm_cfg.provider == NO_MODEL_PROVIDER:
        return DiagnosticResult(
            category="AI Provider",
            name="LLM Provider",
            status="ok",
            message=(
                "No model is configured (--no-model): no provider is contacted, no "
                "model output is fabricated, and repairs use deterministic fixers only."
            ),
            details="Set llm.provider to a real provider to enable model-assisted repair.",
        )

    if llm_cfg.provider == "mock":
        return DiagnosticResult(
            category="AI Provider",
            name="LLM Provider",
            status="warning",
            message="Configured provider: mock (the deterministic test double)",
            details=(
                "It fabricates diagnosis and plan output; it is not a model and is "
                "meant for tests. Set llm.provider to a real provider for "
                "model-assisted repair, or to none for a deterministic repair path."
            ),
        )

    try:
        provider = build_llm_provider(config)
    except Exception as exc:
        return DiagnosticResult(
            category="AI Provider",
            name="LLM Provider",
            status="warning",
            message=f"Provider '{llm_cfg.provider}' cannot be used: {exc}",
            remediation=(
                "Check llm.provider, llm.endpoint, llm.api_key and "
                "llm.data_sharing_consent in config.toml, then re-run doctor."
            ),
        )

    if not isinstance(provider, _HealthReportingProvider):
        return DiagnosticResult(
            category="AI Provider",
            name="LLM Provider",
            status="warning",
            message=f"Provider '{llm_cfg.provider}' exposes no health check",
            details="The adapter cannot prove it is usable, so it is not reported as ok.",
            remediation="Use a provider adapter that reports its own health.",
        )

    try:
        health = provider.health_check()
    except Exception as exc:
        return DiagnosticResult(
            category="AI Provider",
            name="LLM Provider",
            status="warning",
            message=f"Provider '{llm_cfg.provider}' health check failed: {exc}",
            remediation="Re-run doctor; if it persists, report the adapter failure.",
        )

    detail = f"provider={health.provider}; model={health.model}; {health.detail}"
    if not health.ok:
        return DiagnosticResult(
            category="AI Provider",
            name="LLM Provider",
            status="warning",
            message=f"Provider '{llm_cfg.provider}' is configured but not usable",
            details=detail,
            remediation="Fix the reported adapter problem, then re-run doctor.",
        )

    consent = "true" if llm_cfg.data_sharing_consent else "false"
    return DiagnosticResult(
        category="AI Provider",
        name="LLM Provider",
        status="ok",
        message=f"Provider '{llm_cfg.provider}' configured (model={llm_cfg.model}, consent={consent})",
        details=detail,
    )


def run_all_doctor_checks(config: AutoFixConfig, paths: AppPaths) -> list[DiagnosticResult]:
    results: list[DiagnosticResult] = []
    results.append(check_python_environment())
    results.append(check_git())
    results.append(check_container_runtime(config))
    results.append(check_sandbox_image(config))
    results.append(check_sandbox_image_digest(config))
    results.append(check_derived_image(config))
    results.append(check_sandbox_writable_areas(config))
    results.extend(check_scanners(config))
    results.extend(check_scanner_version_parity())
    results.append(check_github_cli())
    results.extend(check_state_and_storage(paths))
    results.append(check_audit_chain(paths))
    results.append(check_llm_provider(config))
    return results
