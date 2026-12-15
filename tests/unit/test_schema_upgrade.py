"""Upgrade-path tests: a pre-Phase-2 database must be healed, not broken.

``autofix_os.persistence.database.ensure_schema`` exists so that a developer's
existing state directory keeps working after Phase 2 adds a table and several
columns (``create_all`` only ever creates missing *tables*). These tests build a
legacy-shaped database by hand with raw SQL -- deliberately not from the current
ORM metadata, which would defeat the point -- and then assert the upgrade is
lossless, idempotent and actually usable by the ORM.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from autofix_os.db.models import (
    AnalysisRun,
    Approval,
    Artifact,
    CommandRecord,
    Finding,
    FindingEvidence,
    Plan,
    ScannerExecution,
)
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema

#: The pre-Phase-2 table shapes taken from the baseline Alembic revisions
#: (``3e45f2335302`` for findings, ``15cfe4cd6b35`` for scanner_executions).
LEGACY_DDL = [
    """
    CREATE TABLE repositories (
        id VARCHAR(36) NOT NULL PRIMARY KEY,
        provider VARCHAR(16) NOT NULL,
        display_name VARCHAR(255) NOT NULL,
        canonical_location VARCHAR(1024) NOT NULL,
        default_branch VARCHAR(255),
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )
    """,
    """
    CREATE TABLE analysis_runs (
        id VARCHAR(36) NOT NULL PRIMARY KEY,
        repository_id VARCHAR(36) NOT NULL,
        base_commit_sha VARCHAR(64) NOT NULL,
        started_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        finished_at DATETIME,
        status VARCHAR(32) NOT NULL,
        scanner_summary TEXT,
        environment_summary TEXT,
        error_summary TEXT
    )
    """,
    """
    CREATE TABLE findings (
        id VARCHAR(36) NOT NULL PRIMARY KEY,
        repository_id VARCHAR(36) NOT NULL,
        analysis_run_id VARCHAR(36),
        fingerprint VARCHAR(128) NOT NULL,
        category VARCHAR(64) NOT NULL,
        rule_id VARCHAR(128) NOT NULL,
        title VARCHAR(512) NOT NULL,
        description TEXT,
        severity VARCHAR(16) NOT NULL,
        confidence VARCHAR(16) NOT NULL,
        status VARCHAR(32) NOT NULL,
        file_path VARCHAR(1024),
        start_line INTEGER,
        end_line INTEGER,
        source_scanner VARCHAR(64) NOT NULL,
        source_evidence TEXT,
        scanner_version VARCHAR(64),
        commit_sha VARCHAR(64),
        first_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        last_seen_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )
    """,
    """
    CREATE TABLE scanner_executions (
        id VARCHAR(36) NOT NULL PRIMARY KEY,
        analysis_run_id VARCHAR(36) NOT NULL,
        scanner_name VARCHAR(64) NOT NULL,
        scanner_version VARCHAR(64),
        status VARCHAR(32) NOT NULL,
        started_at DATETIME,
        finished_at DATETIME,
        exit_code INTEGER,
        timeout_seconds INTEGER,
        artifact_ref VARCHAR(512),
        error_code VARCHAR(64),
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )
    """,
]

LEGACY_FINDING_ID = "legacy-finding-1"
LEGACY_EXECUTION_ID = "legacy-execution-1"


def _build_legacy_db(db_path: Path) -> None:
    connection = sqlite3.connect(db_path)
    try:
        for statement in LEGACY_DDL:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO repositories (id, provider, display_name, canonical_location)"
            " VALUES ('repo-1', 'local', 'legacy', '/tmp/legacy')"
        )
        connection.execute(
            "INSERT INTO analysis_runs (id, repository_id, base_commit_sha, status)"
            " VALUES ('run-1', 'repo-1', 'abc123', 'completed')"
        )
        connection.execute(
            "INSERT INTO findings (id, repository_id, analysis_run_id, fingerprint, category,"
            " rule_id, title, severity, confidence, status, source_scanner, file_path, start_line)"
            " VALUES (?, 'repo-1', 'run-1', 'fp-legacy', 'lint', 'F401',"
            " 'legacy finding', 'medium', 'high', 'discovered', 'ruff', 'app.py', 1)",
            (LEGACY_FINDING_ID,),
        )
        connection.execute(
            "INSERT INTO scanner_executions (id, analysis_run_id, scanner_name, status, exit_code)"
            " VALUES (?, 'run-1', 'ruff', 'completed', 0)",
            (LEGACY_EXECUTION_ID,),
        )
        connection.commit()
    finally:
        connection.close()


def test_ensure_schema_upgrades_legacy_database(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    _build_legacy_db(db_path)

    engine = create_sqlite_engine(db_path)
    try:
        added = ensure_schema(engine)
        assert added, "the upgrade must report what it added"

        inspector = inspect(engine)
        assert inspector.has_table("finding_evidence")

        finding_columns = {column["name"] for column in inspector.get_columns("findings")}
        for column in (
            "rule_family",
            "exploitability",
            "start_column",
            "end_column",
            "symbol",
            "remediation",
            "sources_count",
        ):
            assert column in finding_columns, f"findings.{column} was not added"

        execution_columns = {c["name"] for c in inspector.get_columns("scanner_executions")}
        for column in (
            "duration_seconds",
            "command_redacted",
            "raw_output_checksum",
            "parser_version",
            "capabilities",
            "requires_network",
            "findings_count",
            "reason",
        ):
            assert column in execution_columns, f"scanner_executions.{column} was not added"

        run_columns = {c["name"] for c in inspector.get_columns("analysis_runs")}
        assert "matrix_id" in run_columns
        assert "run_type" in run_columns

        evidence_columns = {c["name"] for c in inspector.get_columns("finding_evidence")}
        assert evidence_columns == {
            "id",
            "finding_id",
            "analysis_run_id",
            "scanner_name",
            "scanner_version",
            "rule_id",
            "tool_status",
            "artifact_id",
            "artifact_checksum",
            "locator",
            "excerpt",
            "payload",
            "is_primary",
            "created_at",
        }

        # Pre-existing rows survive and pick up the new defaults.
        with Session(engine, expire_on_commit=False) as session:
            finding = session.get(Finding, LEGACY_FINDING_ID)
            assert finding is not None, "the legacy finding must survive the upgrade"
            assert finding.sources_count == 1
            assert finding.rule_family is None
            assert finding.title == "legacy finding"

            execution = session.get(ScannerExecution, LEGACY_EXECUTION_ID)
            assert execution is not None
            assert execution.scanner_name == "ruff"
            assert execution.status == "completed"
            assert execution.findings_count == 0
            assert execution.requires_network is False

            # The upgraded schema is actually usable by the ORM: the new
            # provenance table accepts a row through the real FK.
            artifact = Artifact(
                analysis_run_id="run-1",
                artifact_type="scanner_raw_ruff",
                path=str(tmp_path / "raw.txt"),
                checksum_sha256="0" * 64,
                size_bytes=3,
                redaction_state="redacted",
            )
            session.add(artifact)
            session.flush()
            session.add(
                FindingEvidence(
                    finding_id=LEGACY_FINDING_ID,
                    analysis_run_id="run-1",
                    scanner_name="ruff",
                    rule_id="F401",
                    artifact_id=artifact.id,
                    artifact_checksum=artifact.checksum_sha256,
                    locator='{"path": "app.py", "line": 1}',
                    excerpt="[ruff] F401 at app.py:1",
                    is_primary=True,
                )
            )
            session.commit()
            assert session.query(FindingEvidence).count() == 1
    finally:
        engine.dispose()


def test_ensure_schema_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    _build_legacy_db(db_path)

    engine = create_sqlite_engine(db_path)
    try:
        first = ensure_schema(engine)
        assert first, "the first call must do the work"
        second = ensure_schema(engine)
        assert second == [], f"the second call must be a no-op, added: {second}"
        third = ensure_schema(engine)
        assert third == []
    finally:
        engine.dispose()


def test_ensure_schema_on_empty_database_creates_everything(tmp_path: Path) -> None:
    engine = create_sqlite_engine(tmp_path / "fresh.db")
    try:
        ensure_schema(engine)
        inspector = inspect(engine)
        for table in ("repositories", "analysis_runs", "findings", "finding_evidence", "artifacts"):
            assert inspector.has_table(table), f"{table} was not created"
        assert ensure_schema(engine) == []
    finally:
        engine.dispose()


def test_ensure_schema_adds_run_policy_digest_and_run_records(tmp_path: Path) -> None:
    """A pre-existing database gains the run-level records instead of breaking.

    The legacy shape above has no ``audit_events``, ``verification_checks``,
    ``plans``, ``approvals`` or ``commands`` tables and no ``policy_digest``
    column on ``analysis_runs``. ``create_all`` creates missing *tables* only,
    so the column has to come from the explicit upgrade path.
    """
    db_path = tmp_path / "legacy.db"
    _build_legacy_db(db_path)

    engine = create_sqlite_engine(db_path)
    try:
        added = ensure_schema(engine)
        assert "analysis_runs.policy_digest" in added, added

        inspector = inspect(engine)
        for table in ("plans", "approvals", "commands", "audit_events", "verification_checks"):
            assert inspector.has_table(table), f"{table} was not created"

        run_columns = {c["name"] for c in inspector.get_columns("analysis_runs")}
        assert "policy_digest" in run_columns

        # The new records are actually usable against the upgraded schema: the
        # legacy run row takes a digest and parents a plan, an approval and a
        # command through the real foreign keys.
        with Session(engine, expire_on_commit=False) as session:
            run = session.get(AnalysisRun, "run-1")
            assert run is not None
            run.policy_digest = "a" * 64

            plan = Plan(analysis_run_id="run-1", version=1, approval_state="pending")
            session.add(plan)
            session.flush()
            session.add(
                Approval(
                    plan_id=plan.id,
                    action="apply_candidate",
                    decision="approved",
                    patch_digest="b" * 64,
                )
            )
            session.add(
                CommandRecord(
                    analysis_run_id="run-1",
                    argv='["python", "-m", "pytest", "-q"]',
                    status="completed",
                    exit_code=0,
                )
            )
            session.commit()

            assert session.query(Plan).count() == 1
            assert session.query(Approval).count() == 1
            assert session.query(CommandRecord).count() == 1
            assert session.get(AnalysisRun, "run-1").policy_digest == "a" * 64
    finally:
        engine.dispose()
