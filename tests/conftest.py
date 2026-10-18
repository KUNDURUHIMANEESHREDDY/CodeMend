"""Pytest configuration: ensure DB schema exists for tests."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("AUTOFIX_DATABASE_URL", "sqlite:///./autofix.db")

from autofix_os.db.models import Base
from autofix_os.db.session import engine


@pytest.fixture(scope="session", autouse=True)
def _create_schema():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)