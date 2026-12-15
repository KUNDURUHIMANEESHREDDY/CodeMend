"""The legacy secret rescan must obey the scanner plug-in contract.

``orchestration/repair_executor.py`` used to build the secret scanner directly
and to decide the verdict from the *absence* of findings. A scan that never
ran (``unsupported``, ``not_installed``, ``failed``) produced no findings and
was therefore recorded as a PASSED required ``secret_rescan`` check, and an
exception from the adapter escaped ``execute_repair`` entirely.

These tests prove the legacy rescan is honest now: the adapter is built
through the registry (so the plug-in contract applies), only a completed scan
can pass, a scan that did not complete is never a pass, a contract violation
is an explicit failure, and a plug-in that raises cannot abort the repair.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.db.models import RepairTask, Repository, VerificationCheck
from autofix_os.db.session import get_session
from autofix_os.orchestration import repair_executor as repair_executor_module
from autofix_os.orchestration.repair_executor import execute_repair
from autofix_os.scanners.adapter import ScannerResult, ScannerStatus
from autofix_os.scanners.registry import ContractedAdapter
from autofix_os.scanners.secrets_adapter import SecretsAdapter

PATCH = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a + b
+    return int(a) + int(b)
"""

#: A file the regex secret scanner recognises as a credential.
SECRET_FILE = "config.py"
SECRET_CONTENT = 'API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"\n'


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _make_repo(tmp_path: Path, *, with_secret: bool = False) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "unit@autofix.test")
    _git(path, "config", "user.name", "Unit")
    _git(path, "config", "core.autocrlf", "false")
    (path / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n")
    if with_secret:
        (path / SECRET_FILE).write_text(SECRET_CONTENT, encoding="utf-8", newline="\n")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A repository without a test suite: this test is about the rescan."""
    return _make_repo(tmp_path)


@pytest.fixture()
def repo_with_secret(tmp_path: Path) -> Path:
    return _make_repo(tmp_path, with_secret=True)


def _seed_task(db: Any, repo: Path) -> str:
    repository = Repository(
        provider="local",
        display_name="secret-rescan-fixture",
        canonical_location=str(repo),
        status="active",
    )
    db.add(repository)
    db.flush()
    finding = FindingORM(
        repository_id=repository.id,
        fingerprint="fp-secret-rescan",
        category="code_quality",
        rule_id="RULE-SECRET-RESCAN",
        title="Type-unsafe addition",
        severity="low",
        confidence="high",
        status="in-repair",
        source_scanner="ruff",
        file_path="calc.py",
    )
    db.add(finding)
    db.flush()
    task = RepairTask(
        finding_id=finding.id,
        base_commit_sha="",
        status="queued",
        current_stage="queued",
    )
    db.add(task)
    db.commit()
    return task.id


def _config() -> AutoFixConfig:
    """The trusted-local runtime: the repository has no suite of its own."""
    config = AutoFixConfig()
    config.sandbox.runtime = "process"
    return config


def _result(
    status: str,
    *,
    findings: list[dict[str, Any]] | None = None,
    reason: str | None = None,
    error: str | None = None,
) -> ScannerResult:
    return ScannerResult(
        scanner_name="secrets-regex",
        status=status,
        findings=findings or [],
        reason=reason,
        error=error,
    )


def _secret_finding() -> dict[str, Any]:
    return {
        "category": "secret",
        "rule_id": "SECRET_AWS_KEY",
        "title": "Potential secret detected (SECRET_AWS_KEY)",
        "description": "A pattern resembling a secret was found.",
        "severity": "critical",
        "confidence": "high",
        "file_path": SECRET_FILE,
        "start_line": 1,
        "end_line": 1,
        "start_column": None,
        "end_column": None,
    }


class _StubPlugIn:
    """A plug-in whose scan outcome the test dictates."""

    name = "secrets-regex"
    spec = SecretsAdapter.spec

    def __init__(
        self,
        result: ScannerResult | None = None,
        *,
        raises: Exception | None = None,
    ) -> None:
        self.version = "1.0.0"
        self._result = result
        self._raises = raises

    def is_available(self) -> bool:
        return True

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        if self._raises is not None:
            raise self._raises
        assert self._result is not None
        return self._result


class _ContractViolatingPlugIn:
    """A plug-in that does not satisfy the runtime adapter contract."""

    name = "secrets-regex"
    version = "1.0.0"

    def is_available(self) -> bool:
        return True

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        return ScannerResult(scanner_name="secrets-regex")


class _ExplodingAdapter:
    """An adapter that blows up outside the registry's contract wrapper."""

    name = "secrets-regex"

    def run(
        self,
        repo_path: str,
        timeout: int = 300,
        *,
        languages: Mapping[str, Any] | None = None,
    ) -> ScannerResult:
        raise RuntimeError("scanner exploded")


class _RegistrySpy:
    """Stands in for ``build_scanner`` and records how it was called."""

    def __init__(self, adapter: Any) -> None:
        self.adapter = adapter
        self.calls: list[tuple[str, dict[str, str] | None]] = []

    def __call__(self, scanner_id: str, tool_paths: dict[str, str] | None = None) -> Any:
        self.calls.append((scanner_id, tool_paths))
        return self.adapter


def _install(
    monkeypatch: pytest.MonkeyPatch,
    adapter: Any,
) -> _RegistrySpy:
    """Route the executor's registry call to *adapter*."""
    spy = _RegistrySpy(adapter)
    # The originating-scanner rescan is a different check; this test is about
    # the secret rescan, and running the real ruff binary is not needed here.
    monkeypatch.setattr(repair_executor_module, "default_scanners", list)
    monkeypatch.setattr(repair_executor_module, "build_scanner", spy)
    return spy


def _recorded_check(db: Any, attempt_id: str) -> Any:
    return (
        db.query(VerificationCheck)
        .filter(VerificationCheck.repair_attempt_id == attempt_id)
        .filter(VerificationCheck.check_type == "secret_rescan")
        .first()
    )


def test_scanner_is_built_through_the_registry(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The adapter comes from the registry, so the contract wrapper applies."""
    spy = _install(
        monkeypatch, ContractedAdapter(_StubPlugIn(_result(ScannerStatus.COMPLETED.value)))
    )

    config = _config()
    config.scanners.tool_paths = {"secrets-regex": "/opt/bin/secrets-regex"}

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH, config=config)
    finally:
        db.close()

    assert spy.calls == [("secrets-regex", {"secrets-regex": "/opt/bin/secrets-regex"})]
    assert result["checks"]["secret_rescan"] == "passed"


@pytest.mark.parametrize(
    "status",
    [
        ScannerStatus.UNSUPPORTED.value,
        ScannerStatus.NOT_INSTALLED.value,
        ScannerStatus.SKIPPED.value,
        ScannerStatus.TIMED_OUT.value,
    ],
)
def test_rescan_that_did_not_complete_is_not_recorded_as_passed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    """A scan that did not run proves nothing: it is never a pass."""
    _install(
        monkeypatch,
        ContractedAdapter(_StubPlugIn(_result(status, reason="scanner did not run"))),
    )

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH, config=_config())
        row = _recorded_check(db, result["attempt_id"])
    finally:
        db.close()

    assert result["checks"]["secret_rescan"] != "passed"
    assert result["checks"]["secret_rescan"] == "inconclusive"
    assert result["verification"] == "inconclusive"
    assert row is not None
    assert row.status == "inconclusive"


def test_contract_violation_is_an_explicit_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plug-in that breaks the contract fails the check, it does not pass it."""
    _install(monkeypatch, ContractedAdapter(_ContractViolatingPlugIn()))

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH, config=_config())
        row = _recorded_check(db, result["attempt_id"])
    finally:
        db.close()

    assert result["checks"]["secret_rescan"] == "failed"
    assert result["verification"] == "rejected"
    assert row is not None
    assert row.status == "failed"
    assert "contract" in (row.output_reference or "").lower()


def test_completed_scan_with_findings_fails(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A completed scan that found a secret still fails, as before."""
    _install(
        monkeypatch,
        ContractedAdapter(
            _StubPlugIn(_result(ScannerStatus.COMPLETED.value, findings=[_secret_finding()]))
        ),
    )

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH, config=_config())
    finally:
        db.close()

    assert result["checks"]["secret_rescan"] == "failed"
    assert result["verification"] == "rejected"


def test_adapter_exception_does_not_crash_the_repair(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An adapter that raises becomes a failed check, never an escaping crash."""
    _install(monkeypatch, _ExplodingAdapter())

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH, config=_config())
        row = _recorded_check(db, result["attempt_id"])
    finally:
        db.close()

    assert result["checks"]["secret_rescan"] == "failed"
    assert result["verification"] == "rejected"
    assert row is not None
    assert row.status == "failed"


def test_real_registry_scan_passes_on_a_clean_worktree(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The registry-built scanner still works: a clean worktree still passes."""
    monkeypatch.setattr(repair_executor_module, "default_scanners", list)

    db = get_session()
    try:
        task_id = _seed_task(db, repo)
        result = execute_repair(db, task_id, PATCH, config=_config())
    finally:
        db.close()

    assert result["checks"]["secret_rescan"] == "passed"
    assert result["verification"] == "verified"


def test_real_registry_scan_fails_on_a_worktree_with_a_secret(
    repo_with_secret: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The registry-built scanner still detects secrets: that still fails."""
    monkeypatch.setattr(repair_executor_module, "default_scanners", list)

    db = get_session()
    try:
        task_id = _seed_task(db, repo_with_secret)
        result = execute_repair(db, task_id, PATCH, config=_config())
        row = _recorded_check(db, result["attempt_id"])
    finally:
        db.close()

    assert result["checks"]["secret_rescan"] == "failed"
    assert result["verification"] == "rejected"
    assert row is not None
    assert row.status == "failed"
    assert "SECRET" in (row.output_reference or "")
