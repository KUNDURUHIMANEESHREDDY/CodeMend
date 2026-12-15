"""The evidence locator must identify a finding unambiguously.

Two findings can share a file *and* a line: the containerised ruff reported
F401 and EXE002 on row 1 of ``app.py``. A locator that names only the file and
the line therefore resolves to whichever record came first, and the excerpt
for one finding shows the other's observation -- the evidence chain pointing
at the wrong record.

These tests pin the three properties that fix that: the locator names the rule
(and the tool's own record id when it has one), the resolution uses (path, rule
id, line), and a locator written before the change still resolves exactly as
it always did.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from autofix_os.artifacts.registry import ArtifactRegistry
from autofix_os.db.models import AnalysisRun, Repository
from autofix_os.findings.normalizer import normalize_finding
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema


def _tool_record(code: str, row: int) -> dict[str, object]:
    """One record of the tool's own JSON output."""
    return {
        "code": code,
        "filename": "/repo/app.py",
        "message": f"{code} reported here",
        "location": {"row": row, "column": 1},
        "end_location": {"row": row, "column": 10},
    }


def _scanner_finding(code: str, row: int) -> dict[str, object]:
    """One finding dict in the adapter contract."""
    return {
        "rule_id": code,
        "category": "code_quality",
        "title": f"{code} title",
        "description": f"{code} description",
        "severity": "medium",
        "confidence": "high",
        "file_path": "app.py",
        "start_line": row,
        "end_line": row,
        "evidence": {"locator": {"path": "app.py", "line": row}},
    }


@pytest.fixture()
def evidence_env(tmp_path: Path) -> Iterator[tuple[Session, ArtifactRegistry, str, str, object]]:
    """A stored ruff artifact holding two findings on the same line."""
    engine = create_sqlite_engine(tmp_path / "state.db")
    ensure_schema(engine)
    session = Session(engine, expire_on_commit=False)
    registry = ArtifactRegistry(tmp_path / "artifacts")

    repository = Repository(
        provider="local",
        display_name="repo",
        canonical_location=str(tmp_path / "repo"),
    )
    session.add(repository)
    session.flush()
    run = AnalysisRun(
        repository_id=repository.id,
        base_commit_sha="a" * 40,
        status="completed",
    )
    session.add(run)
    session.flush()

    envelope = {
        "scanner_id": "ruff",
        "status": "completed",
        "exit_code": 1,
        "stdout": json.dumps([_tool_record("F401", 1), _tool_record("EXE002", 1)]),
    }
    artifact = registry.save_artifact(
        session, run.id, "scanner_raw_ruff", json.dumps(envelope)
    )
    try:
        yield session, registry, repository.id, run.id, artifact
    finally:
        session.close()
        engine.dispose()


def _normalize(repository_id: str, run_id: str, artifact: object, code: str):
    return normalize_finding(
        repository_id,
        run_id,
        "a" * 40,
        "ruff",
        "0.1.0",
        _scanner_finding(code, 1),
        artifact=artifact,
    )


def test_two_findings_on_one_line_resolve_to_their_own_records(
    evidence_env: tuple[Session, ArtifactRegistry, str, str, object],
) -> None:
    session, registry, repository_id, run_id, artifact = evidence_env

    for code, other in (("F401", "EXE002"), ("EXE002", "F401")):
        finding = _normalize(repository_id, run_id, artifact, code)
        locator = finding.sources[0].locator
        assert locator is not None
        resolved = registry.resolve_evidence(
            session, artifact.id, locator.model_dump(exclude_none=True)
        )
        assert code in resolved["excerpt"], resolved
        assert other not in resolved["excerpt"], resolved


def test_the_stored_evidence_resolves_to_its_own_record(
    evidence_env: tuple[Session, ArtifactRegistry, str, str, object],
) -> None:
    """The report path passes the whole stored evidence payload, not the locator."""
    session, registry, repository_id, run_id, artifact = evidence_env

    for code, other in (("F401", "EXE002"), ("EXE002", "F401")):
        finding = _normalize(repository_id, run_id, artifact, code)
        resolved = registry.resolve_evidence(session, artifact.id, finding.source_evidence)
        assert code in resolved["excerpt"], resolved
        assert other not in resolved["excerpt"], resolved


def test_a_legacy_locator_without_a_rule_id_still_resolves(
    evidence_env: tuple[Session, ArtifactRegistry, str, str, object],
) -> None:
    """A locator written before this change resolves to the first record at that line."""
    session, registry, _repository_id, _run_id, artifact = evidence_env

    resolved = registry.resolve_evidence(session, artifact.id, {"path": "app.py", "line": 1})

    assert resolved["excerpt"]
    assert "F401" in resolved["excerpt"], resolved


def test_a_rule_id_the_artifact_does_not_hold_is_not_resolvable(
    evidence_env: tuple[Session, ArtifactRegistry, str, str, object],
) -> None:
    """A truncated report must not resolve to somebody else's record."""
    session, registry, _repository_id, _run_id, artifact = evidence_env

    resolved = registry.resolve_evidence(
        session,
        artifact.id,
        {"path": "app.py", "line": 1, "rule_id": "E999"},
    )

    assert resolved["excerpt"] is None
    assert resolved["resolution"] == "not_resolvable"
    assert "F401" not in (resolved["excerpt"] or "")


def test_the_stored_locator_is_small_and_carries_no_payload(
    evidence_env: tuple[Session, ArtifactRegistry, str, str, object],
) -> None:
    """The locator is persisted and shown in reports: identifiers only."""
    _session, _registry, repository_id, run_id, artifact = evidence_env

    finding = _normalize(repository_id, run_id, artifact, "F401")
    stored = finding.source_evidence or {}
    locator = stored.get("locator")

    assert isinstance(locator, dict)
    assert locator["rule_id"] == "F401"
    assert set(locator) <= {"path", "line", "end_line", "json_pointer", "rule_id", "record_id"}
    assert len(json.dumps(locator)) < 200
    # No raw tool payload leaked into the locator.
    assert "message" not in json.dumps(locator)
    assert "reported here" not in json.dumps(locator)


def test_the_stored_locator_is_redacted(
    evidence_env: tuple[Session, ArtifactRegistry, str, str, object],
) -> None:
    """A rule id that looks like a secret is redacted before it is stored."""
    _session, _registry, repository_id, run_id, artifact = evidence_env

    secret_rule = "AKIAIOSFODNN7EXAMPLE"
    finding = normalize_finding(
        repository_id,
        run_id,
        "a" * 40,
        "ruff",
        "0.1.0",
        {
            **_scanner_finding(secret_rule, 1),
            "evidence": {"locator": {"path": "app.py", "line": 1}},
        },
        artifact=artifact,
    )

    stored = finding.source_evidence or {}
    locator = stored.get("locator") or {}
    assert secret_rule not in json.dumps(locator)
