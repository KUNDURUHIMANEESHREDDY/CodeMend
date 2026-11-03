"""Backup/restore and ``db check``: checksums, overwrite safety, failure safety.

Every test runs against throwaway SQLite files under ``tmp_path``. No network,
no real user state, no external services.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

import autofix_os.application.backup_service as backup_service_module
from autofix_os.application.backup_service import (
    BackupError,
    BackupRecoveryError,
    BackupService,
    BackupValidationError,
)
from autofix_os.cli.main import app as APP
from autofix_os.db.models import AnalysisRun, Artifact, AuditEvent, Repository
from autofix_os.persistence.database import get_session, init_db


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seed_state(data_dir: Path) -> tuple[Path, Path, str]:
    """Create a live database with one run, one audit event, and one artifact."""
    db_path = data_dir / "autofix.db"
    artifacts_dir = data_dir / "artifacts"
    artifacts_dir.mkdir(parents=True)
    init_db(db_path)
    artifact_file = artifacts_dir / "scan-output.json"
    artifact_file.write_text('{"findings": []}\n', encoding="utf-8")
    checksum = _sha256(artifact_file)
    size_bytes = artifact_file.stat().st_size
    with get_session(db_path) as db:
        repository = Repository(
            provider="local", display_name="demo", canonical_location="C:/demo"
        )
        db.add(repository)
        db.flush()
        run = AnalysisRun(
            repository_id=repository.id,
            base_commit_sha="a" * 40,
            status="completed",
            run_type="report",
        )
        db.add(run)
        db.flush()
        db.add(
            Artifact(
                analysis_run_id=run.id,
                artifact_type="scanner_output",
                path=str(artifact_file),
                checksum_sha256=checksum,
                size_bytes=size_bytes,
            )
        )
        db.add(
            AuditEvent(
                repository_id=repository.id,
                analysis_run_id=run.id,
                event_type="scan_started",
                actor="test",
            )
        )
        run_id = run.id
    return db_path, artifact_file, run_id


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------
def test_create_backup_writes_manifest_database_and_artifacts(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, _run_id = _seed_state(data_dir)
    target = tmp_path / "bundle"

    manifest = BackupService(db_path, data_dir / "artifacts").create_backup(target)

    assert manifest.format_version == 1
    assert manifest.tool_version
    assert manifest.schema_version == 0
    assert manifest.database_path == "autofix.db"
    assert manifest.database_size_bytes == (target / "autofix.db").stat().st_size
    assert manifest.database_sha256 == _sha256(target / "autofix.db")
    assert len(manifest.artifacts) == 1
    record = manifest.artifacts[0]
    assert record.source_path == str(artifact_file)
    assert record.bundle_path.startswith("artifacts/")
    assert (target / record.bundle_path).is_file()
    assert _sha256(target / record.bundle_path) == record.sha256

    document = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert document["format"] == "autofix-backup"
    assert document["database"]["sha256"] == manifest.database_sha256
    assert document["artifacts"][0]["sha256"] == record.sha256
    # The snapshot is a working SQLite database.
    connection = sqlite3.connect(str(target / "autofix.db"))
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        connection.close()


def test_create_backup_refuses_non_empty_destination(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, _artifact, _run_id = _seed_state(data_dir)
    target = tmp_path / "bundle"
    target.mkdir()
    (target / "keep-me.txt").write_text("do not delete", encoding="utf-8")

    with pytest.raises(BackupError, match="not empty"):
        BackupService(db_path, data_dir / "artifacts").create_backup(target)
    assert (target / "keep-me.txt").read_text(encoding="utf-8") == "do not delete"


def test_create_backup_requires_a_database(tmp_path: Path) -> None:
    service = BackupService(tmp_path / "missing" / "autofix.db", tmp_path / "artifacts")
    with pytest.raises(BackupError, match="not found"):
        service.create_backup(tmp_path / "bundle")


# ---------------------------------------------------------------------------
# restore: success, overwrite safety, failure safety
# ---------------------------------------------------------------------------
def test_restore_round_trip_replaces_state_and_rewrites_artifact_paths(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    manifest = service.create_backup(bundle)
    bundled_artifact_name = Path(manifest.artifacts[0].bundle_path).name

    # Destroy the live state, as an operator recovering from data loss would.
    with get_session(db_path) as db:
        db.query(Artifact).delete()
        db.query(AuditEvent).delete()
        db.query(AnalysisRun).delete()
        db.query(Repository).delete()
    artifact_file.unlink()

    result = service.restore_backup(bundle, force=True)

    assert result.artifacts_restored == 1
    assert result.bundle_tool_version == result.current_tool_version
    assert result.warnings == ()
    with get_session(db_path) as db:
        restored_run = db.execute(
            select(AnalysisRun).where(AnalysisRun.id == run_id)
        ).scalar_one()
        assert restored_run.status == "completed"
        restored_artifact = db.execute(select(Artifact)).scalar_one()
        assert restored_artifact.checksum_sha256 == manifest.artifacts[0].sha256
        restored_path = Path(restored_artifact.path)
        assert restored_path.parent == data_dir / "artifacts"
        assert restored_path.name == bundled_artifact_name
        assert restored_path.is_file()
        assert _sha256(restored_path) == restored_artifact.checksum_sha256


def test_restore_into_fresh_directory_needs_no_force(tmp_path: Path) -> None:
    source_data = tmp_path / "source"
    db_path, _artifact, run_id = _seed_state(source_data)
    bundle = tmp_path / "bundle"
    BackupService(db_path, source_data / "artifacts").create_backup(bundle)

    fresh_db = tmp_path / "fresh" / "autofix.db"
    service = BackupService(fresh_db, tmp_path / "fresh" / "artifacts")
    result = service.restore_backup(bundle)

    assert result.forced is False
    assert fresh_db.is_file()
    with get_session(fresh_db) as db:
        restored = db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
        assert restored.id == run_id


def test_restore_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)

    with pytest.raises(BackupError, match="--force"):
        service.restore_backup(bundle)

    # The refusal happened before any live file was touched.
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
    assert artifact_file.read_text(encoding="utf-8") == '{"findings": []}\n'



def test_restore_rejects_oversized_manifest_before_parsing_and_preserves_live_state(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "oversized-bundle"
    bundle.mkdir()
    (bundle / "manifest.json").write_bytes(
        b" " * (backup_service_module.MAX_MANIFEST_BYTES + 1)
    )
    database_before = db_path.read_bytes()
    artifact_before = artifact_file.read_bytes()

    with pytest.raises(BackupValidationError, match="8 MiB size limit"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == database_before
    assert artifact_file.read_bytes() == artifact_before
    with get_session(db_path) as db:
        assert db.execute(
            select(AnalysisRun).where(AnalysisRun.id == run_id)
        ).scalar_one()
    assert list(data_dir.glob(".autofix-restore-*")) == []


def test_restore_rejects_non_utf8_manifest_as_validation_error(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "invalid-utf8-bundle"
    bundle.mkdir()
    (bundle / "manifest.json").write_bytes(b"\\xff")
    database_before = db_path.read_bytes()
    artifact_before = artifact_file.read_bytes()

    with pytest.raises(BackupValidationError, match="UTF-8 JSON"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == database_before
    assert artifact_file.read_bytes() == artifact_before
    with get_session(db_path) as db:
        assert db.execute(
            select(AnalysisRun).where(AnalysisRun.id == run_id)
        ).scalar_one()
    assert list(data_dir.glob(".autofix-restore-*")) == []


def test_corrupt_artifact_checksum_is_rejected_and_live_state_preserved(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    manifest = service.create_backup(bundle)

    bundled_artifact = bundle / manifest.artifacts[0].bundle_path
    bundled_artifact.write_bytes(bundled_artifact.read_bytes() + b"tampered")
    db_before = db_path.read_bytes()
    artifact_before = artifact_file.read_bytes()

    with pytest.raises(BackupValidationError, match="checksum mismatch"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    assert artifact_file.read_bytes() == artifact_before
    # No staging directory is left behind by a rejected restore.
    assert list(data_dir.glob(".autofix-restore-*")) == []
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()


def test_corrupt_database_checksum_is_rejected_and_live_state_preserved(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)

    bundled_db = bundle / "autofix.db"
    data = bytearray(bundled_db.read_bytes())
    data[-1] ^= 0xFF
    bundled_db.write_bytes(bytes(data))
    db_before = db_path.read_bytes()
    artifact_before = artifact_file.read_bytes()

    with pytest.raises(BackupValidationError, match="checksum mismatch"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    assert artifact_file.read_bytes() == artifact_before
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()


def test_missing_manifest_is_refused_as_invalid_bundle(tmp_path: Path) -> None:
    service = BackupService(tmp_path / "data" / "autofix.db", tmp_path / "data" / "artifacts")
    with pytest.raises(BackupError, match="manifest.json"):
        service.restore_backup(tmp_path / "not-a-bundle")


# ---------------------------------------------------------------------------
# db check
# ---------------------------------------------------------------------------
def test_db_check_reports_healthy_state(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, _artifact, _run_id = _seed_state(data_dir)

    report = BackupService(db_path, data_dir / "artifacts").run_check()

    assert report.ok is True
    assert report.integrity_ok is True
    assert report.integrity_check == "ok"
    assert report.foreign_key_violations == ()
    assert report.journal_mode == "wal"
    assert report.wal_enabled is True
    assert report.artifacts_checked == 1
    assert report.artifacts_ok == 1
    document = report.to_document()
    assert document["status"] == "ok"
    assert document["database"]["integrity_check"] == "ok"
    assert document["artifacts"]["checked"] == 1


def test_db_check_detects_artifact_checksum_mismatch(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, _run_id = _seed_state(data_dir)
    artifact_file.write_bytes(b"X" * artifact_file.stat().st_size)

    report = BackupService(db_path, data_dir / "artifacts").run_check()

    assert report.ok is False
    assert report.artifacts_ok == 0
    assert len(report.artifacts_mismatched) == 1
    assert report.artifacts_mismatched[0]["path"] == str(artifact_file)


def test_db_check_detects_missing_artifact(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, _run_id = _seed_state(data_dir)
    artifact_file.unlink()

    report = BackupService(db_path, data_dir / "artifacts").run_check()

    assert report.ok is False
    assert list(report.artifacts_missing) == [str(artifact_file)]


def test_db_check_flags_non_wal_database(tmp_path: Path) -> None:
    db_path = tmp_path / "plain" / "autofix.db"
    db_path.parent.mkdir()
    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        connection.commit()
    finally:
        connection.close()

    report = BackupService(db_path, tmp_path / "plain" / "artifacts").run_check()

    assert report.database_exists is True
    assert report.integrity_ok is True
    assert report.journal_mode != "wal"
    assert report.wal_enabled is False
    assert report.ok is False


def test_db_check_handles_missing_database(tmp_path: Path) -> None:
    report = BackupService(
        tmp_path / "nope" / "autofix.db", tmp_path / "nope" / "artifacts"
    ).run_check()

    assert report.ok is False
    assert report.database_exists is False
    assert report.errors


# ---------------------------------------------------------------------------
# CLI wiring: stable exit codes and JSON on stdout
# ---------------------------------------------------------------------------
def test_cli_backup_create_check_and_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    _seed_state(data_dir)
    runner = CliRunner()

    create = runner.invoke(APP, ["--json", "backup", "create", str(tmp_path / "bundle")])
    assert create.exit_code == 0, create.stdout
    created = json.loads(create.stdout)
    assert created["status"] == "created"
    assert created["database"]["sha256"]
    assert created["artifact_count"] == 1

    check = runner.invoke(APP, ["db", "check", "--json"])
    assert check.exit_code == 0, check.stdout
    report = json.loads(check.stdout)
    assert report["ok"] is True

    restore = runner.invoke(
        APP, ["--json", "backup", "restore", str(tmp_path / "bundle"), "--force"]
    )
    assert restore.exit_code == 0, restore.stdout
    restored = json.loads(restore.stdout)
    assert restored["status"] == "restored"
    assert restored["artifacts_restored"] == 1
    assert restored["forced"] is True
    assert restored["bundle_tool_version"] == restored["current_tool_version"]
    assert restored["warnings"] == []

    # Corrupting a live artifact makes `db check` fail with the check exit code (4).
    artifact = next((data_dir / "artifacts").iterdir())
    artifact.write_bytes(b"corrupted")
    failed = runner.invoke(APP, ["db", "check", "--json"])
    assert failed.exit_code == 4, failed.stdout
    assert json.loads(failed.stdout)["ok"] is False

# ---------------------------------------------------------------------------
# failed swap: automatic rollback
# ---------------------------------------------------------------------------
def test_failed_swap_restores_the_previous_database_and_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    artifact_before = artifact_file.read_bytes()
    live_artifacts = data_dir / "artifacts"

    real_replace = backup_service_module.os.replace

    def failing_replace(src: object, dst: object, *args: object, **kwargs: object) -> None:
        src_path = Path(str(src))
        # Fail only when the staged artifact directory is about to become live,
        # i.e. after the staged database has already been installed.
        if (
            Path(str(dst)) == live_artifacts
            and src_path.name == "artifacts"
            and src_path.parent.name.startswith(".autofix-restore-")
        ):
            raise OSError("injected swap failure")
        real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(backup_service_module.os, "replace", failing_replace)

    with pytest.raises(BackupError, match="previous state was kept"):
        service.restore_backup(bundle, force=True)

    # The old database and artifact are back in place; the staged new DB is gone.
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
    assert artifact_file.read_bytes() == artifact_before
    assert sorted(p.name for p in live_artifacts.iterdir()) == [artifact_file.name]
    assert list(data_dir.glob(".autofix-restore-*")) == []


# ---------------------------------------------------------------------------
# failure while moving previous state: preserve untouched live paths
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("failure_point", ["database", "artifacts"])
def test_failure_while_staging_previous_state_preserves_live_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    artifact_before = artifact_file.read_bytes()
    live_artifacts = data_dir / "artifacts"
    real_replace = backup_service_module.os.replace

    def failing_replace(src: object, dst: object, *args: object, **kwargs: object) -> None:
        src_path = Path(str(src))
        dst_path = Path(str(dst))
        if failure_point == "database" and src_path == db_path and dst_path.name == "autofix.db" and dst_path.parent.name == "rollback":
            raise OSError("injected failure moving previous database")
        if failure_point == "artifacts" and src_path == live_artifacts and dst_path.name == "artifacts" and dst_path.parent.name == "rollback":
            raise OSError("injected failure moving previous artifacts")
        real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(backup_service_module.os, "replace", failing_replace)

    with pytest.raises(BackupError, match="previous state was kept"):
        service.restore_backup(bundle, force=True)

    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
    assert artifact_file.read_bytes() == artifact_before
    assert sorted(path.name for path in live_artifacts.iterdir()) == [artifact_file.name]
    assert list(data_dir.glob(".autofix-restore-*")) == []


# ---------------------------------------------------------------------------
# rollback failure: retain operator-recoverable state
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rollback_failure", ["database", "artifacts"])
def test_failed_automatic_rollback_preserves_recovery_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rollback_failure: str,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    artifact_before = artifact_file.read_bytes()
    live_artifacts = data_dir / "artifacts"
    real_replace = backup_service_module.os.replace

    def failing_replace(src: object, dst: object, *args: object, **kwargs: object) -> None:
        src_path = Path(str(src))
        dst_path = Path(str(dst))
        # Fail the new-artifact installation after the new database is live.
        if (
            dst_path == live_artifacts
            and src_path.name == "artifacts"
            and src_path.parent.name.startswith(".autofix-restore-")
        ):
            raise OSError("injected staged artifact installation failure")
        # Exercise both points where automatic recovery can itself fail.
        if (
            rollback_failure == "database"
            and src_path.parent.name == "rollback"
            and src_path.name == "autofix.db"
            and dst_path == db_path
        ):
            raise OSError("injected rollback database restoration failure")
        if (
            rollback_failure == "artifacts"
            and src_path.parent.name == "rollback"
            and src_path.name == "artifacts"
            and dst_path == live_artifacts
        ):
            raise OSError("injected rollback artifacts restoration failure")
        real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(backup_service_module.os, "replace", failing_replace)

    with pytest.raises(BackupRecoveryError, match="automatic rollback also failed"):
        service.restore_backup(bundle, force=True)

    staging_dirs = list(data_dir.glob(".autofix-restore-*"))
    assert len(staging_dirs) == 1
    rollback_dir = staging_dirs[0] / "rollback"
    assert (rollback_dir / "artifacts" / artifact_file.name).read_bytes() == artifact_before

    if rollback_failure == "database":
        assert (rollback_dir / "autofix.db").is_file()
        with get_session(rollback_dir / "autofix.db") as db:
            assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
    else:
        # The database rollback completed before artifact restoration failed.
        with get_session(db_path) as db:
            assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
        assert not (rollback_dir / "autofix.db").exists()


# ---------------------------------------------------------------------------
# concurrent writer: the snapshot is consistent and WAL-aware
# ---------------------------------------------------------------------------
def test_create_backup_with_a_concurrent_writer_produces_a_consistent_snapshot(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, _artifact, run_id = _seed_state(data_dir)
    stop = threading.Event()
    failures: list[BaseException] = []
    committed = {"count": 0}

    def writer() -> None:
        while not stop.is_set():
            try:
                with get_session(db_path) as db:
                    repository = db.execute(select(Repository)).scalars().first()
                    assert repository is not None
                    db.add(
                        AuditEvent(
                            repository_id=repository.id,
                            analysis_run_id=run_id,
                            event_type="concurrent_write",
                            actor="writer",
                        )
                    )
                committed["count"] += 1
            except Exception as exc:  # writer contention is not the property under test
                message = str(exc).lower()
                if "locked" in message or "busy" in message:
                    time.sleep(0.01)
                    continue
                failures.append(exc)
                return
            time.sleep(0.005)

    thread = threading.Thread(target=writer, name="backup-concurrent-writer")
    thread.start()
    try:
        deadline = time.time() + 15
        while committed["count"] < 3 and time.time() < deadline:
            time.sleep(0.02)
        assert committed["count"] >= 3, "writer did not commit before the backup started"
        manifest = BackupService(db_path, data_dir / "artifacts").create_backup(
            tmp_path / "bundle"
        )
    finally:
        stop.set()
        thread.join(timeout=30)

    assert not thread.is_alive()
    assert failures == []
    assert manifest.database_sha256

    connection = sqlite3.connect(str(tmp_path / "bundle" / "autofix.db"))
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        seed_rows = connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE event_type = 'scan_started'"
        ).fetchone()[0]
        written_rows = connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE event_type = 'concurrent_write'"
        ).fetchone()[0]
    finally:
        connection.close()
    # The snapshot is a point-in-time view: it contains the seed state plus the
    # writes committed before VACUUM INTO began, and never more than were committed.
    assert seed_rows == 1
    assert 3 <= written_rows <= committed["count"]


# ---------------------------------------------------------------------------
# cross-version bundles: format gate, manifest/DB consistency, tool-version warning
# ---------------------------------------------------------------------------
def _rewrite_manifest(bundle: Path, **changes: object) -> None:
    path = bundle / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document.update(changes)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


@pytest.mark.parametrize("format_version", [0, 2])
def test_restore_rejects_an_unknown_bundle_format_version(
    tmp_path: Path, format_version: int
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    _rewrite_manifest(bundle, format_version=format_version)
    db_before = db_path.read_bytes()

    with pytest.raises(BackupValidationError, match="format version"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
    assert artifact_file.is_file()


def test_restore_rejects_manifest_schema_version_that_disagrees_with_the_database(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    _rewrite_manifest(bundle, schema_version=7)
    db_before = db_path.read_bytes()

    with pytest.raises(BackupValidationError, match="schema version"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
    assert artifact_file.is_file()


def test_restore_allows_a_different_tool_version_with_a_warning(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    _rewrite_manifest(bundle, tool_version="9.9.9")

    result = service.restore_backup(bundle, force=True)

    assert result.bundle_tool_version == "9.9.9"
    assert result.current_tool_version != "9.9.9"
    assert any("9.9.9" in warning for warning in result.warnings)
    with get_session(db_path) as db:
        assert db.execute(select(AnalysisRun).where(AnalysisRun.id == run_id)).scalar_one()
        restored_artifact = db.execute(select(Artifact)).scalar_one()
    restored_path = Path(restored_artifact.path)
    assert restored_path.is_file()
    assert restored_path.parent == data_dir / "artifacts"
    assert artifact_file.exists() is False  # restore uses content-addressed names

def test_restore_revalidates_artifact_bytes_after_staging_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    manifest = service.create_backup(bundle)
    bundled_artifact = bundle / manifest.artifacts[0].bundle_path
    db_before = db_path.read_bytes()
    live_artifact_before = artifact_file.read_bytes()

    real_copyfile = backup_service_module.shutil.copyfile

    def replace_artifact_before_copy(
        src: object, dst: object, *args: object, **kwargs: object
    ) -> None:
        if Path(str(src)) == bundled_artifact:
            bundled_artifact.write_bytes(b"replacement after initial verification")
        real_copyfile(src, dst, *args, **kwargs)

    monkeypatch.setattr(
        backup_service_module.shutil, "copyfile", replace_artifact_before_copy
    )

    with pytest.raises(
        BackupValidationError,
        match="changed during restore staging.*checksum mismatch",
    ):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    assert artifact_file.read_bytes() == live_artifact_before
    assert list(data_dir.glob(".autofix-restore-*")) == []
    with get_session(db_path) as db:
        assert db.execute(
            select(AnalysisRun).where(AnalysisRun.id == run_id)
        ).scalar_one()


def test_restore_revalidates_database_bytes_after_staging_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    service.create_backup(bundle)
    bundled_db = bundle / "autofix.db"
    db_before = db_path.read_bytes()
    artifact_before = artifact_file.read_bytes()

    real_copyfile = backup_service_module.shutil.copyfile

    def replace_database_before_copy(
        src: object, dst: object, *args: object, **kwargs: object
    ) -> None:
        if Path(str(src)) == bundled_db:
            with bundled_db.open("ab") as handle:
                handle.write(b"replacement after initial verification")
        real_copyfile(src, dst, *args, **kwargs)

    monkeypatch.setattr(
        backup_service_module.shutil, "copyfile", replace_database_before_copy
    )

    with pytest.raises(
        BackupValidationError,
        match="changed during restore staging.*checksum mismatch",
    ):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    assert artifact_file.read_bytes() == artifact_before
    assert list(data_dir.glob(".autofix-restore-*")) == []
    with get_session(db_path) as db:
        assert db.execute(
            select(AnalysisRun).where(AnalysisRun.id == run_id)
        ).scalar_one()

def test_restore_rejects_distinct_artifacts_with_colliding_staged_filenames(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    db_path, artifact_file, run_id = _seed_state(data_dir)
    service = BackupService(db_path, data_dir / "artifacts")
    bundle = tmp_path / "bundle"
    manifest = service.create_backup(bundle)

    original = dict(manifest.artifacts[0].to_document())
    alternate_dir = bundle / "alternate"
    alternate_dir.mkdir()
    alternate_member = alternate_dir / Path(original["bundle_path"]).name
    alternate_member.write_bytes(b"different artifact bytes")
    alternate = {
        **original,
        "source_path": str(data_dir / "artifacts" / "second-artifact.json"),
        "bundle_path": f"alternate/{alternate_member.name}",
        "sha256": _sha256(alternate_member),
        "size_bytes": alternate_member.stat().st_size,
    }
    _rewrite_manifest(bundle, artifacts=[original, alternate])

    db_before = db_path.read_bytes()
    artifact_before = artifact_file.read_bytes()

    with pytest.raises(BackupValidationError, match="collide at staged filename"):
        service.restore_backup(bundle, force=True)

    assert db_path.read_bytes() == db_before
    assert artifact_file.read_bytes() == artifact_before
    assert list(data_dir.glob(".autofix-restore-*")) == []
    with get_session(db_path) as db:
        assert db.execute(
            select(AnalysisRun).where(AnalysisRun.id == run_id)
        ).scalar_one()
