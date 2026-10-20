"""``autofix logs --follow``: polling durable audit events without an in-memory queue.

The follow loop is driven with a fake ``time.sleep`` so the test can append an
audit event between polls and then stop the stream with ``KeyboardInterrupt``
(what Ctrl-C raises). One-shot output is asserted to be unchanged.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from autofix_os.audit.audit import record_event
from autofix_os.cli.main import app as APP
from autofix_os.db.models import AnalysisRun, Repository
from autofix_os.persistence.database import get_session, init_db


@pytest.fixture()
def log_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    data_dir = tmp_path / "data"
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    db_path = data_dir / "autofix.db"
    init_db(db_path)
    with get_session(db_path) as db:
        repository = Repository(
            provider="local", display_name="demo", canonical_location="C:/demo"
        )
        db.add(repository)
        db.flush()
        run = AnalysisRun(
            repository_id=repository.id,
            base_commit_sha="b" * 40,
            status="running",
            run_type="report",
        )
        db.add(run)
        db.flush()
        record_event(
            db,
            repository_id=repository.id,
            analysis_run_id=run.id,
            event_type="seed_event",
            actor="seed",
        )
        run_id = run.id
    return data_dir, run_id


def _append_event(data_dir: Path, run_id: str, event_type: str) -> None:
    with get_session(data_dir / "autofix.db") as db:
        repository = db.execute(select(Repository)).scalars().first()
        assert repository is not None
        record_event(
            db,
            repository_id=repository.id,
            analysis_run_id=run_id,
            event_type=event_type,
            actor="follower",
        )


def test_logs_one_shot_prints_stored_events_and_returns(
    log_env: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _data_dir, run_id = log_env

    def fail_sleep(_seconds: float) -> None:  # pragma: no cover - must not be reached
        raise AssertionError("one-shot logs must not poll or sleep")

    monkeypatch.setattr(time, "sleep", fail_sleep)

    result = CliRunner().invoke(APP, ["logs", run_id])

    assert result.exit_code == 0, result.output
    # One-shot rendering is intentionally unchanged (Rich still interprets the
    # stored "[event_type]" tag as markup); the stored event is printed once.
    assert len(result.stdout.strip().splitlines()) == 1
    assert "actor=seed" in result.stdout


def test_logs_follow_prints_events_appended_after_it_started(
    log_env: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir, run_id = log_env
    calls = {"count": 0}

    def fake_sleep(_seconds: float) -> None:
        calls["count"] += 1
        if calls["count"] == 1:
            _append_event(data_dir, run_id, "followed_event")
            return
        raise KeyboardInterrupt

    monkeypatch.setattr(time, "sleep", fake_sleep)

    result = CliRunner().invoke(APP, ["logs", run_id, "--follow"])

    assert result.exit_code == 0, result.output
    assert "seed_event" in result.stdout
    assert "followed_event" in result.stdout
    assert "actor=follower" in result.stdout
    assert calls["count"] == 2


def test_logs_follow_json_emits_one_json_object_per_line(
    log_env: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir, run_id = log_env
    calls = {"count": 0}

    def fake_sleep(_seconds: float) -> None:
        calls["count"] += 1
        if calls["count"] == 1:
            _append_event(data_dir, run_id, "followed_json_event")
            return
        raise KeyboardInterrupt

    monkeypatch.setattr(time, "sleep", fake_sleep)

    result = CliRunner().invoke(APP, ["--json", "logs", run_id, "--follow"])

    assert result.exit_code == 0, result.output
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines, result.stdout
    payloads = [json.loads(line) for line in lines]
    assert {payload["event_type"] for payload in payloads} >= {
        "seed_event",
        "followed_json_event",
    }
    assert all(payload["run_id"] == run_id for payload in payloads)
    assert all("timestamp" in payload and "event_id" in payload for payload in payloads)
