"""A truncated or wiped audit table must be visible, not silently accepted.

The hash chain detects an *edited* row and a deleted row in the middle: the
next row no longer links to its predecessor. It cannot see a deleted *tail*,
because every remaining row still links correctly, and it cannot see a wiped
table at all. The anchor -- the event count and head hash recorded outside
the event table, in the same transaction as the event -- is what makes those
two cases visible.

The chain is tamper-evident, not signed: it shows that the table no longer
matches what was recorded, not who changed it.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from autofix_os.audit.audit import record_event, verify_chain
from autofix_os.audit.chain_key import KEY_ENV_VAR
from autofix_os.db.models import AuditEvent, Base, Repository


@pytest.fixture(autouse=True)
def _isolated_chain_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the chain key out of the developer's real configuration directory."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv(KEY_ENV_VAR, raising=False)


@pytest.fixture()
def audit_db(tmp_path: Path) -> Iterator[tuple[Session, str]]:
    db_path = tmp_path / "state" / "autofix.db"
    db_path.parent.mkdir(parents=True)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}", future=True)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, future=True)()
    repo = Repository(
        provider="local",
        display_name="acme/demo",
        canonical_location=str(tmp_path / "repo"),
    )
    session.add(repo)
    session.flush()
    session.commit()
    yield session, repo.id
    session.close()
    engine.dispose()


def _record(session: Session, repository_id: str, count: int) -> None:
    for index in range(count):
        record_event(session, repository_id, "scan_started", actor="cli", details={"index": index})


def test_an_intact_chain_verifies(audit_db: tuple[Session, str]) -> None:
    session, repository_id = audit_db
    _record(session, repository_id, 3)
    session.commit()

    result = verify_chain(session, repository_id)

    assert result.ok is True
    assert result.event_count == 3
    assert result.anchor_event_count == 3


def test_a_deleted_tail_is_detected(audit_db: tuple[Session, str]) -> None:
    """Deleting the last event leaves the remaining chain internally intact."""
    session, repository_id = audit_db
    _record(session, repository_id, 3)
    session.commit()

    last = (
        session.query(AuditEvent)
        .order_by(AuditEvent.timestamp.desc(), AuditEvent.id.desc())
        .first()
    )
    assert last is not None
    session.delete(last)
    session.commit()

    result = verify_chain(session, repository_id)

    assert result.ok is False
    assert "anchor" in (result.reason or "").lower()
    assert result.anchor_event_count == 3
    assert result.event_count == 2


def test_a_wiped_table_is_detected(audit_db: tuple[Session, str]) -> None:
    session, repository_id = audit_db
    _record(session, repository_id, 2)
    session.commit()

    session.query(AuditEvent).delete()
    session.commit()

    result = verify_chain(session, repository_id)

    assert result.ok is False
    assert "anchor" in (result.reason or "").lower()


def test_the_doctor_reports_a_wiped_chain(tmp_path: Path) -> None:
    """``doctor`` is the reachable surface, so it has to report the wipe."""
    from autofix_os.cli.doctor import check_audit_chain
    from autofix_os.config.paths import AppPaths

    db_path = tmp_path / "state" / "autofix.db"
    db_path.parent.mkdir(parents=True)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}", future=True)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, future=True)()
    repo = Repository(
        provider="local",
        display_name="acme/demo",
        canonical_location=str(tmp_path / "repo"),
    )
    session.add(repo)
    session.flush()
    record_event(session, repo.id, "scan_started", actor="cli")
    session.commit()

    paths = AppPaths(
        config_dir=tmp_path / "cfg",
        config_file=tmp_path / "cfg" / "config.toml",
        data_dir=db_path.parent,
        db_path=db_path,
        artifacts_dir=tmp_path / "artifacts",
        worktrees_dir=tmp_path / "worktrees",
    )
    healthy = check_audit_chain(paths)
    assert healthy.status == "ok"

    session.query(AuditEvent).delete()
    session.commit()

    broken = check_audit_chain(paths)
    assert broken.status == "error"
    assert "anchor" in broken.message.lower()

    session.close()
    engine.dispose()
