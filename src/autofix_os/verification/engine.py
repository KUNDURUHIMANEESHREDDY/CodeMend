"""Independent verification engine.

The engine never trusts the component that produced a patch. It rebuilds the
candidate state in a *fresh* disposable worktree from the recorded base commit,
applies the persisted patch, and runs checks against that reconstruction:

* patch integrity (SHA-256 vs the persisted artifact);
* base commit freshness;
* diff policy, protected-file/deletion rules and unexpected-file detection;
* syntax compilation;
* the repository's existing test suite, compared with a baseline run of
  the same suite on the pristine base commit (pre-existing failures are
  recorded as such instead of failing the gate);
* a rescan with the scanner that raised the finding;
* a secret rescan, ignoring findings that already existed at the base commit;
* a broader high-signal rescan for newly introduced high/critical findings.

Only :class:`~autofix_os.verification.gate` may decide the final status. A
skipped or inconclusive required check can never produce ``verified``.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import shutil
import stat
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from autofix_os.artifacts.registry import ArtifactRegistry, compute_sha256
from autofix_os.audit.audit import record_event
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    Patch,
    PatchArtifact,
    RepairAttempt,
    RepairTask,
    Repository,
)
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.db.models import (
    VerificationCheck as VerificationCheckORM,
)
from autofix_os.domain.errors import VerificationFailureError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.orchestration.state_machine import can_transition, transition
from autofix_os.patching.diff_policy import DiffPolicy, DiffPolicyViolationError
from autofix_os.patching.patcher import apply_unified_diff
from autofix_os.repository.git_adapter import (
    create_worktree,
    get_head_sha,
    normalize_patch_diff,
    remove_worktree,
)
from autofix_os.sandbox.executor import build_executor
from autofix_os.sandbox.prefetch import (
    PrefetchedEnvironment,
    PrefetchError,
    find_dependency_source,
)
from autofix_os.sandbox.preflight import require_repair_sandbox
from autofix_os.sandbox.seam import scanner_seam_scope
from autofix_os.scanners.adapter import (
    ScannerResult,
    ScannerStatus,
    normalize_severity,
    severity_rank,
)
from autofix_os.scanners.broker import run_command
from autofix_os.scanners.registry import build_scanner, select_scanners
from autofix_os.scanners.secrets_adapter import SecretsAdapter
from autofix_os.security.binary_policy import binary_change_violation
from autofix_os.security.path_safety import path_is_protected
from autofix_os.telemetry.logging import get_logger, sanitize_terminal_string
from autofix_os.verification.gate import CheckResult, evaluate

logger = get_logger("verification")

#: Statuses returned by :class:`VerificationEngine`.
VERIFIED = "verified"
REJECTED = "rejected"
INCONCLUSIVE = "inconclusive"
STALE = "stale"

#: Categories where a missing test suite is not automatically fatal. These are
#: mechanical changes (lint/format/type-only) whose correctness is largely
#: established by the compiler/scanner. Every other category fails closed.
_LOW_RISK_CATEGORIES = frozenset({"lint", "formatting", "code_quality"})

_SECRET_CATEGORY = "secret"
_TEST_NAME_RE = re.compile(r"(^test_.*\.py$)|(.*_test\.py$)")

#: JUnit report the judging pytest run writes inside the worktree. It is
#: read and deleted immediately, so it never becomes a candidate change.
_TEST_REPORT = ".autofix-pytest.xml"

#: The report is written where candidate code runs, so the host treats it as
#: untrusted input: a bounded, regular, non-symlink file without DTD/entities.
_MAX_TEST_REPORT_BYTES = 16 * 1024 * 1024
_FORBIDDEN_XML_CONSTRUCTS = (b"<!doctype", b"<!entity")

#: pytest exit codes whose run is still usable for a per-test comparison.
#: ``2`` means the run was interrupted (a collection error): the tests that
#: were not collected are simply absent from the report, and the comparison
#: against the baseline notices that instead of guessing.
_USABLE_EXIT_CODES = (0, 1, 2)

#: The collection patterns the judging run pins. They are also what the
#: static inventory uses, so the expected test files are computable without
#: trusting the repository's own pytest configuration.
_TEST_FILE_PATTERNS = ("test_*.py", "*_test.py")
_TEST_CLASS_PATTERNS = ("Test*",)
_TEST_FUNCTION_PATTERNS = ("test*",)


@dataclass
class AttemptVerification:
    attempt_id: str
    finding_id: str
    overall: str
    checks: list[CheckResult] = field(default_factory=list)
    patch_sha256: str | None = None
    base_commit_sha: str | None = None
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt_id": self.attempt_id,
            "finding_id": self.finding_id,
            "overall": self.overall,
            "base_commit_sha": self.base_commit_sha,
            "patch_sha256": self.patch_sha256,
            "summary": self.summary,
            "checks": [
                {
                    "check_type": check.check_type,
                    "status": check.status,
                    "required": check.required,
                    "command": check.command,
                    "exit_code": check.exit_code,
                    "duration_seconds": round(check.duration_seconds, 4),
                    "output": sanitize_terminal_string(check.output[-4000:]),
                    "baseline_result": (
                        sanitize_terminal_string(check.baseline_result or "") or None
                    ),
                    "candidate_result": (
                        sanitize_terminal_string(check.candidate_result or "") or None
                    ),
                }
                for check in self.checks
            ],
        }


@dataclass
class VerificationOutcome:
    run_id: str
    overall: str
    attempts: list[AttemptVerification] = field(default_factory=list)
    exit_code: ExitCode = ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.overall,
            "summary": self.summary,
            "exit_code": self.exit_code.value,
            "attempts": [attempt.to_dict() for attempt in self.attempts],
        }


def _now() -> datetime:
    return datetime.now(UTC)


def _posix(path: str | None) -> str:
    return (path or "").replace("\\", "/").strip("/")


def _check(
    check_type: str,
    status: str,
    *,
    required: bool = True,
    command: str | None = None,
    exit_code: int | None = None,
    output: str = "",
    duration: float = 0.0,
    baseline: str | None = None,
    candidate: str | None = None,
) -> CheckResult:
    return CheckResult(
        check_type=check_type,
        command=command,
        status=status,
        exit_code=exit_code,
        duration_seconds=duration,
        output=output[-8000:],
        required=required,
        baseline_result=baseline,
        candidate_result=candidate,
    )


def _finding_key(file_path: str | None, rule_id: str | None) -> tuple[str, str]:
    return (_posix(file_path), str(rule_id or ""))


def _severity_at_least(value: str | None, threshold: str) -> bool:
    return severity_rank(value) >= severity_rank(threshold)


@dataclass
class _TestRun:
    """One pytest invocation, classified per test id from a JUnit report."""

    failing: frozenset[str] = frozenset()
    executed: int = 0
    exit_code: int | None = None
    timed_out: bool = False
    duration: float = 0.0
    output: str = ""
    error: str = ""
    executed_ids: frozenset[str] = frozenset()
    #: Every collected test id and the outcome pytest reported for it.
    collected: dict[str, str] = field(default_factory=dict)
    #: The test functions each collected test file defines.
    inventory: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True when pytest ran and produced machine-readable per-test outcomes."""
        return (
            not self.error and not self.timed_out and self.exit_code in _USABLE_EXIT_CODES
        )


def _test_file_key(file_attr: str | None, root: Path | None) -> str:
    """The file that holds a test, relative to the tree under test."""
    raw = str(file_attr or "")
    if not raw:
        return ""
    candidate = Path(raw)
    if root is not None and candidate.is_absolute():
        try:
            return _posix(candidate.resolve().relative_to(root.resolve()).as_posix())
        except ValueError:
            pass
    return _posix(raw)


def _test_id(case: ET.Element, root: Path | None = None) -> str:
    """Identity of one test case: the file that holds it, plus its name.

    The JUnit ``classname`` is the *module path* of the test, which shifts
    as soon as the repository adds or removes an ``__init__.py`` file, so
    only its last component is kept: the id must name the same test before
    and after such a change.
    """
    file_key = _test_file_key(case.get("file"), root)
    classname = str(case.get("classname") or "")
    name = str(case.get("name") or "")
    class_part = classname.rsplit(".", 1)[-1] if classname else ""
    return "::".join(part for part in (file_key, class_part, name) if part)


def _read_untrusted_report(path: Path) -> bytes | None:
    """Read the JUnit report as an untrusted, bounded, regular file.

    Candidate code can replace the report with a symlink to a device or an
    arbitrarily large file, so the size is checked on the opened descriptor
    and the final component is not followed. DTD/entity constructs are
    rejected before an XML parser can expand them.
    """
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        # O_NOFOLLOW does not exist on Windows, where lstat still reports a
        # symlink/reparse point. Reject it before the open can follow it.
        if stat.S_ISLNK(path.lstat().st_mode):
            return None
        descriptor = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_TEST_REPORT_BYTES:
            return None
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            data = stream.read(_MAX_TEST_REPORT_BYTES + 1)
    except OSError:
        return None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(data) > _MAX_TEST_REPORT_BYTES:
        return None
    lowered = data.lower()
    if any(marker in lowered for marker in _FORBIDDEN_XML_CONSTRUCTS):
        return None
    return data


def _parse_pytest_report(
    path: Path, root: Path | None = None
) -> tuple[frozenset[str], int, frozenset[str], dict[str, str]] | None:
    """Return ``(failing ids, executed count, executed ids, outcomes)``.

    ``None`` means the report is missing or unreadable, which is not the
    same signal as "the suite passed": the caller must not treat it as a
    pass. Skipped tests are not executed outcomes and count in neither
    number, but they are still *collected*: ``outcomes`` maps every
    collected test id to what pytest reported for it (``passed``,
    ``failed``, ``error`` or ``skipped``), so a test the candidate silenced
    is visible next to the failing set.
    """
    data = _read_untrusted_report(path)
    if data is None:
        return None
    try:
        report_root = ET.fromstring(data)
    except ET.ParseError:
        return None
    failing: set[str] = set()
    executed_ids: set[str] = set()
    outcomes: dict[str, str] = {}
    executed = 0
    for case in report_root.iter("testcase"):
        test_id = _test_id(case, root)
        if case.find("skipped") is not None:
            outcomes[test_id] = "skipped"
            continue
        executed += 1
        executed_ids.add(test_id)
        if case.find("failure") is not None:
            failing.add(test_id)
            outcomes[test_id] = "failed"
        elif case.find("error") is not None:
            failing.add(test_id)
            outcomes[test_id] = "error"
        else:
            outcomes[test_id] = "passed"
    return frozenset(failing), executed, frozenset(executed_ids), outcomes



def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    """True when *name* matches one of the pinned collection patterns."""
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def _class_opts_out(node: ast.ClassDef) -> bool:
    """True when a class sets ``__test__ = False`` - pytest never collects it."""
    for statement in node.body:
        if not isinstance(statement, ast.Assign):
            continue
        for target in statement.targets:
            if isinstance(target, ast.Name) and target.id == "__test__":
                value = statement.value
                if isinstance(value, ast.Constant) and value.value is False:
                    return True
    return False


def _count_defined_tests(path: Path) -> int:
    """The test functions a file defines, as the pinned patterns collect them.

    Only module-level functions and the methods of a ``Test*`` class count.
    A definition nested in a conditional or a try block is skipped: a
    version-guarded test is not a silenced test.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return 0
    count = 0
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _matches(node.name, _TEST_FUNCTION_PATTERNS):
                count += 1
        elif isinstance(node, ast.ClassDef):
            if not _matches(node.name, _TEST_CLASS_PATTERNS):
                continue
            if _class_opts_out(node):
                continue
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and _matches(
                    member.name, _TEST_FUNCTION_PATTERNS
                ):
                    count += 1
    return count


def _static_test_inventory(worktree: Path, roots: list[str]) -> dict[str, int]:
    """The test functions each collected test file defines.

    The judging run pins the collection patterns itself, so the tests the
    suite *should* contain are computable without trusting the repository's
    own pytest configuration. The roots are the directories the run actually
    passes to pytest - no others are invented.
    """
    inventory: dict[str, int] = {}
    for root in roots:
        base = worktree / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if not _matches(path.name, _TEST_FILE_PATTERNS):
                continue
            defined = _count_defined_tests(path)
            if defined:
                inventory[_posix(path.relative_to(worktree).as_posix())] = defined
    return inventory


def _silenced_files(inventory: dict[str, int], collected: dict[str, str]) -> list[str]:
    """The files that define tests the run did not collect."""
    findings: list[str] = []
    for path, defined in sorted(inventory.items()):
        prefix = f"{path}::"
        got = sum(1 for test_id in collected if test_id.startswith(prefix))
        if got < defined:
            findings.append(f"{path} defines {defined}, the run collected {got}")
    return findings


class VerificationEngine:
    """Rebuild and independently verify persisted repair patches."""

    def __init__(
        self,
        config: AutoFixConfig,
        artifacts_dir: Path,
        worktrees_dir: Path,
    ) -> None:
        self.config = config
        self.artifacts_dir = Path(artifacts_dir)
        self.worktrees_dir = Path(worktrees_dir)
        self.worktrees_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts = ArtifactRegistry(self.artifacts_dir)
        # The environment the judging suite is certified in: the derived image
        # that carries this repository's dependencies, the image default one,
        # or the prefetched environment the operator resolved on the host.
        self._active_environment: PrefetchedEnvironment | None = None
        # A derived image IS the environment: the judging run needs no
        # virtualenv, no bind mount and no writable area for the packages.
        derived = getattr(config.sandbox, "derived_image", None)
        self.judging_image = (
            str(derived) if derived else str(config.sandbox.docker_image)
        )
        judging_config = config
        if derived:
            judging_config = config.model_copy(
                update={
                    "sandbox": config.sandbox.model_copy(
                        update={"docker_image": self.judging_image}
                    )
                }
            )
        # Every repository-controlled command (test suite, compiler, patch
        # tools) runs through this seam: see autofix_os.sandbox.executor.
        self.executor = build_executor(judging_config)
        # The baseline of one (repository, base commit) is measured once per run.
        self._baseline_cache: dict[tuple[str, str], _TestRun] = {}

    # ------------------------------------------------------------------
    # Patch loading
    # ------------------------------------------------------------------
    def _load_patch(self, db: Session, attempt: RepairAttempt) -> tuple[str, str | None, Path | None]:
        """Return ``(diff_text, expected_sha256, artifact_path)`` for an attempt."""
        patch_artifact = (
            db.query(PatchArtifact)
            .filter(PatchArtifact.repair_attempt_id == attempt.id)
            .order_by(PatchArtifact.created_at.desc())
            .first()
        )
        expected = patch_artifact.content_hash if patch_artifact else None
        artifact_path: Path | None = None

        if patch_artifact and patch_artifact.diff_ref:
            artifact = db.query(Artifact).filter(Artifact.id == patch_artifact.diff_ref).first()
            if artifact:
                candidate = Path(artifact.path)
                if candidate.exists():
                    artifact_path = candidate

        if artifact_path is not None:
            return artifact_path.read_text(encoding="utf-8"), expected, artifact_path

        patch_row = (
            db.query(Patch)
            .filter(Patch.repair_attempt_id == attempt.id)
            .order_by(Patch.created_at.desc())
            .first()
        )
        if patch_row and patch_row.diff:
            return patch_row.diff, expected, None
        return "", expected, None

    def _patch_integrity(self, diff_text: str, expected: str | None, artifact_path: Path | None) -> CheckResult:
        if not diff_text.strip():
            return _check(
                "patch_integrity",
                "failed",
                required=True,
                output="No persisted patch diff was found for this attempt.",
            )
        if not expected:
            return _check(
                "patch_integrity",
                "failed",
                required=True,
                output="The attempt has no persisted SHA-256 checksum for its patch.",
            )
        actual = compute_sha256(diff_text)
        artifact_actual = None
        if artifact_path is not None:
            try:
                artifact_actual = compute_sha256(artifact_path.read_bytes())
            except OSError:
                artifact_actual = None
        checked = [actual] + ([artifact_actual] if artifact_actual else [])
        if expected in checked:
            return _check(
                "patch_integrity",
                "passed",
                required=True,
                output=f"patch sha256={actual}",
            )
        return _check(
            "patch_integrity",
            "failed",
            required=True,
            output=(
                "Patch checksum mismatch: expected "
                f"{expected}, diff={actual}, artifact={artifact_actual or 'unreadable'}"
            ),
        )

    # ------------------------------------------------------------------
    # Diff policy / safety
    # ------------------------------------------------------------------
    def _diff_policy(
        self,
        diff_text: str,
        worktree: Path,
        expected_files: list[str],
    ) -> CheckResult:
        policy = DiffPolicy.from_config(self.config)
        try:
            policy.validate_patch(diff_text, worktree=worktree)
        except DiffPolicyViolationError as exc:
            return _check("diff_policy", "failed", required=True, output=str(exc))

        changed = policy.extract_affected_files(diff_text)
        if not changed:
            return _check("diff_policy", "failed", required=True, output="Patch affects no files.")
        if expected_files and {_posix(p) for p in changed} != {_posix(p) for p in expected_files}:
            return _check(
                "diff_policy",
                "failed",
                required=True,
                output=(
                    "Patch file set does not match the persisted changed-file list: "
                    f"patch={changed} recorded={expected_files}"
                ),
            )
        for block in _diff_blocks(diff_text):
            if not block.deleted_path:
                continue
            deleted = _posix(block.deleted_path)
            # Deletion is always protected, even when the operator opted out of
            # protected-*edit* enforcement: deleting the grader is never a fix.
            if path_is_protected(deleted, self.config.policy.protected_paths):
                return _check(
                    "diff_policy",
                    "failed",
                    required=True,
                    output=f"Patch deletes protected file '{deleted}'.",
                )
            if block.new_mode == "120000" or block.old_mode == "120000":
                return _check(
                    "diff_policy",
                    "failed",
                    required=True,
                    output=f"Patch deletes a symlink '{deleted}'.",
                )
        binary_violation = binary_change_violation(
            diff_text,
            changed,
            allow_binary_changes=self.config.policy.allow_binary_changes,
            allowed_extensions=self.config.policy.allowed_binary_extensions,
        )
        if binary_violation is not None:
            return _check("diff_policy", "failed", required=True, output=binary_violation)

        for path in changed:
            candidate = worktree / path
            if candidate.is_symlink():
                return _check(
                    "diff_policy",
                    "failed",
                    required=True,
                    output=f"Changed path '{path}' is a symlink, which repair patches may not introduce.",
                )
        return _check(
            "diff_policy",
            "passed",
            required=True,
            output=f"{len(changed)} file(s), within policy limits.",
        )

    def _unexpected_files(self, worktree: Path, expected_files: list[str], base_sha: str) -> CheckResult:
        status = run_command(["git", "status", "--porcelain"], cwd=worktree, timeout=60)
        if status.exit_code != 0:
            return _check(
                "workspace_check",
                "failed",
                required=True,
                output=status.stderr or "git status failed",
            )
        actual: list[str] = []
        for line in status.stdout.splitlines():
            if not line.strip():
                continue
            # porcelain is "XY path" with a fixed two-character status field;
            # stripping the line first would eat the leading space of " M" and
            # shift the path by one character.
            text = line.rstrip()
            path = text[3:].strip() if len(text) > 3 else text.strip()
            actual.append(_posix(path.split(" -> ")[-1]))
        expected = {_posix(path) for path in expected_files}
        # Verification itself runs compilers and tests inside the disposable
        # worktree; their caches are expected, not "unexpected source changes".
        actual = [path for path in actual if not _is_tool_artifact(path)]
        unexpected = sorted(set(actual) - expected)
        if unexpected:
            return _check(
                "workspace_check",
                "failed",
                required=True,
                output=f"Unexpected files changed outside the patch: {unexpected}",
            )
        diff_check = run_command(["git", "diff", "--check"], cwd=worktree, timeout=60)
        if diff_check.exit_code != 0:
            return _check(
                "workspace_check",
                "failed",
                required=True,
                output=(diff_check.stdout + diff_check.stderr).strip(),
            )
        return _check(
            "workspace_check",
            "passed",
            required=True,
            output=f"Only {len(expected)} expected file(s) changed; no whitespace errors.",
        )

    # ------------------------------------------------------------------
    # Checks
    # ------------------------------------------------------------------
    def _syntax(self, worktree: Path, changed: list[str]) -> CheckResult | None:
        py_files = [path for path in changed if path.lower().endswith(".py")]
        if not py_files:
            return None
        failures: list[str] = []
        started = time.time()
        for relative in py_files:
            candidate = worktree / relative
            if not candidate.exists():
                failures.append(f"{relative}: missing after patch")
                continue
            proc = self.executor.run(
                self.executor.python_command("-m", "py_compile", relative),
                cwd=worktree,
                timeout=60,
                writable=True,
            )
            if proc.exit_code != 0:
                failures.append(f"{relative}: {(proc.stderr or proc.stdout).strip()[:400]}")
        return _check(
            "syntax",
            "failed" if failures else "passed",
            required=True,
            command="python -m py_compile <changed files>",
            exit_code=1 if failures else 0,
            output="\n".join(failures) or f"compiled {len(py_files)} file(s)",
            duration=time.time() - started,
        )

    def _has_test_suite(self, worktree: Path) -> bool:
        return any((worktree / name).is_dir() for name in ("tests", "test")) or any(
            _TEST_NAME_RE.match(path.name) for path in worktree.rglob("test_*.py")
        )

    @staticmethod
    def _test_dirs(worktree: Path) -> list[str]:
        # Name the test directories explicitly so a repository `testpaths`
        # setting cannot point the judging run somewhere harmless.
        return [name for name in ("tests", "test") if (worktree / name).is_dir()]

    def _prefetched_environment(self, worktree: Path) -> PrefetchedEnvironment | None:
        """The prefetched environment the judging run uses, if there is one.

        The prefetch is opt-in: nothing is downloaded unless
        ``sandbox.prefetch_dependencies`` is set. When it is set, the
        wheelhouse must exist and the repository must declare dependencies:
        a missing wheelhouse is a named failure, never a silent fall back to
        the image's own packages, which would grade the patch against a
        different environment than the operator asked for.
        """
        if not self.config.sandbox.prefetch_dependencies:
            return None
        wheelhouse = self.artifacts_dir / self.config.sandbox.prefetch_wheelhouse
        if not wheelhouse.is_dir():
            raise PrefetchError(
                f"the prefetch is enabled but the wheelhouse {wheelhouse} does not "
                "exist; run 'autofix sandbox prefetch' first"
            )
        source = find_dependency_source(worktree)
        if source is None:
            raise PrefetchError(
                "the prefetch is enabled but the repository declares no "
                "requirements*.txt and no pyproject.toml: there is nothing to "
                "install from the wheelhouse"
            )
        return PrefetchedEnvironment(
            wheelhouse=wheelhouse,
            source=source,
            venv_root=self.artifacts_dir / "prefetch-venv",
            min_bytes=int(self.config.sandbox.prefetch_venv_mb) * 1024 * 1024,
        )

    def _pytest_run(self, worktree: Path, timeout: int | None = None) -> _TestRun:
        """Run the judging pytest invocation in *worktree*, classified per test id.

        The repository's pytest configuration is untrusted input: `addopts`
        (e.g. ``--collect-only``) or a narrowed `python_files` would let a
        repository neuter its own tests and still be labelled verified. Override
        the collection settings, disable the cache plugin so the disposable
        worktree stays clean, and request a JUnit report for machine-readable
        per-test outcomes. No retries: a failing, crashing or timed-out run is
        reported once, with all of its attempts visible, never silently re-run.

        ``-P`` keeps the interpreter from prepending the worktree to
        ``sys.path``: the worktree holds repository-controlled content and must
        not be able to shadow an import. The repository's own modules go back
        on the path explicitly (``pythonpath=.``) instead of implicitly.
        """
        if self.executor.runtime == "process" and shutil.which("pytest") is None:
            return _TestRun(error="pytest is not installed in the verification environment.")
        environment: PrefetchedEnvironment | None = None
        try:
            environment = self._prefetched_environment(worktree)
            if environment is not None:
                self.executor.use_prefetched_environment(environment)
                self.executor.prepare_prefetched_environment(environment, worktree)
        except PrefetchError as exc:
            # The operator asked for a prefetched environment and it could not
            # be built: a named failure, never a quiet fall back to the image's
            # own packages, which would grade the patch against a different
            # environment than the operator asked for.
            self._active_environment = None
            return _TestRun(
                error=f"the prefetched environment is not usable: {exc}"
            )
        self._active_environment = environment
        report = worktree / _TEST_REPORT
        started = time.time()
        proc = self.executor.run(
            self.executor.python_command(
                "-P",
                "-m", "pytest", "-q",
                f"--junit-xml={_TEST_REPORT}",
                "-p", "no:cacheprovider",
                "-o", "addopts=",
                "-o", "python_files=test_*.py *_test.py",
                "-o", "python_classes=Test*",
                "-o", "python_functions=test*",
                # The legacy JUnit family keeps the ``file`` attribute, which
                # is what identifies a test across baseline and candidate.
                "-o", "junit_family=legacy",
                # Only the tree under test may be on the import path.
                "-o", "pythonpath=.",
                # Pin the rootdir so the report's paths are relative to the
                # tree under test and not to some ancestor of it.
                f"--rootdir={worktree}",
                *self._test_dirs(worktree),
            ),
            cwd=worktree,
            timeout=(
                min(900, self.config.resources.wall_clock_timeout_seconds)
                if timeout is None
                else timeout
            ),
            writable=True,
        )
        duration = time.time() - started
        try:
            parsed = _parse_pytest_report(report, worktree)
        finally:
            # The report is evidence for this check only; it must never become a
            # workspace change of the candidate.
            report.unlink(missing_ok=True)
        output = proc.stdout + proc.stderr
        if parsed is None:
            return _TestRun(
                exit_code=proc.exit_code,
                timed_out=proc.timed_out,
                duration=duration,
                output=output,
                error=(
                    "pytest produced no readable JUnit report, so per-test outcomes "
                    "could not be classified"
                ),
            )
        failing, executed, executed_ids, outcomes = parsed
        inventory = _static_test_inventory(worktree, self._test_dirs(worktree))
        return _TestRun(
            failing=failing,
            executed=executed,
            executed_ids=executed_ids,
            collected=outcomes,
            inventory=inventory,
            exit_code=proc.exit_code,
            timed_out=proc.timed_out,
            duration=duration,
            output=output,
        )

    def _pytest_run_clean(self, worktree: Path) -> _TestRun:
        """Run the judging suite and drop the artifacts the run left behind.

        The baseline runs in the very worktree that is graded afterwards, so
        its own output (coverage data, hypothesis databases) must not look
        like a change of the candidate.
        """
        before = self._untracked_paths(worktree)
        run = self._pytest_run(worktree)
        for relative in self._untracked_paths(worktree) - before:
            path = worktree / relative
            try:
                # lstat: a symlink is removed as a link, never followed.
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode):
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        return run

    @staticmethod
    def _untracked_paths(worktree: Path) -> set[str]:
        """The untracked files in *worktree*, as safe relative POSIX paths.

        ``-z`` is used so Git never C-quotes a name: a quoted name would be
        unescaped into a path that can contain ``..`` separators. Each entry
        is then rejected unless it is a plain relative path that stays inside
        the worktree.
        """
        status = run_command(
            ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
            cwd=worktree,
            timeout=60,
        )
        if status.exit_code != 0:
            return set()
        paths: set[str] = set()
        for entry in status.stdout.split("\0"):
            if not entry.startswith("?? "):
                continue
            raw = entry[3:]
            if os.name == "nt":
                # Windows forbids a backslash in a file name, so this is only
                # a separator normalization there; on POSIX it is a real char.
                raw = raw.replace("\\", "/")
            candidate = Path(raw)
            if candidate.is_absolute() or any(part == ".." for part in candidate.parts):
                continue
            try:
                resolved = (worktree / candidate).resolve(strict=False)
                resolved.relative_to(worktree.resolve())
            except (OSError, ValueError):
                continue
            paths.add(candidate.as_posix())
        return paths

    def _baseline_run_from_base(
        self,
        repo_path: Path,
        base_sha: str,
        attempt_id: str,
        candidate_tree: Path,
    ) -> _TestRun | None:
        """Baseline for a worktree that already contains the candidate patch.

        In the normal path the baseline is measured in the verifier's own fresh
        worktree before the patch is applied. A caller that hands over an
        already-patched worktree has no pristine tree left, so only that path
        needs a throwaway checkout of the recorded base. It is removed before
        the candidate is judged and nothing is installed a second time.
        """
        if not self._has_test_suite(candidate_tree):
            return None
        target = self.worktrees_dir / f"autofix-baseline-{attempt_id[:12]}"
        branch = f"autofix/baseline-{attempt_id[:8]}"
        try:
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            # A branch left behind by an interrupted run would make the
            # checkout fail; remove it before the worktree is created.
            run_command(["git", "branch", "-D", branch], cwd=repo_path, timeout=30)
            create_worktree(repo_path, branch, target, base_sha)
        except Exception as exc:  # noqa: BLE001 - degraded to an inconclusive check
            return _TestRun(error=f"a pristine baseline worktree could not be created: {exc}")
        try:
            return self._pytest_run(target)
        finally:
            remove_worktree(repo_path, target)
            shutil.rmtree(target, ignore_errors=True)
            run_command(["git", "branch", "-D", branch], cwd=repo_path, timeout=30)

    def _tests(
        self, worktree: Path, finding: FindingORM, baseline: _TestRun | None = None
    ) -> CheckResult:
        """Compare the candidate's pytest outcomes with the pristine base tree.

        Classification is per test id, not exit code: ``newly failing`` is
        candidate failures minus baseline failures and decides the gate; baseline
        failures still present are reported as *pre-existing* and do not fail it.
        ``baseline=None`` means no comparison was requested (direct use of this
        check) and keeps the historical exit-code verdict; ``verify_attempt``
        always supplies a run, and a baseline that could not be established makes
        the check ``inconclusive`` -- never ``verified``.
        """
        if not self._has_test_suite(worktree):
            if str(finding.category).lower() in _LOW_RISK_CATEGORIES:
                return _check(
                    "unit_tests",
                    "not_applicable",
                    required=True,
                    output="No test suite detected; this low-risk category does not require one.",
                )
            return _check(
                "unit_tests",
                "inconclusive",
                required=True,
                output="No test suite was detected, so behavior cannot be independently proven.",
            )

        command = "python -m pytest -q --junit-xml=<tmp> (runtime=" + self.executor.runtime + ")"
        budget = min(900, self.config.resources.wall_clock_timeout_seconds)
        # The baseline run already consumed part of the wall-clock budget, so
        # the candidate may only use what is left of it.
        candidate_timeout = budget
        if baseline is not None and baseline.duration > 0:
            candidate_timeout = max(1, budget - int(baseline.duration))
        candidate = self._pytest_run(worktree, timeout=candidate_timeout)
        candidate_detail = (
            f"candidate: exit={candidate.exit_code} executed={candidate.executed} "
            f"failing={sorted(candidate.failing)}; {self._runtime_note()}"
        )

        if baseline is None:
            # No comparison was requested (direct use of this check). The
            # historical exit-code verdict applies, but a run whose per-test
            # outcomes could not be read proves nothing: that is inconclusive,
            # never a pass.
            if candidate.error:
                return _check(
                    "unit_tests",
                    "inconclusive",
                    required=True,
                    command=command,
                    exit_code=candidate.exit_code,
                    output=(
                        f"{candidate.error}.\n{candidate_detail}\n"
                        f"{candidate.output[-4000:]}"
                    ),
                    duration=candidate.duration,
                )
            if candidate.timed_out or candidate.executed == 0:
                reason = (
                    "the candidate run timed out"
                    if candidate.timed_out
                    else "pytest executed no test for the candidate"
                )
                return _check(
                    "unit_tests",
                    "failed",
                    required=True,
                    command=command,
                    exit_code=candidate.exit_code,
                    output=(
                        f"{reason}, so the suite cannot confirm the repair.\n"
                        f"{candidate_detail}\n{candidate.output[-4000:]}"
                    ),
                    duration=candidate.duration,
                )
            return _check(
                "unit_tests",
                "failed" if candidate.exit_code != 0 else "passed",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=self._runtime_note() + "\n" + candidate.output[-8000:],
                duration=candidate.duration,
            )

        baseline_detail = (
            f"baseline: exit={baseline.exit_code} executed={baseline.executed} "
            f"failing={sorted(baseline.failing)}"
            + (f" error={baseline.error}" if baseline.error else "")
        )
        # A suite that does not collect its own tests proves nothing: the
        # baseline cannot be trusted, so the repair is not certified.
        baseline_silence = _silenced_files(baseline.inventory, baseline.collected)
        if baseline_silence:
            return _check(
                "unit_tests",
                "inconclusive",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=(
                    "The repository's test suite does not collect all the tests it "
                    "defines, so the baseline proves nothing: "
                    + "; ".join(baseline_silence)
                    + f".\n{self._runtime_note()}\n{baseline_detail}\n{candidate_detail}"
                ),
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )
        if not baseline.ok or baseline.executed == 0:
            if baseline.timed_out:
                reason = "the baseline run timed out"
            elif baseline.error:
                reason = baseline.error
            else:
                reason = "the baseline suite executed no test"
            # Fail closed: without a readable baseline nothing can be attributed
            # to the candidate, so the repair is never called verified.
            return _check(
                "unit_tests",
                "inconclusive",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=(
                    f"The baseline suite could not be established: {reason}.\n"
                    f"{baseline_detail}\n{baseline.output[-4000:]}"
                ),
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )

        if candidate.timed_out or candidate.exit_code not in _USABLE_EXIT_CODES:
            return _check(
                "unit_tests",
                "failed",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=(candidate.error + "\n" if candidate.error else "")
                + candidate.output[-8000:],
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )
        if not candidate.ok:
            return _check(
                "unit_tests",
                "inconclusive",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=f"{candidate.error}.\n{baseline_detail}\n{candidate.output[-4000:]}",
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )
        if candidate.executed == 0:
            # The zero-executed-tests rule still holds: collecting tests, or
            # skipping them all, cannot confirm a repair.
            return _check(
                "unit_tests",
                "failed",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=(
                    "pytest executed no test for the candidate, so the suite cannot "
                    f"confirm the repair.\n{candidate_detail}\n{candidate.output[-4000:]}"
                ),
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )

        # A test the base commit executed and the candidate did not is not a
        # pass: it was skipped away, deleted, or never collected.
        missing = baseline.executed_ids - candidate.executed_ids
        # A test the base commit collected and the candidate does not collect
        # at all was dropped from the suite - a conftest-level collection drop.
        dropped = set(baseline.collected) - set(candidate.collected)
        # A test the base commit ran and the candidate collected but skipped
        # (or xfailed) was silenced.
        silenced = {
            test_id
            for test_id, outcome in baseline.collected.items()
            if outcome != "skipped" and candidate.collected.get(test_id) == "skipped"
        }
        vanished = missing | dropped | silenced
        newly_failing = candidate.failing - baseline.failing
        # A test that is gone did not start passing; it disappeared.
        newly_passing = baseline.failing - candidate.failing - vanished
        pre_existing = candidate.failing & baseline.failing
        comparison = [
            f"baseline failing ({len(baseline.failing)}): "
            + (", ".join(sorted(baseline.failing)) or "none"),
            f"candidate failing ({len(candidate.failing)}): "
            + (", ".join(sorted(candidate.failing)) or "none"),
            f"newly failing ({len(newly_failing)}): "
            + (", ".join(sorted(newly_failing)) or "none"),
            f"newly passing ({len(newly_passing)}): "
            + (", ".join(sorted(newly_passing)) or "none"),
            f"missing from candidate ({len(missing)}): "
            + (", ".join(sorted(missing)) or "none"),
            f"dropped from collection ({len(dropped)}): "
            + (", ".join(sorted(dropped)) or "none"),
            f"silenced by the candidate ({len(silenced)}): "
            + (", ".join(sorted(silenced)) or "none"),
        ]
        if pre_existing:
            comparison.append(
                "pre-existing failures at the base commit (not introduced by this candidate, "
                "not a gate failure): " + ", ".join(sorted(pre_existing))
            )
        if missing:
            comparison.append(
                "tests the base commit executed but the candidate did not (not a gate "
                "pass): " + ", ".join(sorted(missing))
            )
        if dropped:
            comparison.append(
                "tests the base commit collected but the candidate does not collect (not a "
                "gate pass): " + ", ".join(sorted(dropped))
            )
        if silenced:
            comparison.append(
                "tests the base commit ran and the candidate skipped or xfailed (not a "
                "gate pass): " + ", ".join(sorted(silenced))
            )
        comparison.append(
            f"executed: baseline={baseline.executed} candidate={candidate.executed}; "
            f"exit: baseline={baseline.exit_code} candidate={candidate.exit_code}"
        )
        comparison.append(self._runtime_note())
        details = (
            candidate.output[-4000:]
            + "\n--- baseline vs candidate ---\n"
            + "\n".join(comparison)
        )
        if newly_failing or vanished:
            return _check(
                "unit_tests",
                "failed",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=details,
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )
        # The candidate did not regress; is its own suite trustworthy?
        candidate_silence = _silenced_files(candidate.inventory, candidate.collected)
        if candidate_silence:
            return _check(
                "unit_tests",
                "inconclusive",
                required=True,
                command=command,
                exit_code=candidate.exit_code,
                output=(
                    "The candidate's test suite does not collect all the tests it "
                    "defines, so the run proves nothing: "
                    + "; ".join(candidate_silence)
                    + f".\n{details}"
                ),
                duration=candidate.duration,
                baseline=baseline_detail,
                candidate=candidate_detail,
            )
        return _check(
            "unit_tests",
            "passed",
            required=True,
            command=command,
            exit_code=candidate.exit_code,
            output=details,
            duration=candidate.duration,
            baseline=baseline_detail,
            candidate=candidate_detail,
        )

    def _runtime_note(self) -> str:
        """The runtime and the environment the judging suite ran under.

        A repair certified in the trusted-local mode says so: the suite ran
        on the host, which is not isolation. A repair certified in a prefetched
        environment says that too: it is a different claim from one certified
        in the image's own packages, and the report must not blur the two.
        """
        runtime = str(self.executor.runtime)
        if runtime == "process":
            return (
                "judging suite ran under runtime=process (trusted-local, not "
                "isolation) in the host default environment"
            )
        if self._active_environment is not None:
            return (
                f"judging suite ran under runtime={runtime} (container isolation) "
                "in the prefetched environment (wheelhouse: "
                f"{self._active_environment.wheelhouse})"
            )
        if self.judging_image != str(self.config.sandbox.docker_image):
            return (
                f"judging suite ran under runtime={runtime} (container isolation) in "
                f"the derived image {self.judging_image} (it carries the scanner "
                "tools and the repository's dependencies)"
            )
        return (
            f"judging suite ran under runtime={runtime} (container isolation) in "
            f"the image default environment ({self.judging_image})"
        )

    def _run_scanner(self, adapter: Any, worktree: Path) -> ScannerResult:
        """Run one scanner tool inside the sandbox seam scope.

        The scope is context-local: it is set on entry and reset on exit, so
        the rescan follows the configured runtime without leaking into a
        later operation in the same process.
        """
        with scanner_seam_scope(self.executor):
            result: ScannerResult = adapter.run(
                str(worktree), timeout=self.config.scanners.timeout_seconds
            )
        return result


    def _origin_rescan(
        self,
        db: Session,
        attempt: RepairAttempt,
        finding: FindingORM,
        worktree: Path,
    ) -> CheckResult:
        try:
            adapter = build_scanner(finding.source_scanner, self.config.scanners.tool_paths)
        except KeyError:
            return _check(
                "origin_scanner_rescan",
                "inconclusive",
                required=True,
                output=f"Origin scanner '{finding.source_scanner}' is no longer registered.",
            )
        if not adapter.is_available():
            return _check(
                "origin_scanner_rescan",
                "inconclusive",
                required=True,
                command=finding.source_scanner,
                output=(
                    f"Origin scanner '{finding.source_scanner}' is not installed, so the original "
                    "finding cannot be independently rechecked."
                ),
            )
        result = self._run_scanner(adapter, worktree)
        if result.status != ScannerStatus.COMPLETED.value:
            return _check(
                "origin_scanner_rescan",
                "inconclusive",
                required=True,
                command=finding.source_scanner,
                output=(
                    f"Origin scanner did not complete: status={result.status} "
                    f"reason={result.reason or result.error or 'unknown'}"
                ),
            )
        target_key = _finding_key(finding.file_path, finding.rule_id)
        rule_id = str(finding.rule_id or "")
        same_rule_after = [
            item for item in result.findings if str(item.get("rule_id") or "") == rule_id
        ]
        still_present = [
            item
            for item in same_rule_after
            if _finding_key(str(item.get("file_path") or ""), str(item.get("rule_id") or ""))
            == target_key
        ]
        # The fingerprint key is (path, rule), so deleting the offending line
        # and re-adding it elsewhere would otherwise look like a fix. Require
        # the rule to be *less frequent* than the baseline recorded for the run.
        baseline_same_rule = max(
            1,
            db.query(FindingORM)
            .filter(
                FindingORM.analysis_run_id == attempt.analysis_run_id,
                FindingORM.source_scanner == finding.source_scanner,
                FindingORM.rule_id == finding.rule_id,
            )
            .count(),
        )
        regressed = bool(still_present) or len(same_rule_after) >= baseline_same_rule
        return _check(
            "origin_scanner_rescan",
            "failed" if regressed else "passed",
            required=True,
            command=finding.source_scanner,
            exit_code=1 if regressed else 0,
            output=(
                "rule " + rule_id + ": "
                + str(len(same_rule_after))
                + " finding(s) after the patch, baseline "
                + str(baseline_same_rule)
                + "; target still present: "
                + str(bool(still_present))
            ),
        )

    def _secret_rescan(
        self,
        db: Session,
        run: AnalysisRun,
        finding: FindingORM,
        worktree: Path,
    ) -> CheckResult:
        if finding.source_scanner in ("detect-secrets", "secrets-regex"):
            adapter: Any = build_scanner(
                finding.source_scanner, self.config.scanners.tool_paths
            )
        else:
            detect = build_scanner("detect-secrets", self.config.scanners.tool_paths)
            adapter = detect if detect.is_available() else SecretsAdapter()
        result = self._run_scanner(adapter, worktree)
        if result.status != ScannerStatus.COMPLETED.value:
            return _check(
                "secret_rescan",
                "inconclusive",
                required=True,
                command=getattr(adapter, "name", "secret scanner"),
                output=f"Secret scanner did not complete: {result.status} {result.reason or ''}",
            )

        baseline = (
            db.query(FindingORM)
            .filter(
                FindingORM.analysis_run_id == run.id,
                FindingORM.category == _SECRET_CATEGORY,
            )
            .all()
        )
        baseline_keys = {_finding_key(item.file_path, item.rule_id) for item in baseline}
        target_key = _finding_key(finding.file_path, finding.rule_id)
        new: list[str] = []
        target_present = False
        for item in result.findings:
            key = _finding_key(str(item.get("file_path") or ""), str(item.get("rule_id") or ""))
            if key == target_key:
                target_present = True
            if key not in baseline_keys:
                new.append(f"{key[0]}:{key[1]}")
        failed = target_present or bool(new)
        detail = []
        if target_present:
            detail.append("the target secret is still present")
        if new:
            detail.append(f"new secret findings: {sorted(set(new))}")
        return _check(
            "secret_rescan",
            "failed" if failed else "passed",
            required=True,
            command=getattr(adapter, "name", "secret scanner"),
            exit_code=1 if failed else 0,
            output="; ".join(detail) or "no target or newly introduced secret findings",
        )

    def _new_findings(
        self,
        db: Session,
        run: AnalysisRun,
        already_run: set[str],
        worktree: Path,
    ) -> CheckResult:
        configured = list(self.config.scanners.enabled)
        adapters, unknown = select_scanners(configured, self.config.scanners.tool_paths)
        candidates = [
            adapter
            for adapter in adapters
            if getattr(adapter, "name", "") not in already_run
            and not getattr(getattr(adapter, "spec", None), "requires_network", False)
            and adapter.is_available()
        ]
        if unknown:
            return _check(
                "new_high_findings",
                "inconclusive",
                required=True,
                output=(
                    "scanners.enabled names unregistered ids, so the configured "
                    "scanner set cannot be rescanned: " + repr(sorted(unknown))
                ),
            )
        if not candidates:
            return _check(
                "new_high_findings",
                "not_applicable",
                required=True,
                output="No additional non-network scanner is available for a regression rescan.",
            )
        baseline = (
            db.query(FindingORM)
            .filter(FindingORM.analysis_run_id == run.id)
            .all()
        )
        baseline_keys = {_finding_key(item.file_path, item.rule_id) for item in baseline}
        new_findings: list[str] = []
        metadata: list[str] = []
        for adapter in candidates:
            result = self._run_scanner(adapter, worktree)
            if result.status != ScannerStatus.COMPLETED.value:
                metadata.append(f"{adapter.name}={result.status}")
                continue
            metadata.append(f"{adapter.name}={len(result.findings)}")
            for item in result.findings:
                severity = normalize_severity(item.get("severity"), "medium")
                if not _severity_at_least(severity, "high"):
                    continue
                key = _finding_key(str(item.get("file_path") or ""), str(item.get("rule_id") or ""))
                if key not in baseline_keys:
                    new_findings.append(f"{adapter.name}:{key[0]}:{key[1]}")
        return _check(
            "new_high_findings",
            "failed" if new_findings else "passed",
            required=True,
            command=", ".join(adapter.name for adapter in candidates),
            exit_code=1 if new_findings else 0,
            output=(
                "New high/critical findings: " + ", ".join(sorted(set(new_findings)))
                if new_findings
                else "; ".join(metadata)
            ),
        )

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------
    def verify_run(
        self,
        db: Session,
        run_id: str,
        finding_id: str | None = None,
        *,
        record: bool = True,
    ) -> VerificationOutcome:
        run = db.query(AnalysisRun).filter(AnalysisRun.id == run_id).first()
        if run is None:
            raise VerificationFailureError(f"Analysis run not found: {run_id}")
        require_repair_sandbox(self.config)

        query = db.query(RepairAttempt).filter(RepairAttempt.analysis_run_id == run_id)
        if finding_id:
            query = query.filter(RepairAttempt.finding_id == finding_id)
        attempts = query.order_by(RepairAttempt.started_at.desc()).all()
        if not attempts:
            raise VerificationFailureError(
                f"No repair attempt with a candidate patch exists for run {run_id}."
            )

        # Verify only the newest attempt per finding.
        latest: dict[str, RepairAttempt] = {}
        for attempt in attempts:
            latest.setdefault(attempt.finding_id, attempt)

        results: list[AttemptVerification] = []
        for attempt in latest.values():
            results.append(self.verify_attempt(db, attempt, record=record))

        statuses = {result.overall for result in results}
        if statuses == {VERIFIED}:
            overall = VERIFIED
            exit_code = ExitCode.SUCCESS
        elif STALE in statuses:
            overall = STALE
            exit_code = ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
        elif REJECTED in statuses:
            overall = REJECTED
            exit_code = ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
        else:
            overall = INCONCLUSIVE
            exit_code = ExitCode.REPAIR_UNVERIFIED_OR_REJECTED
        summary = f"{len(results)} attempt(s) verified independently; outcome={overall}."
        return VerificationOutcome(
            run_id=run_id,
            overall=overall,
            attempts=results,
            exit_code=exit_code,
            summary=summary,
        )

    def verify_attempt(
        self,
        db: Session,
        attempt: RepairAttempt,
        *,
        patch_diff: str | None = None,
        existing_worktree: Path | None = None,
        patch_already_applied: bool = False,
        record: bool = True,
    ) -> AttemptVerification:
        run = db.query(AnalysisRun).filter(AnalysisRun.id == attempt.analysis_run_id).first()
        if run is None:
            raise VerificationFailureError(f"Analysis run not found for attempt {attempt.id}")
        require_repair_sandbox(self.config)
        finding = db.query(FindingORM).filter(FindingORM.id == attempt.finding_id).first()
        if finding is None:
            raise VerificationFailureError(f"Finding not found for attempt {attempt.id}")
        repo = db.query(Repository).filter(Repository.id == finding.repository_id).first()
        if repo is None:
            raise VerificationFailureError(f"Repository not found for finding {finding.id}")

        patch_artifact = (
            db.query(PatchArtifact)
            .filter(PatchArtifact.repair_attempt_id == attempt.id)
            .order_by(PatchArtifact.created_at.desc())
            .first()
        )
        expected_files: list[str] = []
        if patch_artifact and patch_artifact.changed_files:
            try:
                parsed = json.loads(patch_artifact.changed_files)
                if isinstance(parsed, list):
                    expected_files = [str(item) for item in parsed]
            except (json.JSONDecodeError, TypeError):
                expected_files = []

        loaded_diff, expected_hash, artifact_path = self._load_patch(db, attempt)
        if patch_diff is not None:
            loaded_diff = patch_diff
        base_sha = attempt.base_commit_sha or run.base_commit_sha
        checks: list[CheckResult] = []
        result = AttemptVerification(
            attempt_id=attempt.id,
            finding_id=finding.id,
            overall=INCONCLUSIVE,
            patch_sha256=compute_sha256(loaded_diff) if loaded_diff else None,
            base_commit_sha=base_sha,
        )

        # 1. Patch integrity.
        checks.append(self._patch_integrity(loaded_diff, expected_hash, artifact_path))
        if checks[-1].status == "failed":
            result.checks = checks
            result.overall = REJECTED
            result.summary = "Patch failed integrity validation; no worktree was created."
            self._finalize(db, attempt, finding, run, result, record=record)
            return result

        # 2. Base freshness. A stale base makes every downstream result stale.
        repo_path = Path(repo.canonical_location)
        head = get_head_sha(repo_path)
        base_probe = run_command(
            ["git", "cat-file", "-e", f"{base_sha}^{{commit}}"],
            cwd=repo_path,
            timeout=30,
        )
        base_ok = bool(base_sha) and base_sha != "0" * 40 and base_probe.exit_code == 0
        fresh = base_ok and head == base_sha
        checks.append(
            _check(
                "base_commit",
                "passed" if fresh else "failed",
                required=True,
                command="git rev-parse HEAD / git cat-file -e <base>",
                exit_code=0 if fresh else 1,
                output=(
                    f"base={base_sha} head={head}"
                    if fresh
                    else f"stale base: run base={base_sha}, repository head={head or 'unknown'}"
                ),
            )
        )
        if not fresh:
            result.checks = checks
            result.overall = STALE if base_ok else REJECTED
            result.summary = "The recorded base commit is no longer current; patch is stale."
            self._finalize(db, attempt, finding, run, result, record=record)
            return result

        worktree = existing_worktree
        owns_worktree = worktree is None
        branch = f"autofix/verify-{attempt.id[:8]}"
        if worktree is None:
            worktree = self.worktrees_dir / f"autofix-verify-{attempt.id[:12]}"
            if worktree.exists():
                shutil.rmtree(worktree, ignore_errors=True)
            try:
                create_worktree(repo_path, branch, worktree, base_sha)
            except Exception as exc:  # noqa: BLE001 - reported as a check failure
                checks.append(
                    _check(
                        "worktree",
                        "failed",
                        required=True,
                        output=f"Fresh verification worktree could not be created: {exc}",
                    )
                )
                result.checks = checks
                result.overall = INCONCLUSIVE
                result.summary = "Verification could not start: worktree creation failed."
                self._finalize(db, attempt, finding, run, result, record=record)
                return result

        try:
            # Baseline first: the judging suite is measured on the pristine
            # base tree before the candidate exists. It runs in this same
            # worktree, so there is no second checkout and no second
            # dependency install.
            baseline_run: _TestRun | None = None
            # The baseline of one (repository, base commit) is the same for
            # every attempt, so it is measured once per run.
            cache_key = (str(repo_path), base_sha)
            cached = self._baseline_cache.get(cache_key)
            if patch_already_applied:
                baseline_run = cached or self._baseline_run_from_base(
                    repo_path, base_sha, attempt.id, worktree
                )
            elif self._has_test_suite(worktree):
                baseline_run = (
                    cached if cached is not None else self._pytest_run_clean(worktree)
                )
            if baseline_run is not None:
                self._baseline_cache[cache_key] = baseline_run

            if not patch_already_applied:
                checks.append(self._apply_patch(worktree, loaded_diff))
                if checks[-1].status == "failed":
                    result.checks = checks
                    result.overall = REJECTED
                    result.summary = "Patch did not apply cleanly to the recorded base."
                    self._finalize(db, attempt, finding, run, result, record=record)
                    return result

            policy_check = self._diff_policy(loaded_diff, worktree, expected_files)
            checks.append(policy_check)
            changed = DiffPolicy(
                max_changed_files=self.config.resources.max_changed_files_per_repair,
                max_diff_lines=self.config.resources.max_changed_lines_per_repair,
            ).extract_affected_files(loaded_diff)
            checks.append(self._unexpected_files(worktree, changed, base_sha))

            syntax = self._syntax(worktree, changed)
            if syntax is not None:
                checks.append(syntax)
            checks.append(self._tests(worktree, finding, baseline_run))
            checks.append(self._origin_rescan(db, attempt, finding, worktree))
            checks.append(self._secret_rescan(db, run, finding, worktree))
            checks.append(
                self._new_findings(
                    db,
                    run,
                    {finding.source_scanner, "detect-secrets", "secrets-regex"},
                    worktree,
                )
            )
        finally:
            if owns_worktree and worktree is not None:
                remove_worktree(repo_path, worktree)
                shutil.rmtree(worktree, ignore_errors=True)
                run_command(["git", "branch", "-D", branch], cwd=repo_path, timeout=30)

        result.checks = checks
        result.overall = evaluate(checks)
        if result.overall == "partially_verified":
            # A non-required check was skipped/inconclusive: never call that verified.
            result.overall = INCONCLUSIVE
        result.summary = self._summary(result)
        self._finalize(db, attempt, finding, run, result, record=record)
        return result

    def _apply_patch(self, worktree: Path, diff_text: str) -> CheckResult:
        if not diff_text.strip():
            return _check("patch_apply", "failed", required=True, output="Empty patch.")
        handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed in finally
            mode="w",
            encoding="utf-8",
            errors="surrogateescape",
            newline="\n",
            suffix=".diff",
            prefix="autofix-verify-",
            delete=False,
        )
        patch_path = Path(handle.name)
        try:
            handle.write(normalize_patch_diff(diff_text))
            handle.close()
            check = run_command(
                ["git", "apply", "--check", "--whitespace=nowarn", str(patch_path)],
                cwd=worktree,
                timeout=60,
            )
            if check.exit_code != 0:
                return _check(
                    "patch_apply",
                    "failed",
                    required=True,
                    command="git apply --check",
                    exit_code=check.exit_code,
                    output=(check.stdout + check.stderr).strip(),
                )
            applied = apply_unified_diff(worktree, diff_text)
            return _check(
                "patch_apply",
                "passed" if applied else "failed",
                required=True,
                command="git apply",
                exit_code=0 if applied else 1,
                output="patch applied to a fresh base worktree" if applied else "git apply failed",
            )
        finally:
            handle.close()
            patch_path.unlink(missing_ok=True)

    def _summary(self, result: AttemptVerification) -> str:
        failed = [check.check_type for check in result.checks if check.status == "failed"]
        blocked = [
            check.check_type
            for check in result.checks
            if check.required and check.status in ("skipped", "inconclusive")
        ]
        if result.overall == VERIFIED:
            return "All required checks passed on an independently reconstructed worktree."
        if failed:
            return "Required checks failed: " + ", ".join(failed)
        if blocked:
            return "Required checks could not be completed: " + ", ".join(blocked)
        return f"Verification outcome: {result.overall}"

    def _finalize(
        self,
        db: Session,
        attempt: RepairAttempt,
        finding: FindingORM,
        run: AnalysisRun,
        result: AttemptVerification,
        *,
        record: bool,
    ) -> None:
        if not record:
            return
        for check in result.checks:
            db.add(
                VerificationCheckORM(
                    repair_attempt_id=attempt.id,
                    check_type=check.check_type,
                    command_or_rule=check.command,
                    status=check.status,
                    exit_code=check.exit_code,
                    duration_seconds=check.duration_seconds,
                    output_reference=check.output[-8000:] if check.output else None,
                    baseline_result=check.baseline_result,
                    candidate_result=check.candidate_result,
                )
            )

        attempt.status = (
            "verified"
            if result.overall == VERIFIED
            else "rejected"
            if result.overall in (REJECTED, STALE)
            else "unresolved"
        )
        attempt.result_summary = result.summary
        attempt.finished_at = _now()

        task = (
            db.query(RepairTask).filter(RepairTask.id == attempt.repair_task_id).first()
            if attempt.repair_task_id
            else None
        )
        if task is not None:
            target = {
                VERIFIED: "verified",
                REJECTED: "rejected",
                STALE: "stale",
                INCONCLUSIVE: "unresolved",
            }[result.overall]
            applied_target = target
            if task.status != target:
                if can_transition(task.status, target):
                    task.status = transition(task.status, target)
                else:
                    # A terminal state (cancelled, timed_out) outranks a
                    # verification result: never force a task out of it.
                    logger.warning(
                        "verification outcome %s does not apply to task %s in state %s",
                        target,
                        task.id,
                        task.status,
                    )
                    applied_target = task.status
            task.current_stage = applied_target
            task.outcome_reason = result.summary

        if result.overall == VERIFIED:
            finding.status = "repaired"
            patch_artifact = (
                db.query(PatchArtifact)
                .filter(PatchArtifact.repair_attempt_id == attempt.id)
                .order_by(PatchArtifact.created_at.desc())
                .first()
            )
            if patch_artifact is None:
                patch_row = (
                    db.query(Patch)
                    .filter(Patch.repair_attempt_id == attempt.id)
                    .order_by(Patch.created_at.desc())
                    .first()
                )
                if patch_row and patch_row.diff:
                    artifact = self.artifacts.save_artifact(
                        db,
                        run_id=run.id,
                        artifact_type="verified_patch",
                        content=patch_row.diff,
                        attempt_id=attempt.id,
                        retention_days=self.config.storage.artifact_retention_days,
                        # A patch must stay byte-identical to be applied and
                        # re-verified; redaction would corrupt its diff and the
                        # checksum would then attest the corruption. Display
                        # paths redact at render time instead.
                        redact=False,
                    )
                    db.add(
                        PatchArtifact(
                            repair_attempt_id=attempt.id,
                            content_hash=artifact.checksum_sha256,
                            changed_files=patch_row.changed_files,
                            diff_ref=artifact.id,
                            base_commit_sha=attempt.base_commit_sha,
                            status="verified",
                        )
                    )
            else:
                patch_artifact.status = "verified"
                if not patch_artifact.diff_ref:
                    stored_diff = (
                        db.query(Patch)
                        .filter(Patch.repair_attempt_id == attempt.id)
                        .order_by(Patch.created_at.desc())
                        .first()
                    )
                    if stored_diff and stored_diff.diff:
                        artifact = self.artifacts.save_artifact(
                            db,
                            run_id=run.id,
                            artifact_type="verified_patch",
                            content=stored_diff.diff,
                            attempt_id=attempt.id,
                            retention_days=self.config.storage.artifact_retention_days,
                            redact=False,
                        )
                        patch_artifact.diff_ref = artifact.id
                        patch_artifact.content_hash = artifact.checksum_sha256
        else:
            finding.status = "reopened" if result.overall == STALE else "discovered"

        report = {
            "attempt_id": attempt.id,
            "finding_id": finding.id,
            "run_id": run.id,
            "overall": result.overall,
            "summary": result.summary,
            "checks": [
                {
                    "check_type": check.check_type,
                    "status": check.status,
                    "required": check.required,
                    "command": check.command,
                    "exit_code": check.exit_code,
                    "duration_seconds": check.duration_seconds,
                    "output": check.output,
                }
                for check in result.checks
            ],
        }
        artifact = self.artifacts.save_artifact(
            db,
            run_id=run.id,
            artifact_type="verification_report",
            content=json.dumps(report, indent=2, sort_keys=True),
            attempt_id=attempt.id,
            retention_days=self.config.storage.artifact_retention_days,
        )
        db.commit()
        record_event(
            db,
            repository_id=finding.repository_id,
            analysis_run_id=run.id,
            repair_attempt_id=attempt.id,
            event_type=f"verification_{result.overall}",
            actor="autofix_cli",
            details={
                "checks": {check.check_type: check.status for check in result.checks},
                "artifact_id": artifact.id,
                "artifact_checksum": artifact.checksum_sha256,
            },
        )
        logger.info(
            "verification attempt=%s outcome=%s checks=%s",
            attempt.id,
            result.overall,
            {check.check_type: check.status for check in result.checks},
        )


@dataclass
class _DiffBlock:
    old_path: str | None = None
    new_path: str | None = None
    old_mode: str | None = None
    new_mode: str | None = None

    @property
    def deleted_path(self) -> str | None:
        if self.new_path == "/dev/null" and self.old_path:
            return self.old_path
        return None


def _diff_blocks(diff_text: str) -> list[_DiffBlock]:
    """Minimal unified-diff block parser for deletion/symlink policy."""
    blocks: list[_DiffBlock] = []
    current = _DiffBlock()
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            if current.old_path or current.new_path:
                blocks.append(current)
            current = _DiffBlock()
        elif line.startswith("old mode "):
            current.old_mode = line.split()[-1]
        elif line.startswith("new mode "):
            current.new_mode = line.split()[-1]
        elif line.startswith("--- "):
            value = line[4:].strip()
            current.old_path = value[2:] if value.startswith("a/") else value
        elif line.startswith("+++ "):
            value = line[4:].strip()
            current.new_path = value[2:] if value.startswith("b/") else value
    if current.old_path or current.new_path:
        blocks.append(current)
    return blocks


_TOOL_ARTIFACT_DIRS = frozenset(
    {
        ".pytest_cache",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".coverage",
        "coverage.xml",
        "htmlcov",
        ".hypothesis",
        ".autofix",
    }
)


def _is_tool_artifact(repo_relative: str) -> bool:
    parts = {part for part in _posix(repo_relative).split("/") if part}
    if parts & _TOOL_ARTIFACT_DIRS:
        return True
    return any(part.endswith(".pyc") for part in parts)
