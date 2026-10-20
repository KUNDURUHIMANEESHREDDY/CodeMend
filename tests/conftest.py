"""Pytest configuration: give every test session its own throwaway database.

Historically this fixture ran against a shared ``./autofix.db`` in the repository
root and called ``Base.metadata.drop_all`` on it at session teardown. Two
concurrent pytest processes (a developer running two shells, parallel agents, or
CI shards) would therefore drop tables out from under each other, producing
intermittent ``sqlite3.OperationalError: no such table: repositories`` failures.

Each pytest process now gets a private temporary SQLite file, so the suite is
hermetic and never touches a real user database. Set ``AUTOFIX_TEST_DATABASE_URL``
to override the location explicitly.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Must be set BEFORE autofix_os.db.session is imported, because the engine is
# created at module import time from this environment variable.
_TMPDIR = tempfile.mkdtemp(prefix="autofix-tests-")
os.environ["AUTOFIX_DATABASE_URL"] = os.environ.get(
    "AUTOFIX_TEST_DATABASE_URL",
    f"sqlite:///{(Path(_TMPDIR) / 'test.db').as_posix()}",
)
# The per-user state directories are redirected too: the audit chain key, the
# generated config and the local database must never be written into the
# developer's real config or data directory while the suite runs. Tests that
# need their own directories still override these with monkeypatch.
os.environ["AUTOFIX_CONFIG_DIR"] = str(Path(_TMPDIR) / "config")
os.environ["AUTOFIX_DATA_DIR"] = str(Path(_TMPDIR) / "data")

from autofix_os.db.models import Base  # noqa: E402
from autofix_os.db.session import engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _create_schema():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    shutil.rmtree(_TMPDIR, ignore_errors=True)
