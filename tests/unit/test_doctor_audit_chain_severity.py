"""The audit-chain row must not be an error for a database with no chain yet.

The chain key is created with the first keyed event, so a database that only
holds pre-chain rows has no key - and nothing that could have been forged.
That is a warning. A keyed chain (or an anchor) without the key is a
different matter: a writer could have forged the links, so it stays an error.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from autofix_os.audit.audit import record_event
from autofix_os.audit.chain_key import KEY_ENV_VAR
from autofix_os.cli.doctor import check_audit_chain
from autofix_os.config.paths import AppPaths
from autofix_os.db.models import AuditEvent, Base, Repository


def _paths(tmp_path: Path) -> AppPaths:
    db_path = tmp_path / "state" / "autofix.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "cfg").mkdir(exist_ok=True)
    return AppPaths(
        config_dir=tmp_path / "cfg",
        config_file=tmp_path / "cfg" / "config.toml",
        data_dir=db_path.parent,
        db_path=db_path,
        artifacts_dir=tmp_path / "artifacts",
        worktrees_dir=tmp_path / "worktrees",
    )


def _session(paths: AppPaths) -> tuple[object, object]:
    engine = create_engine(f"sqlite:///{paths.db_path.as_posix()}", future=True)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, future=True)()
    repo = Repository(
        provider="local",
        display_name="acme/demo",
        canonical_location=str(paths.data_dir),
    )
    session.add(repo)
    session.flush()
    return engine, (session, repo)


def test_a_database_with_only_legacy_events_is_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(paths.config_dir))
    monkeypatch.delenv(KEY_ENV_VAR, raising=False)

    engine, (session, repo) = _session(paths)
    # A pre-chain row: no entry_hash, so nothing was ever signed.
    session.add(
        AuditEvent(
            repository_id=repo.id,
            event_type="scan_started",
            timestamp=datetime.now(UTC).replace(tzinfo=None),
            actor="cli",
        )
    )
    session.commit()
    session.close()
    engine.dispose()

    result = check_audit_chain(paths)

    assert result.status == "warning", result.message
    assert "key" in result.message.lower()


def test_a_keyed_chain_without_the_key_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(paths.config_dir))
    monkeypatch.setenv(KEY_ENV_VAR, "11" * 32)

    engine, (session, repo) = _session(paths)
    record_event(session, repo.id, "scan_started", actor="cli")
    session.commit()
    session.close()
    engine.dispose()

    # The key is gone: the chain was signed, but it can no longer be checked.
    monkeypatch.delenv(KEY_ENV_VAR, raising=False)

    result = check_audit_chain(paths)

    assert result.status == "error", result.message
    assert "key" in result.message.lower()
