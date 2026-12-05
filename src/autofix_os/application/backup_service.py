"""Backup, validated restore, and state-database health checks.

All durable CodeMend state lives in one SQLite database plus an artifact
directory, so a backup is a local file operation. Two rules shape this module:

* **The snapshot must be WAL-safe.** The live database runs with
  ``PRAGMA journal_mode=WAL``, so copying ``autofix.db`` alone can miss committed
  transactions that still sit in ``autofix.db-wal``. ``VACUUM INTO`` produces a
  single consistent database file from the live connection and is what
  :meth:`BackupService.create_backup` uses.
* **A restore must never destroy the live database on a bad backup.** Every
  file in a bundle is checksum-verified and the staged database is integrity
  checked *before* the live database or artifact directory is touched. The old
  files are moved aside first and are put back if the swap fails.

A bundle written by :meth:`BackupService.create_backup` looks like::

    <backup-dir>/
        manifest.json      # format, tool/schema versions, SHA-256 + size of every file
        autofix.db         # consistent VACUUM INTO snapshot
        artifacts/<sha256> # one copy per artifact row, content-addressed

Restore rewrites the absolute ``artifacts.path`` values recorded in the
database so that the restored state points at the restored artifact directory.
Without that rewrite, a restore into a different data directory leaves every
artifact row pointing at the old machine's path.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from autofix_os.artifacts.registry import confine_to_root
from autofix_os.domain.exit_codes import ExitCode

MANIFEST_FILENAME = "manifest.json"
DATABASE_FILENAME = "autofix.db"
ARTIFACTS_DIRNAME = "artifacts"
BACKUP_FORMAT = "autofix-backup"
BACKUP_FORMAT_VERSION = 1
_DEFAULT_TOOL_VERSION = "0.1.0"
_DB_SIDECAR_SUFFIXES = ("-wal", "-shm")
MAX_MANIFEST_BYTES = 8 * 1024 * 1024


class BackupError(Exception):
    """A backup/restore request that cannot be carried out.

    Maps to exit code ``2`` (invalid arguments or state): missing database,
    non-empty destination, or an overwrite refused without ``--force``.
    """

    exit_code: int = int(ExitCode.INVALID_ARGUMENTS_OR_CONFIG)


class BackupValidationError(BackupError):
    """A bundle failed checksum, size, or SQLite integrity verification.

    Maps to exit code ``4`` (a check failed). Raised before any live file is
    replaced.
    """

    exit_code = int(ExitCode.SCANNER_OR_CHECK_FAILURE)


class BackupRecoveryError(BackupError):
    """The live-state swap failed *and* the rollback failed.

    The previous state is preserved under the staging directory named in the
    message; the operator must move it back by hand.
    """

    exit_code = int(ExitCode.INTERNAL_ERROR)


@dataclass(frozen=True)
class ArtifactRecord:
    """One artifact file captured in a bundle."""

    source_path: str
    bundle_path: str
    sha256: str
    size_bytes: int
    declared_checksum: str | None

    def to_document(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "bundle_path": self.bundle_path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "declared_checksum": self.declared_checksum,
        }

    @classmethod
    def from_document(cls, data: dict[str, Any]) -> ArtifactRecord:
        try:
            source_path = str(data["source_path"])
            bundle_path = str(data["bundle_path"])
            sha256 = str(data["sha256"])
            size_bytes = int(data["size_bytes"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BackupValidationError(f"malformed artifact entry in manifest: {exc}") from exc
        if not sha256:
            raise BackupValidationError("artifact entry has an empty sha256")
        declared = data.get("declared_checksum")
        declared_checksum = declared if isinstance(declared, str) and declared else None
        return cls(
            source_path=source_path,
            bundle_path=bundle_path,
            sha256=sha256,
            size_bytes=size_bytes,
            declared_checksum=declared_checksum,
        )


@dataclass(frozen=True)
class BackupManifest:
    """Parsed ``manifest.json`` of a backup bundle."""

    created_at: str
    tool_version: str
    schema_version: int
    database_path: str
    database_sha256: str
    database_size_bytes: int
    artifacts: tuple[ArtifactRecord, ...]
    source_data_dir: str
    source_db_path: str
    warnings: tuple[str, ...]
    format_version: int = BACKUP_FORMAT_VERSION

    def to_document(self) -> dict[str, Any]:
        return {
            "format": BACKUP_FORMAT,
            "format_version": self.format_version,
            "created_at": self.created_at,
            "tool_version": self.tool_version,
            "schema_version": self.schema_version,
            "database": {
                "file": self.database_path,
                "sha256": self.database_sha256,
                "size_bytes": self.database_size_bytes,
            },
            "artifacts": [record.to_document() for record in self.artifacts],
            "artifact_count": len(self.artifacts),
            "source": {
                "data_dir": self.source_data_dir,
                "db_path": self.source_db_path,
            },
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_document(cls, data: dict[str, Any]) -> BackupManifest:
        if not isinstance(data, dict):
            raise BackupValidationError("manifest root must be a JSON object")
        if data.get("format") != BACKUP_FORMAT:
            raise BackupValidationError(
                f"unrecognised backup format: {data.get('format')!r}; expected {BACKUP_FORMAT!r}"
            )
        try:
            format_version = int(data.get("format_version", 0))
        except (TypeError, ValueError) as exc:
            raise BackupValidationError(f"invalid format_version: {exc}") from exc
        if format_version != BACKUP_FORMAT_VERSION:
            raise BackupValidationError(
                f"unsupported backup format version {format_version}; this build "
                f"supports version {BACKUP_FORMAT_VERSION}"
            )
        database = data.get("database")
        if not isinstance(database, dict):
            raise BackupValidationError("manifest is missing its database section")
        database_path = str(database.get("file") or DATABASE_FILENAME)
        database_sha256 = str(database.get("sha256") or "")
        if not database_sha256:
            raise BackupValidationError("manifest database entry has an empty sha256")
        try:
            database_size_bytes = int(database.get("size_bytes", -1))
            schema_version = int(data.get("schema_version", 0))
        except (TypeError, ValueError) as exc:
            raise BackupValidationError(f"invalid numeric manifest field: {exc}") from exc
        raw_artifacts = data.get("artifacts", [])
        if not isinstance(raw_artifacts, list):
            raise BackupValidationError("manifest artifacts must be a list")
        artifacts: list[ArtifactRecord] = []
        for item in raw_artifacts:
            if not isinstance(item, dict):
                raise BackupValidationError("manifest artifact entries must be objects")
            artifacts.append(ArtifactRecord.from_document(item))
        raw_warnings = data.get("warnings", [])
        warnings = tuple(str(w) for w in raw_warnings) if isinstance(raw_warnings, list) else ()
        source = data.get("source")
        source_data_dir = ""
        source_db_path = ""
        if isinstance(source, dict):
            source_data_dir = str(source.get("data_dir") or "")
            source_db_path = str(source.get("db_path") or "")
        return cls(
            created_at=str(data.get("created_at") or ""),
            tool_version=str(data.get("tool_version") or "unknown"),
            schema_version=schema_version,
            database_path=database_path,
            database_sha256=database_sha256,
            database_size_bytes=database_size_bytes,
            artifacts=tuple(artifacts),
            source_data_dir=source_data_dir,
            source_db_path=source_db_path,
            warnings=warnings,
            format_version=format_version,
        )


@dataclass(frozen=True)
class RestoreResult:
    """Outcome of a completed restore."""

    backup_dir: str
    database_path: str
    schema_version: int
    artifacts_restored: int
    forced: bool
    bundle_tool_version: str
    current_tool_version: str
    warnings: tuple[str, ...]

    def to_document(self) -> dict[str, Any]:
        return {
            "status": "restored",
            "backup_dir": self.backup_dir,
            "database_path": self.database_path,
            "schema_version": self.schema_version,
            "artifacts_restored": self.artifacts_restored,
            "forced": self.forced,
            "bundle_tool_version": self.bundle_tool_version,
            "current_tool_version": self.current_tool_version,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class DbCheckReport:
    """Result of ``autofix db check``."""

    ok: bool
    database_path: str
    database_exists: bool
    integrity_check: str
    integrity_ok: bool
    foreign_key_violations: tuple[dict[str, Any], ...]
    journal_mode: str
    wal_enabled: bool
    schema_version: int
    table_count: int
    artifacts_table_present: bool
    artifacts_checked: int
    artifacts_ok: int
    artifacts_missing: tuple[str, ...]
    artifacts_mismatched: tuple[dict[str, Any], ...]
    errors: tuple[str, ...]

    def to_document(self) -> dict[str, Any]:
        return {
            "status": "ok" if self.ok else "failed",
            "ok": self.ok,
            "database": {
                "path": self.database_path,
                "exists": self.database_exists,
                "integrity_check": self.integrity_check,
                "integrity_ok": self.integrity_ok,
                "foreign_key_check": list(self.foreign_key_violations),
                "foreign_keys_ok": not self.foreign_key_violations,
                "journal_mode": self.journal_mode,
                "wal_enabled": self.wal_enabled,
                "schema_version": self.schema_version,
                "table_count": self.table_count,
            },
            "artifacts": {
                "table_present": self.artifacts_table_present,
                "checked": self.artifacts_checked,
                "ok": self.artifacts_ok,
                "missing": list(self.artifacts_missing),
                "mismatched": list(self.artifacts_mismatched),
            },
            "errors": list(self.errors),
        }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tool_version() -> str:
    try:
        return metadata.version("codemend")
    except metadata.PackageNotFoundError:
        return _DEFAULT_TOOL_VERSION


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path), timeout=30)
    connection.execute("PRAGMA busy_timeout=30000")
    return connection


def _integrity_status(db_path: Path) -> str:
    connection = _connect(db_path)
    try:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
    finally:
        connection.close()
    return " | ".join(str(row[0]) for row in rows) if rows else "unknown"


def _foreign_key_violations(db_path: Path) -> list[tuple[Any, ...]]:
    connection = _connect(db_path)
    try:
        return list(connection.execute("PRAGMA foreign_key_check").fetchall())
    finally:
        connection.close()


def _database_user_version(db_path: Path) -> int:
    connection = _connect(db_path)
    try:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])
    finally:
        connection.close()


def _database_has_rows(db_path: Path) -> bool:
    """True when *db_path* is a SQLite file holding at least one user table row."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False
    try:
        connection = _connect(db_path)
    except sqlite3.Error:
        # An unreadable file is still state we must not silently overwrite.
        return True
    try:
        table_rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for (table_name,) in table_rows:
            row = connection.execute(
                f"SELECT 1 FROM {_quote_identifier(str(table_name))} LIMIT 1"
            ).fetchone()
            if row is not None:
                return True
        return False
    except sqlite3.Error:
        return True
    finally:
        connection.close()


def _artifact_rows(db_path: Path) -> list[tuple[str, str, int]]:
    """Artifact ``(path, checksum, size)`` rows from a database snapshot."""
    connection = _connect(db_path)
    try:
        present = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artifacts'"
        ).fetchone()
        if present is None:
            return []
        rows = connection.execute(
            "SELECT path, checksum_sha256, size_bytes FROM artifacts"
        ).fetchall()
    finally:
        connection.close()
    return [(str(path), str(checksum or ""), int(size or 0)) for path, checksum, size in rows]


def _resolve_bundle_member(root: Path, relative: str) -> Path:
    """Resolve a manifest path and refuse anything escaping the bundle root."""
    root_resolved = root.resolve()
    candidate = (root / relative).resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise BackupValidationError(f"manifest path escapes the backup directory: {relative!r}")
    return candidate


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _set_wal_mode(db_path: Path) -> None:
    connection = _connect(db_path)
    try:
        connection.execute("PRAGMA journal_mode=WAL").fetchone()
        connection.commit()
    finally:
        connection.close()


class BackupService:
    """Create bundles, restore them safely, and check live state health."""

    def __init__(self, db_path: Path, artifacts_dir: Path) -> None:
        self.db_path = Path(db_path)
        self.artifacts_dir = Path(artifacts_dir)

    # ------------------------------------------------------------------
    # backup
    # ------------------------------------------------------------------
    def create_backup(self, destination: Path) -> BackupManifest:
        """Write a consistent bundle to *destination*, a new or empty directory."""
        destination = Path(destination).expanduser()
        if not self.db_path.is_file():
            raise BackupError(f"state database not found: {self.db_path}")
        if destination.exists():
            if not destination.is_dir():
                raise BackupError(f"backup destination is not a directory: {destination}")
            if any(destination.iterdir()):
                raise BackupError(
                    f"backup destination is not empty: {destination}; choose a new directory"
                )
        destination.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".autofix-backup-", dir=destination))
        published: list[Path] = []
        try:
            snapshot = staging / DATABASE_FILENAME
            self._vacuum_into(snapshot)
            integrity = _integrity_status(snapshot)
            if integrity != "ok":
                raise BackupValidationError(
                    f"consistent snapshot failed PRAGMA integrity_check: {integrity}"
                )
            schema_version = _database_user_version(snapshot)
            bundle_artifacts = staging / ARTIFACTS_DIRNAME
            bundle_artifacts.mkdir()
            warnings: list[str] = []
            records: list[ArtifactRecord] = []
            for source_path, declared_checksum, _declared_size in _artifact_rows(snapshot):
                source = confine_to_root(self.artifacts_dir, source_path)
                if source is None:
                    warnings.append(
                        f"artifact path outside the artifacts directory, not backed up: {source_path}"
                    )
                    continue
                if not source.is_file():
                    warnings.append(f"artifact file missing, not backed up: {source_path}")
                    continue
                digest = _sha256_file(source)
                size_bytes = source.stat().st_size
                if declared_checksum and declared_checksum != digest:
                    warnings.append(
                        f"artifact checksum differs from database row: {source_path}"
                    )
                bundle_path = f"{ARTIFACTS_DIRNAME}/{digest}"
                shutil.copyfile(source, staging / bundle_path)
                records.append(
                    ArtifactRecord(
                        source_path=source_path,
                        bundle_path=bundle_path,
                        sha256=digest,
                        size_bytes=size_bytes,
                        declared_checksum=declared_checksum or None,
                    )
                )
            manifest = BackupManifest(
                created_at=_utc_now_iso(),
                tool_version=_tool_version(),
                schema_version=schema_version,
                database_path=DATABASE_FILENAME,
                database_sha256=_sha256_file(snapshot),
                database_size_bytes=snapshot.stat().st_size,
                artifacts=tuple(records),
                source_data_dir=str(self.db_path.parent),
                source_db_path=str(self.db_path),
                warnings=tuple(warnings),
            )
            database_target = destination / DATABASE_FILENAME
            artifacts_target = destination / ARTIFACTS_DIRNAME
            manifest_target = destination / MANIFEST_FILENAME
            try:
                os.replace(snapshot, database_target)
                published.append(database_target)
                os.replace(bundle_artifacts, artifacts_target)
                published.append(artifacts_target)
                manifest_target.write_text(
                    json.dumps(manifest.to_document(), indent=2) + "\n", encoding="utf-8"
                )
            except BaseException:
                for created in published:
                    _remove_path(created)
                raise
            return manifest
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _vacuum_into(self, destination: Path) -> None:
        try:
            connection = _connect(self.db_path)
            try:
                connection.execute("VACUUM INTO ?", (str(destination),))
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise BackupError(f"could not create a consistent database snapshot: {exc}") from exc

    # ------------------------------------------------------------------
    # restore
    # ------------------------------------------------------------------
    def restore_backup(self, source: Path, *, force: bool = False) -> RestoreResult:
        """Verify *source* and atomically replace live state with it.

        Corrupt bundles are rejected before ``self.db_path`` or
        ``self.artifacts_dir`` is touched. A bundle is only allowed to replace
        existing data when *force* is true.
        """
        source = Path(source).expanduser()
        manifest_path = source / MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise BackupError(f"not a backup bundle (missing {MANIFEST_FILENAME}): {source}")
        try:
            # Backup bundles may come from removable or otherwise untrusted
            # storage. Bound the read before decoding/parsing so a hostile
            # manifest cannot allocate unbounded memory during restore.
            with manifest_path.open("rb") as handle:
                manifest_bytes = handle.read(MAX_MANIFEST_BYTES + 1)
            if len(manifest_bytes) > MAX_MANIFEST_BYTES:
                raise BackupValidationError(
                    "manifest exceeds the 8 MiB size limit"
                )
            raw = json.loads(manifest_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupValidationError(
                f"manifest is not readable UTF-8 JSON: {exc}"
            ) from exc
        manifest = BackupManifest.from_document(raw)

        bundle_db = _resolve_bundle_member(source, manifest.database_path)
        self._verify_all_members(source, manifest, bundle_db)

        if not force and self._live_state_exists():
            raise BackupError(
                "live state already contains data; pass --force to replace the database "
                "and artifact directory"
            )

        data_dir = self.db_path.parent
        data_dir.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".autofix-restore-", dir=data_dir))
        try:
            staged_db, staged_artifacts = self._stage_restore(
                source, manifest, bundle_db, staging
            )
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        self._replace_live_state(staging, staged_db, staged_artifacts)
        current_tool_version = _tool_version()
        warnings: list[str] = []
        if manifest.tool_version != current_tool_version:
            warnings.append(
                f"bundle was created by CodeMend {manifest.tool_version}; "
                f"this build is {current_tool_version}. The schema pass is additive, "
                "so the restore was allowed."
            )
        return RestoreResult(
            backup_dir=str(source),
            database_path=str(self.db_path),
            schema_version=manifest.schema_version,
            artifacts_restored=len(manifest.artifacts),
            forced=force,
            bundle_tool_version=manifest.tool_version,
            current_tool_version=current_tool_version,
            warnings=tuple(warnings),
        )

    def _verify_all_members(
        self, source: Path, manifest: BackupManifest, bundle_db: Path
    ) -> None:
        failures: list[str] = []
        if not bundle_db.is_file():
            failures.append(f"database missing from bundle: {bundle_db}")
        else:
            _collect_member_failure(
                failures,
                label="database",
                path=bundle_db,
                expected_sha256=manifest.database_sha256,
                expected_size=manifest.database_size_bytes,
            )
        for record in manifest.artifacts:
            try:
                member = _resolve_bundle_member(source, record.bundle_path)
            except BackupValidationError as exc:
                failures.append(str(exc))
                continue
            _collect_member_failure(
                failures,
                label=f"artifact {record.source_path}",
                path=member,
                expected_sha256=record.sha256,
                expected_size=record.size_bytes,
            )
        if failures:
            raise BackupValidationError(
                "backup validation failed (" + f"{len(failures)} problem(s)): " + "; ".join(failures)
            )
        integrity = _integrity_status(bundle_db)
        if integrity != "ok":
            raise BackupValidationError(
                f"backup database failed PRAGMA integrity_check: {integrity}"
            )
        foreign_key_violations = _foreign_key_violations(bundle_db)
        if foreign_key_violations:
            raise BackupValidationError(
                "backup database failed PRAGMA foreign_key_check: "
                f"{len(foreign_key_violations)} violation(s)"
            )
        bundle_schema_version = _database_user_version(bundle_db)
        if bundle_schema_version != manifest.schema_version:
            raise BackupValidationError(
                f"manifest schema version {manifest.schema_version} does not match "
                f"the backup database (PRAGMA user_version={bundle_schema_version})"
            )

    def _live_state_exists(self) -> bool:
        if _database_has_rows(self.db_path):
            return True
        if self.artifacts_dir.is_dir():
            for candidate in self.artifacts_dir.rglob("*"):
                if candidate.is_file():
                    return True
        return False

    def _stage_restore(
        self,
        source: Path,
        manifest: BackupManifest,
        bundle_db: Path,
        staging: Path,
    ) -> tuple[Path, Path]:
        staged_db = staging / DATABASE_FILENAME
        shutil.copyfile(bundle_db, staged_db)
        # Revalidate the bytes that will actually be installed. The source bundle
        # was checked earlier, but it may change between verification and copy.
        failures: list[str] = []
        _collect_member_failure(
            failures,
            label="database after staging",
            path=staged_db,
            expected_sha256=manifest.database_sha256,
            expected_size=manifest.database_size_bytes,
        )
        if failures:
            raise BackupValidationError(
                "backup changed during restore staging: " + "; ".join(failures)
            )
        staged_artifacts = staging / ARTIFACTS_DIRNAME
        staged_artifacts.mkdir()
        path_updates: list[tuple[str, str]] = []
        staged_members: dict[str, tuple[str, int]] = {}
        for record in manifest.artifacts:
            member = _resolve_bundle_member(source, record.bundle_path)
            file_name = Path(record.bundle_path).name
            if not file_name:
                raise BackupValidationError(
                    f"artifact entry has no file name: {record.bundle_path!r}"
                )
            expected_identity = (record.sha256, record.size_bytes)
            previous_identity = staged_members.get(file_name)
            if previous_identity is not None and previous_identity != expected_identity:
                raise BackupValidationError(
                    "backup contains artifact paths that collide at staged filename "
                    f"{file_name!r}"
                )
            staged_members[file_name] = expected_identity
            staged_member = staged_artifacts / file_name
            shutil.copyfile(member, staged_member)
            # Verify the staged copy rather than trusting the source path checked
            # before copying; this closes the validation-to-copy race.
            failures = []
            _collect_member_failure(
                failures,
                label=f"artifact {record.source_path} after staging",
                path=staged_member,
                expected_sha256=record.sha256,
                expected_size=record.size_bytes,
            )
            if failures:
                raise BackupValidationError(
                    "backup changed during restore staging: " + "; ".join(failures)
                )
            path_updates.append((record.source_path, str(self.artifacts_dir / file_name)))
        if path_updates:
            _rewrite_artifact_paths(staged_db, path_updates)
        _set_wal_mode(staged_db)
        integrity = _integrity_status(staged_db)
        if integrity != "ok":
            raise BackupValidationError(
                f"staged database failed PRAGMA integrity_check: {integrity}"
            )
        if _foreign_key_violations(staged_db):
            raise BackupValidationError("staged database failed PRAGMA foreign_key_check")
        return staged_db, staged_artifacts

    def _replace_live_state(
        self, staging: Path, staged_db: Path, staged_artifacts: Path
    ) -> None:
        rollback_dir = staging / "rollback"
        rollback_dir.mkdir()
        live_db = self.db_path
        live_artifacts = self.artifacts_dir
        rolled_back_db = rollback_dir / DATABASE_FILENAME
        rolled_back_artifacts = rollback_dir / ARTIFACTS_DIRNAME
        moved_sidecars: list[tuple[Path, Path]] = []
        installed_db = False
        installed_artifacts = False
        try:
            for suffix in _DB_SIDECAR_SUFFIXES:
                sidecar = Path(f"{live_db}{suffix}")
                if sidecar.exists():
                    saved = rollback_dir / sidecar.name
                    # Record the pair before moving it so rollback can also
                    # recover if a wrapper raises after the rename completed.
                    moved_sidecars.append((saved, sidecar))
                    os.replace(sidecar, saved)
            if live_db.exists():
                os.replace(live_db, rolled_back_db)
            if live_artifacts.exists():
                os.replace(live_artifacts, rolled_back_artifacts)
            os.replace(staged_db, live_db)
            installed_db = True
            os.replace(staged_artifacts, live_artifacts)
            installed_artifacts = True
        except Exception as exc:
            try:
                # Only remove paths that this restore installed. In particular,
                # a failure while moving the old database/artifacts into rollback
                # must never unlink the still-live original state.
                if installed_db and live_db.exists():
                    live_db.unlink()
                if installed_artifacts and live_artifacts.exists():
                    shutil.rmtree(live_artifacts)

                # Presence of the rollback copy is authoritative. This also
                # handles a rename that completed before an exception surfaced.
                if rolled_back_db.exists():
                    if live_db.exists():
                        live_db.unlink()
                    os.replace(rolled_back_db, live_db)
                if rolled_back_artifacts.exists():
                    if live_artifacts.exists():
                        shutil.rmtree(live_artifacts)
                    os.replace(rolled_back_artifacts, live_artifacts)

                for saved_sidecar, original_sidecar in moved_sidecars:
                    if saved_sidecar.exists():
                        if original_sidecar.exists():
                            original_sidecar.unlink()
                        os.replace(saved_sidecar, original_sidecar)
            except Exception as rollback_exc:
                raise BackupRecoveryError(
                    f"restore failed ({exc}) and the automatic rollback also failed "
                    f"({rollback_exc}); previous state is preserved under {rollback_dir}"
                ) from exc
            shutil.rmtree(staging, ignore_errors=True)
            raise BackupError(
                f"restore failed while replacing live state; previous state was kept: {exc}"
            ) from exc
        shutil.rmtree(staging, ignore_errors=True)

    # ------------------------------------------------------------------
    # db check
    # ------------------------------------------------------------------
    def run_check(self) -> DbCheckReport:
        """Run integrity, foreign-key, WAL, and artifact-checksum checks."""
        errors: list[str] = []
        integrity = "missing"
        integrity_ok = False
        journal_mode = "missing"
        schema_version = 0
        table_count = 0
        artifacts_table_present = False
        artifact_rows: list[tuple[str, str, int]] = []
        database_exists = self.db_path.is_file()

        if not database_exists:
            errors.append(f"database not found: {self.db_path}")
            foreign_key_violations: list[tuple[Any, ...]] = []
        else:
            foreign_key_violations = []
            try:
                connection = _connect(self.db_path)
                try:
                    integrity_rows = connection.execute("PRAGMA integrity_check").fetchall()
                    integrity = (
                        " | ".join(str(row[0]) for row in integrity_rows)
                        if integrity_rows
                        else "unknown"
                    )
                    integrity_ok = integrity == "ok"
                    foreign_key_violations = list(
                        connection.execute("PRAGMA foreign_key_check").fetchall()
                    )
                    journal_rows = connection.execute("PRAGMA journal_mode").fetchall()
                    journal_mode = str(journal_rows[0][0]).lower() if journal_rows else "unknown"
                    schema_version = int(
                        connection.execute("PRAGMA user_version").fetchone()[0]
                    )
                    table_count = int(
                        connection.execute(
                            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
                        ).fetchone()[0]
                    )
                    artifacts_table_present = (
                        connection.execute(
                            "SELECT 1 FROM sqlite_master "
                            "WHERE type='table' AND name='artifacts'"
                        ).fetchone()
                        is not None
                    )
                    if artifacts_table_present:
                        rows = connection.execute(
                            "SELECT path, checksum_sha256, size_bytes FROM artifacts"
                        ).fetchall()
                        artifact_rows = [
                            (str(path), str(checksum or ""), int(size or 0))
                            for path, checksum, size in rows
                        ]
                finally:
                    connection.close()
            except sqlite3.Error as exc:
                errors.append(f"could not inspect database: {exc}")
            if not integrity_ok and not errors:
                errors.append(f"PRAGMA integrity_check reported: {integrity}")

        fk_documents = tuple(
            {
                "table": str(row[0]),
                "rowid": row[1],
                "parent": str(row[2]),
                "fkid": row[3],
            }
            for row in foreign_key_violations
        )

        missing: list[str] = []
        mismatched: list[dict[str, Any]] = []
        for path_text, expected_checksum, expected_size in artifact_rows:
            artifact_path = Path(path_text)
            if not artifact_path.is_file():
                missing.append(path_text)
                continue
            actual_size = artifact_path.stat().st_size
            actual_checksum = _sha256_file(artifact_path)
            if actual_checksum != expected_checksum or actual_size != expected_size:
                mismatched.append(
                    {
                        "path": path_text,
                        "expected_sha256": expected_checksum,
                        "actual_sha256": actual_checksum,
                        "expected_size_bytes": expected_size,
                        "actual_size_bytes": actual_size,
                    }
                )
        wal_enabled = journal_mode == "wal"
        artifacts_ok = len(artifact_rows) - len(missing) - len(mismatched)
        ok = (
            database_exists
            and integrity_ok
            and not fk_documents
            and wal_enabled
            and not missing
            and not mismatched
            and not errors
        )
        return DbCheckReport(
            ok=ok,
            database_path=str(self.db_path),
            database_exists=database_exists,
            integrity_check=integrity,
            integrity_ok=integrity_ok,
            foreign_key_violations=fk_documents,
            journal_mode=journal_mode,
            wal_enabled=wal_enabled,
            schema_version=schema_version,
            table_count=table_count,
            artifacts_table_present=artifacts_table_present,
            artifacts_checked=len(artifact_rows),
            artifacts_ok=artifacts_ok,
            artifacts_missing=tuple(missing),
            artifacts_mismatched=tuple(mismatched),
            errors=tuple(errors),
        )


def _collect_member_failure(
    failures: list[str],
    *,
    label: str,
    path: Path,
    expected_sha256: str,
    expected_size: int,
) -> None:
    if not path.is_file():
        failures.append(f"{label}: file missing from bundle ({path})")
        return
    actual_size = path.stat().st_size
    if actual_size != expected_size:
        failures.append(
            f"{label}: size mismatch (manifest {expected_size} bytes, file {actual_size} bytes)"
        )
    actual_sha256 = _sha256_file(path)
    if actual_sha256 != expected_sha256:
        failures.append(
            f"{label}: checksum mismatch (manifest {expected_sha256}, file {actual_sha256})"
        )


def _rewrite_artifact_paths(db_path: Path, updates: list[tuple[str, str]]) -> None:
    """Point restored artifact rows at their new absolute location."""
    connection = _connect(db_path)
    try:
        present = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artifacts'"
        ).fetchone()
        if present is None:
            raise BackupValidationError(
                "backup manifest lists artifacts but the database has no artifacts table"
            )
        with connection:
            for source_path, target_path in updates:
                cursor = connection.execute(
                    "UPDATE artifacts SET path = ? WHERE path = ?",
                    (target_path, source_path),
                )
                if cursor.rowcount < 1:
                    raise BackupValidationError(
                        f"backup manifest lists an artifact the database does not reference: "
                        f"{source_path}"
                    )
    finally:
        connection.close()
