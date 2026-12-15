"""The audit chain is keyed: a database writer cannot forge it.

A hash chain over rows that live in the same database proves very little
against the adversary that matters: whoever can write the SQLite file can
recompute every hash and the anchor with it. The chain key therefore lives
*outside* the database -- in the configuration directory, or in the
environment for managed deployments -- and the rows are signed with HMAC
instead of a bare SHA-256.

These tests pin the properties that follow from that: a writer without the
key cannot produce a valid chain or a valid anchor, a missing key is
reported as *unverifiable* rather than as a pass, a rotated key still
verifies the events written before the rotation, and the key material never
appears in the audit rows, the doctor output or an exported report.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from autofix_os.application.export_service import ExportService
from autofix_os.audit.audit import (
    CHAIN_STATE_OK,
    CHAIN_STATE_UNVERIFIABLE,
    MISSING_KEY_REASON,
    canonical_entry_payload,
    record_event,
    verify_chain,
)
from autofix_os.audit.chain_key import KEY_ENV_VAR, chain_key_path
from autofix_os.db.models import AnalysisRun, AuditEvent, Base, Repository


@pytest.fixture(autouse=True)
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep the chain key out of the developer's real configuration directory."""
    directory = tmp_path / "config"
    directory.mkdir()
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(directory))
    monkeypatch.delenv(KEY_ENV_VAR, raising=False)
    return directory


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


def test_the_chain_key_lives_outside_the_database(
    audit_db: tuple[Session, str],
    config_dir: Path,
) -> None:
    session, repository_id = audit_db
    _record(session, repository_id, 2)
    session.commit()

    key_path = chain_key_path()
    assert key_path == config_dir / "audit-chain.key"
    assert key_path.exists(), "the key is generated on first use"
    material = key_path.read_text(encoding="utf-8").strip()
    assert len(material) == 64, "one hex key per line"

    # The key material is nowhere in the rows.
    for row in session.query(AuditEvent).all():
        assert material not in (row.entry_hash or "")
        assert material not in (row.details or "")
        assert material not in (row.prev_hash or "")


def test_a_database_writer_without_the_key_cannot_forge_the_chain(
    audit_db: tuple[Session, str],
) -> None:
    """The old attack: edit a row and recompute the plain SHA-256 chain."""
    session, repository_id = audit_db
    _record(session, repository_id, 1)
    session.commit()

    event = session.query(AuditEvent).one()
    event.details = json.dumps({"index": 99})
    event.entry_hash = hashlib.sha256(
        canonical_entry_payload(
            str(event.prev_hash),
            str(event.repository_id),
            str(event.event_type),
            event.timestamp,
            event.actor,
            event.details,
        )
    ).hexdigest()
    session.commit()

    result = verify_chain(session, repository_id)
    assert result.ok is False
    assert result.state != CHAIN_STATE_OK


def test_a_missing_key_is_unverifiable_and_never_ok(
    audit_db: tuple[Session, str],
    config_dir: Path,
) -> None:
    session, repository_id = audit_db
    _record(session, repository_id, 2)
    session.commit()

    chain_key_path().unlink()

    result = verify_chain(session, repository_id)
    assert result.ok is False
    assert result.state == CHAIN_STATE_UNVERIFIABLE
    assert result.reason == MISSING_KEY_REASON


def test_a_rotated_key_still_verifies_the_older_events(
    audit_db: tuple[Session, str],
    config_dir: Path,
) -> None:
    session, repository_id = audit_db
    _record(session, repository_id, 2)
    session.commit()

    old_key = chain_key_path().read_text(encoding="utf-8").strip()
    rotated = os.urandom(32).hex()
    # Rotation: prepend the new key, keep the old one so the events written
    # before the rotation can still be verified.
    chain_key_path().write_text(f"{rotated}\n{old_key}\n", encoding="utf-8")

    assert verify_chain(session, repository_id).ok is True

    # A new event is signed with the new (first) key and the chain stays valid.
    record_event(session, repository_id, "scan_finished", actor="cli")
    session.commit()
    assert verify_chain(session, repository_id).ok is True


def test_the_anchor_cannot_be_forged_without_the_key(
    audit_db: tuple[Session, str],
) -> None:
    """Deleting the tail and fixing the recorded count still breaks the chain."""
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
    session.execute(
        text("UPDATE audit_heads SET event_count = 2 WHERE repository_id = :rid"),
        {"rid": repository_id},
    )
    session.commit()

    result = verify_chain(session, repository_id)
    assert result.ok is False
    assert result.anchor_event_count == 2
    assert result.event_count == 2


def test_the_key_never_appears_in_the_doctor_output_or_an_exported_report(
    audit_db: tuple[Session, str],
    tmp_path: Path,
) -> None:
    from autofix_os.cli.doctor import check_audit_chain
    from autofix_os.config.paths import AppPaths

    session, repository_id = audit_db
    _record(session, repository_id, 2)
    session.commit()

    material = chain_key_path().read_text(encoding="utf-8").strip()

    # The anchor row is in the database too, and it holds a keyed hash - not
    # the key.
    for (value,) in session.execute(text("SELECT head_hash FROM audit_heads")).fetchall():
        assert material not in str(value)

    db_path = tmp_path / "state" / "autofix.db"
    paths = AppPaths(
        config_dir=tmp_path / "config",
        config_file=tmp_path / "config" / "config.toml",
        data_dir=db_path.parent,
        db_path=db_path,
        artifacts_dir=tmp_path / "artifacts",
        worktrees_dir=tmp_path / "worktrees",
    )
    doctor = check_audit_chain(paths)
    assert doctor.status == "ok"
    assert material not in doctor.message
    assert material not in (doctor.details or "")
    assert material not in (doctor.remediation or "")

    run = AnalysisRun(
        repository_id=repository_id,
        base_commit_sha="a" * 40,
        status="completed",
        policy_digest="b" * 64,
    )
    session.add(run)
    session.commit()
    report = ExportService(artifacts_dir=tmp_path / "artifacts").generate_json_report(session, run.id)
    assert material not in json.dumps(report)


def test_the_doctor_reports_a_missing_chain_key(
    audit_db: tuple[Session, str],
    tmp_path: Path,
) -> None:
    from autofix_os.cli.doctor import check_audit_chain
    from autofix_os.config.paths import AppPaths

    session, repository_id = audit_db
    _record(session, repository_id, 1)
    session.commit()

    db_path = tmp_path / "state" / "autofix.db"
    paths = AppPaths(
        config_dir=tmp_path / "config",
        config_file=tmp_path / "config" / "config.toml",
        data_dir=db_path.parent,
        db_path=db_path,
        artifacts_dir=tmp_path / "artifacts",
        worktrees_dir=tmp_path / "worktrees",
    )
    assert check_audit_chain(paths).status == "ok"

    chain_key_path().unlink()

    result = check_audit_chain(paths)
    assert result.status != "ok"
    assert "chain key is missing" in result.message.lower()


def test_the_doctor_names_the_configured_sandbox_image_and_how_to_build_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from autofix_os.cli import doctor
    from autofix_os.config.schema import AutoFixConfig

    config = AutoFixConfig()
    monkeypatch.setattr(
        doctor.ContainerSandboxBroker,
        "binary_available",
        lambda self: True,
    )
    monkeypatch.setattr(
        doctor.ContainerSandboxBroker,
        "image_present",
        lambda self, image=None: False,
    )

    result = doctor.check_sandbox_image(config)

    assert result.status == "error"
    assert config.sandbox.docker_image in result.message
    assert (
        f"docker build -t {config.sandbox.docker_image} docker/sandbox-image"
        in (result.remediation or "")
    )


def test_the_sandbox_image_is_only_an_error_when_the_runtime_needs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The explicit ``process`` runtime does not need the image at all."""
    from autofix_os.cli import doctor
    from autofix_os.config.schema import AutoFixConfig

    config = AutoFixConfig()
    config.sandbox.runtime = "process"
    monkeypatch.setattr(
        doctor.ContainerSandboxBroker,
        "binary_available",
        lambda self: True,
    )
    monkeypatch.setattr(
        doctor.ContainerSandboxBroker,
        "image_present",
        lambda self, image=None: False,
    )

    result = doctor.check_sandbox_image(config)

    assert result.status == "warning"
    assert config.sandbox.docker_image in result.message
