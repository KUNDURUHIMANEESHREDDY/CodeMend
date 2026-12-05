"""Database session and engine management."""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from autofix_os.config import settings

engine = create_engine(settings.database_url, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def new_session() -> Session:
    """A caller-owned session for code that is not a FastAPI request.

    Direct callers (tests, background work) must close it themselves; only
    :func:`get_session` is a request dependency whose cleanup FastAPI runs.
    """
    return SessionLocal()


def get_session() -> Iterator[Session]:
    """Yield a request-scoped session; FastAPI closes it after the response.

    Returning the session instead of yielding it leaked one pooled connection
    per request: only a yield-dependency gets its cleanup run by FastAPI.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
