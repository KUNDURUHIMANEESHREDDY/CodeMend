"""The Alembic chain must be replayable against a database the app already healed.

The application never runs Alembic: every process calls
``autofix_os.persistence.database.ensure_schema`` (``create_all`` + additive
``ALTER TABLE``), so a real deployment's database already contains
``plans``/``approvals``/``commands`` and ``analysis_runs.policy_digest`` before an
operator stamps it and migrates. A revision that adds those objects unguarded
therefore dies with ``duplicate column name`` / ``table already exists`` on the
only database shape that actually exists.

These tests drive the real ``alembic`` command line in a subprocess against a
private SQLite file, so nothing here depends on the app's own schema helper.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from autofix_os.db.models import Base
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The revision the run-records work branched from. A database at this stamp
#: already carries the Phase 2 evidence trail but not the run records.
BASE_REVISION = "a7c41f0be2d9"


def _alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["AUTOFIX_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(REPO_ROOT / "alembic.ini"), *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def _head_revision() -> str:
    result = _alembic(Path("unused.db"), "heads")
    assert result.returncode == 0, result.stderr
    return result.stdout.split()[0]


def _version(db_path: Path) -> str:
    connection = sqlite3.connect(db_path)
    try:
        return str(connection.execute("select version_num from alembic_version").fetchone()[0])
    finally:
        connection.close()


def _app_created_database(db_path: Path) -> None:
    """A database exactly as the application leaves it: healed by ensure_schema."""
    engine = create_sqlite_engine(db_path)
    try:
        ensure_schema(engine)
    finally:
        engine.dispose()
    # The tables the run-records revision is about already exist.
    connection = sqlite3.connect(db_path)
    try:
        tables = {row[0] for row in connection.execute("select name from sqlite_master where type='table'")}
        columns = {row[1] for row in connection.execute("pragma table_info(analysis_runs)")}
    finally:
        connection.close()
    assert {"plans", "approvals", "commands"} <= tables
    assert "policy_digest" in columns


def test_a_fresh_database_upgrades_to_head(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh.db"

    result = _alembic(db_path, "upgrade", "head")

    assert result.returncode == 0, result.stderr
    assert _version(db_path) == _head_revision()
    connection = sqlite3.connect(db_path)
    try:
        tables = {row[0] for row in connection.execute("select name from sqlite_master where type='table'")}
    finally:
        connection.close()
    assert {"plans", "approvals", "commands"} <= tables


def test_upgrading_a_self_healed_database_does_not_raise(tmp_path: Path) -> None:
    db_path = tmp_path / "healed.db"
    _app_created_database(db_path)
    stamped = _alembic(db_path, "stamp", BASE_REVISION)
    assert stamped.returncode == 0, stamped.stderr

    result = _alembic(db_path, "upgrade", "head")

    assert result.returncode == 0, result.stderr
    assert "duplicate" not in (result.stdout + result.stderr).lower()
    assert _version(db_path) == _head_revision()


def test_upgrade_is_repeatable_once_a_database_is_at_head(tmp_path: Path) -> None:
    db_path = tmp_path / "repeat.db"
    _app_created_database(db_path)
    assert _alembic(db_path, "stamp", BASE_REVISION).returncode == 0

    first = _alembic(db_path, "upgrade", "head")
    second = _alembic(db_path, "upgrade", "head")

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr


def test_migrated_schema_matches_the_orm_metadata(tmp_path: Path) -> None:
    """A migration-only deployment must end up with the schema create_all builds."""
    db_path = tmp_path / "migrated.db"
    result = _alembic(db_path, "upgrade", "head")
    assert result.returncode == 0, result.stderr

    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection)
            differences = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert differences == [], differences
