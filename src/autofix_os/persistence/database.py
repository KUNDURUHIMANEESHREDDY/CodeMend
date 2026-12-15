"""SQLite persistence layer with WAL mode, foreign keys and schema self-healing.

Phase 2 adds columns and a table, so an existing database created by an earlier
phase must be upgraded in place. ``create_all`` alone only creates *missing
tables*; :func:`ensure_schema` additionally adds missing *columns* with
``ALTER TABLE ... ADD COLUMN``, which SQLite supports without a rewrite. Alembic
remains the sanctioned migration path for controlled deployments; this keeps the
CLI working for a developer's existing state directory instead of crashing on a
stale schema.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event, inspect
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import Column

from autofix_os.db.models import Base
from autofix_os.security.file_modes import secure_file


def create_sqlite_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )
    # The database holds findings, source excerpts and patch data. Create it
    # first so the mode applies before any content is written.
    db_path.touch(exist_ok=True)
    secure_file(db_path)

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(
        dbapi_connection: DBAPIConnection, connection_record: Connection
    ) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()

    return engine


def _add_column_ddl(engine: Engine, table_name: str, column: Column[Any]) -> str | None:
    """``ALTER TABLE`` statement adding *column*, or ``None`` when unsupported."""
    type_sql = column.type.compile(engine.dialect)
    statement = f'ALTER TABLE "{table_name}" ADD COLUMN "{column.name}" {type_sql}'
    default = getattr(column.server_default, "arg", None)
    default_sql: str | None = None
    if default is not None:
        default_sql = getattr(default, "text", None) or str(default)
    if not column.nullable:
        if default_sql is None:
            # SQLite refuses NOT NULL columns without a default on a non-empty
            # table; leaving it nullable is safer than failing the whole startup.
            return None
        statement += " NOT NULL"
    if default_sql is not None:
        statement += f" DEFAULT {default_sql}"
    return statement


def ensure_schema(engine: Engine) -> list[str]:
    """Create missing tables and add missing columns. Returns what was added."""
    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    added: list[str] = []
    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing = {column["name"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            statement = _add_column_ddl(engine, table.name, column)
            if statement is None:
                continue
            with engine.begin() as connection:
                connection.exec_driver_sql(statement)
            added.append(f"{table.name}.{column.name}")
    return added


def init_db(db_path: Path) -> None:
    engine = create_sqlite_engine(db_path)
    try:
        ensure_schema(engine)
    finally:
        engine.dispose()


@contextlib.contextmanager
def get_session(db_path: Path) -> Iterator[Session]:
    engine = create_sqlite_engine(db_path)
    try:
        ensure_schema(engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    finally:
        engine.dispose()
