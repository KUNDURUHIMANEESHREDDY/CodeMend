"""Phase 2 provenance tests: every claimed finding must resolve to stored evidence.

These tests exercise the real path end to end -- a real ``ruff`` subprocess via
:class:`~autofix_os.application.scan_service.ScanService`, real ``Artifact`` rows
and real files on disk -- because the property under test is exactly that the
database row, the checksum and the bytes on disk agree. Everything is rooted in
``tmp_path``; the developer's state directory is never touched.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol

import pytest
from sqlalchemy.orm import Session

from autofix_os.application.scan_service import ScanService
from autofix_os.artifacts.registry import ArtifactRegistry
from autofix_os.config.schema import AutoFixConfig, ScannersConfig
from autofix_os.db.models import (
    AnalysisRun,
    Artifact,
    FindingEvidence,
    Repository,
    ScannerExecution,
)
from autofix_os.db.models import Finding as FindingORM
from autofix_os.findings.fingerprint import compute_fingerprint, normalize_rule_family
from autofix_os.findings.models import Finding
from autofix_os.findings.normalizer import group_findings, normalize_findings
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema


class ArtifactRef(Protocol):
    """The duck type ``normalizer._artifact_ref`` reads (id + checksum only)."""

    id: str
    checksum_sha256: str


def _artifact_ref(artifact_id: str, checksum: str) -> ArtifactRef:
    return SimpleNamespace(id=artifact_id, checksum_sha256=checksum)


def _make_run(db: Session, suffix: str) -> AnalysisRun:
    """Create the minimal parent rows an ``Artifact`` needs (real FKs are ON)."""
    repository = Repository(
        provider="local",
        display_name=f"repo-{suffix}",
        canonical_location=f"/tmp/repo-{suffix}",
        status="active",
    )
    db.add(repository)
    db.flush()
    run = AnalysisRun(repository_id=repository.id, base_commit_sha="0" * 40, status="running")
    db.add(run)
    db.commit()
    return run


#: A fake AWS-shaped credential. It is deliberately *not* a live key: it matches
#: ``security.redaction``'s ``AKIA[0-9A-Z]{16}`` shape while being obviously fake.
FAKE_AWS_KEY = "AKIAFAKEFAKEFAKE1234"

ScanEnv = tuple[Session, Path, ScanService]


def _seed_repo(root: Path) -> Path:
    """Create a one-file Python project that ruff reports exactly one F401 for."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "app.py").write_text(
        "import os\n"
        "\n"
        "\n"
        "def main():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=False)
    return root


@pytest.fixture()
def scan_env(tmp_path: Path) -> Iterator[ScanEnv]:
    """A hermetic DB + artifact dir + ScanService with only ruff enabled."""
    db_path = tmp_path / "state" / "scan.db"
    artifacts_dir = tmp_path / "state" / "artifacts"
    engine = create_sqlite_engine(db_path)
    ensure_schema(engine)
    session = Session(engine, expire_on_commit=False)
    config = AutoFixConfig(scanners=ScannersConfig(enabled=["ruff"], optional=["ruff"]))
    # The container runtime is not what this test is about, and the scan path
    # is fail-closed: with the default docker runtime a host that cannot honour
    # it refuses the scan (exit 9) instead of running the tools on the host.
    # Pin the host runtime so the scan runs, and the result says so honestly
    # (scanner_runtime: host).
    config.sandbox.runtime = "process"
    service = ScanService(config, artifacts_dir=artifacts_dir)
    try:
        yield session, artifacts_dir, service
    finally:
        session.close()
        engine.dispose()


def test_scan_stores_resolvable_evidence(scan_env: ScanEnv, tmp_path: Path) -> None:
    db, artifacts_dir, service = scan_env
    repo = _seed_repo(tmp_path / "repo")

    result = service.execute_scan(db, repo, mode="report")
    assert result.scanners_run == ["ruff"], result.scanners

    findings = db.query(FindingORM).all()
    # The *number* of findings depends on the runtime the scan ran in: inside a
    # container on Docker Desktop for Windows, bind-mounted files are seen as
    # executable, so ruff reports EXE002 there and not on the host. The finding
    # this test is about is the F401, so assert that it is there exactly once,
    # and that EVERY finding the run produced resolves to stored evidence.
    unused = [f for f in findings if f.rule_id == "F401"]
    assert len(unused) == 1, [(f.rule_id, f.file_path) for f in findings]
    finding = unused[0]
    assert finding.rule_family == normalize_rule_family("ruff", "F401")
    assert finding.sources_count == 1

    for found in findings:
        evidence_rows = (
            db.query(FindingEvidence).filter(FindingEvidence.finding_id == found.id).all()
        )
        assert len(evidence_rows) >= 1, found.rule_id

    evidence_rows = db.query(FindingEvidence).filter(FindingEvidence.finding_id == finding.id).all()
    assert len(evidence_rows) >= 1

    registry = service.artifacts_registry
    for evidence in evidence_rows:
        artifact = db.query(Artifact).filter(Artifact.id == evidence.artifact_id).first()
        assert artifact is not None, "evidence must point at a stored artifact"
        artifact_file = Path(artifact.path)
        assert artifact_file.exists(), "the artifact file must exist on disk"
        assert artifact_file.is_relative_to(artifacts_dir)

        digest = hashlib.sha256(artifact_file.read_bytes()).hexdigest()
        assert digest == artifact.checksum_sha256
        assert digest == evidence.artifact_checksum
        assert artifact.size_bytes == artifact_file.stat().st_size
        assert artifact.redaction_state == "redacted"

        locator = json.loads(evidence.locator or "{}")
        resolved = registry.resolve_evidence(db, evidence.artifact_id, locator)
        assert resolved["verified"] is True, resolved
        assert resolved["checksum_expected"] == digest
        assert resolved["checksum_actual"] == digest
        assert resolved["file_exists"] is True
        assert resolved["size_bytes"] == artifact_file.stat().st_size
        assert resolved["excerpt"], "a verified artifact must yield an excerpt"
        # The excerpt is the tool's own record of the observation it reported.
        assert finding.rule_id in resolved["excerpt"]

        # The raw envelope itself is the evidence document the excerpt came from.
        envelope = json.loads(artifact_file.read_text(encoding="utf-8"))
        assert envelope["scanner_id"] == "ruff"
        assert envelope["status"] == "completed"
        assert envelope["exit_code"] == 1
        assert envelope["parser_version"]

        executions = db.query(ScannerExecution).all()
        assert [e.scanner_name for e in executions] == ["ruff"]
        execution = executions[0]
        assert execution.status == "completed"
        assert execution.artifact_ref == artifact.id
        assert execution.raw_output_checksum == artifact.checksum_sha256
        # The count is the scanner's own, and it is runtime-dependent: inside
        # the container the bind-mounted file is seen as executable, so ruff
        # reports EXE002 there and not on the host (see the comment above).
        # What must hold everywhere is that the execution counted at least the
        # findings that were stored (grouping can only merge rows, never
        # invent them).
        assert execution.findings_count >= len(findings)

    runs = db.query(AnalysisRun).all()
    assert len(runs) == 1
    assert runs[0].matrix_id, "the run must record which support matrix produced it"


def test_resolve_evidence_never_raises_for_missing_artifact(scan_env: ScanEnv, tmp_path: Path) -> None:
    db, _artifacts_dir, service = scan_env
    repo = _seed_repo(tmp_path / "repo")
    service.execute_scan(db, repo, mode="report")
    registry = service.artifacts_registry

    unknown = registry.resolve_evidence(db, "does-not-exist")
    assert unknown["verified"] is False
    assert unknown["reason"] == "artifact_not_found"

    missing_id = registry.resolve_evidence(db, None)
    assert missing_id["verified"] is False
    assert missing_id["reason"] == "artifact_id_missing"

    # A stored row whose file was deleted afterwards must not raise either.
    artifact = db.query(Artifact).first()
    assert artifact is not None
    Path(artifact.path).unlink()
    gone = registry.resolve_evidence(db, artifact.id, {"line": 1})
    assert gone["verified"] is False
    assert gone["reason"] == "artifact_file_missing"
    assert gone["excerpt"] is None


def test_verify_artifact_detects_tampering(scan_env: ScanEnv, tmp_path: Path) -> None:
    db, _artifacts_dir, service = scan_env
    repo = _seed_repo(tmp_path / "repo")
    service.execute_scan(db, repo, mode="report")

    artifact = db.query(Artifact).first()
    assert artifact is not None
    registry = service.artifacts_registry
    assert registry.verify_artifact(artifact)["verified"] is True

    Path(artifact.path).write_text('{"tampered": true}', encoding="utf-8")
    tampered = registry.verify_artifact(artifact)
    assert tampered["verified"] is False
    assert tampered["reason"] == "checksum_mismatch"
    assert tampered["checksum_actual"] != tampered["checksum_expected"]


def test_save_artifact_redacts_aws_shaped_key(tmp_path: Path) -> None:
    """The strongest redactor wins: an AKIA-shaped key never reaches disk."""
    engine = create_sqlite_engine(tmp_path / "registry.db")
    ensure_schema(engine)
    session = Session(engine, expire_on_commit=False)
    try:
        registry = ArtifactRegistry(tmp_path / "artifacts")
        run = _make_run(session, "redaction")
        artifact = registry.save_artifact(
            session,
            run_id=run.id,
            artifact_type="scanner_raw_detect-secrets",
            content=json.dumps({"stdout": f'AWS Access Key: "{FAKE_AWS_KEY}"'}),
            redact=True,
        )
        assert artifact.redaction_state == "redacted"
        stored = Path(artifact.path).read_text(encoding="utf-8")
        assert FAKE_AWS_KEY not in stored
        assert "[REDACTED]" in stored

        resolved = registry.resolve_evidence(session, artifact.id)
        assert resolved["verified"] is True
        assert FAKE_AWS_KEY not in (resolved["excerpt"] or "")

        raw = registry.save_artifact(
            session,
            run_id=run.id,
            artifact_type="scanner_raw_raw",
            content=f"key={FAKE_AWS_KEY}",
            redact=False,
        )
        assert raw.redaction_state == "raw"
        assert FAKE_AWS_KEY in Path(raw.path).read_text(encoding="utf-8")
    finally:
        session.close()
        engine.dispose()


def _observation(scanner: str, rule_id: str, file_path: str, line: int, artifact: ArtifactRef) -> Finding:
    """Normalize one raw scanner finding for *scanner* against a shared artifact."""
    raws: list[dict[str, Any]] = [
        {
            "category": "secret",
            "rule_id": rule_id,
            "title": "Possible hardcoded password",
            "description": "Hardcoded password detected",
            "severity": "high",
            "confidence": "medium",
            "file_path": file_path,
            "start_line": line,
            "symbol": rule_id,
        }
    ]
    findings = normalize_findings(
        repository_id="repo-1",
        analysis_run_id="run-1",
        commit_sha="0" * 40,
        scanner_name=scanner,
        scanner_version="test-1",
        raw_findings=raws,
        artifact=artifact,
        tool_status="completed",
        parser_version="test-parser",
    )
    assert len(findings) == 1
    return findings[0]


def test_grouping_keeps_every_source_observation() -> None:
    """Two scanners, one defect: one group, two observations, one primary."""
    family_bandit = normalize_rule_family("bandit", "B105")
    family_ruff = normalize_rule_family("ruff", "S105")
    assert family_bandit == family_ruff == "secret.hardcoded-password"

    artifact: ArtifactRef = _artifact_ref("artifact-1", "a" * 64)
    bandit = _observation("bandit", "B105", "pkg/settings.py", 12, artifact)
    ruff = _observation("ruff", "S105", "pkg/settings.py", 12, artifact)

    # Severity/confidence are excluded from the fingerprint by contract, so these
    # two observations genuinely collide and must be de-duplicated.
    assert bandit.fingerprint == ruff.fingerprint
    assert bandit.fingerprint == compute_fingerprint(
        "repo-1", "secret.hardcoded-password", "pkg/settings.py", 12, "Possible hardcoded password"
    )

    grouped = group_findings([bandit, ruff])
    assert len(grouped) == 1
    merged = grouped[0]
    assert merged.sources_count == 2
    assert {source.scanner_name for source in merged.sources} == {"bandit", "ruff"}
    assert sum(1 for source in merged.sources if source.is_primary) == 1
    assert merged.sources[0].is_primary is True
    assert {source.artifact_id for source in merged.sources} == {"artifact-1"}
    assert {source.artifact_checksum for source in merged.sources} == {"a" * 64}


def test_grouping_raises_sources_count_but_never_downgrades_severity() -> None:
    artifact: ArtifactRef = _artifact_ref("artifact-2", "b" * 64)
    first = _observation("bandit", "B105", "app.py", 3, artifact)
    second = _observation("ruff", "S105", "app.py", 3, artifact)
    first.severity = "low"
    second.severity = "critical"

    grouped = group_findings([first, second])
    assert len(grouped) == 1
    assert grouped[0].severity == "critical"
    assert grouped[0].sources_count == 2


def test_grouping_keeps_unrelated_scanners_apart() -> None:
    artifact: ArtifactRef = _artifact_ref("artifact-3", "c" * 64)
    bandit = _observation("bandit", "B602", "app.py", 5, artifact)  # execution.shell-true
    ruff = _observation("ruff", "F401", "app.py", 5, artifact)  # ruff.f401
    grouped = group_findings([bandit, ruff])
    assert len(grouped) == 2


def test_secret_never_reaches_findings_or_stored_artifact(tmp_path: Path) -> None:
    """A secret finding must not persist the secret anywhere."""
    artifact: ArtifactRef = _artifact_ref("artifact-4", "d" * 64)
    title = f"Potential secret detected: AWS Access Key {FAKE_AWS_KEY}"
    findings = normalize_findings(
        repository_id="repo-1",
        analysis_run_id="run-1",
        commit_sha="0" * 40,
        scanner_name="detect-secrets",
        scanner_version="1.5.0",
        raw_findings=[
            {
                "category": "secret",
                "rule_id": "SECRET_AWS_KEY",
                "title": title,
                "description": f"Found AWS Access Key: {FAKE_AWS_KEY}",
                "severity": "critical",
                "confidence": "high",
                "file_path": "settings.py",
                "start_line": 2,
                "symbol": "AWS Access Key",
                "remediation": f"remove {FAKE_AWS_KEY}",
                "evidence": {"secret": FAKE_AWS_KEY, "line": f"key = '{FAKE_AWS_KEY}'"},
            }
        ],
        artifact=artifact,
        tool_status="completed",
        parser_version="test-parser",
    )
    assert len(findings) == 1
    finding = findings[0]
    assert FAKE_AWS_KEY not in finding.title
    assert FAKE_AWS_KEY not in (finding.description or "")
    assert FAKE_AWS_KEY not in (finding.remediation or "")
    assert FAKE_AWS_KEY not in json.dumps(finding.source_evidence)
    assert finding.rule_family == "secret.aws-access-key"
    assert "[REDACTED]" in finding.title

    # The same guarantee holds for the raw artifact bytes.
    engine = create_sqlite_engine(tmp_path / "sec.db")
    ensure_schema(engine)
    session = Session(engine, expire_on_commit=False)
    try:
        registry = ArtifactRegistry(tmp_path / "sec-artifacts")
        run = _make_run(session, "secret")
        stored = registry.save_artifact(
            session,
            run_id=run.id,
            artifact_type="scanner_raw_detect-secrets",
            content=json.dumps({"stdout": f"AKIA-shaped secret: {FAKE_AWS_KEY}"}),
        )
        text = Path(stored.path).read_text(encoding="utf-8")
        assert FAKE_AWS_KEY not in text
        resolved = registry.resolve_evidence(session, stored.id)
        assert resolved["verified"] is True
        assert FAKE_AWS_KEY not in (resolved["excerpt"] or "")
    finally:
        session.close()
        engine.dispose()


def test_registry_public_api_is_intact(tmp_path: Path) -> None:
    """api/routes.py and lifecycle_service.py depend on these exact signatures."""
    engine = create_sqlite_engine(tmp_path / "api.db")
    ensure_schema(engine)
    session = Session(engine, expire_on_commit=False)
    try:
        registry = ArtifactRegistry(tmp_path / "api-artifacts")
        run = _make_run(session, "api")
        artifact = registry.save_artifact(
            session, run.id, "scan_report", "hello", None, 7, True
        )
        assert registry.get_artifact(session, artifact.id) is not None
        assert [a.id for a in registry.list_artifacts(session, run.id)] == [artifact.id]
        bundle = registry.export_bundle(session, run.id, tmp_path / "bundle.tar.gz")
        assert bundle.exists()
    finally:
        session.close()
        engine.dispose()
