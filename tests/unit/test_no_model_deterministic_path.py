"""``--no-model`` must mean 'no model output exists', not 'fake model output exists'.

The flag used to configure ``llm.provider = "mock"``, which resolves to
``MockLLMProvider is FakeLLMProvider`` -- a test double. A repair under
``--no-model`` therefore recorded fabricated diagnosis/plan text. These tests
prove the repaired contract: the flag resolves to a provider that refuses to
produce output, the repair executor never reaches the test double, patches come
only from deterministic fixers, and 'no fixer applies' is a named non-repair.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from autofix_os.cli.spec_commands import resolve_config
from autofix_os.config.schema import AutoFixConfig
from autofix_os.db.models import (
    Finding as FindingORM,
)
from autofix_os.db.models import PatchArtifact, RepairAttempt, RepairTask, Repository
from autofix_os.db.session import new_session
from autofix_os.domain.errors import ConfigurationError
from autofix_os.domain.exit_codes import ExitCode
from autofix_os.llm.llm import (
    NO_MODEL_PROVIDER,
    FakeLLMProvider,
    MockLLMProvider,
    NullLLMProvider,
    llm_provider_is_disabled,
)
from autofix_os.llm.openai_compat import build_llm_provider
from autofix_os.orchestration.repair_executor import (
    NO_DETERMINISTIC_FIXER_REASON,
    execute_repair,
)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "unit@autofix.test")
    _git(path, "config", "user.name", "Unit")
    # A file the deterministic fixer can reformat, and one it cannot.
    (path / "mod.py").write_text("def greet( name ):\n    return name\n", encoding="utf-8")
    (path / "NOTES.md").write_text("# Notes\n\nNothing to fix here.\n", encoding="utf-8")
    tests = path / "tests"
    tests.mkdir()
    (tests / "test_mod.py").write_text(
        "from mod import greet\n\ndef test_greet():\n    assert greet('x') == 'x'\n",
        encoding="utf-8",
    )
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


def _seed_task(db: Any, repo: Path, *, file_path: str) -> str:
    repository = Repository(
        provider="local",
        display_name="no-model-fixture",
        canonical_location=str(repo),
        status="active",
    )
    db.add(repository)
    db.flush()
    finding = FindingORM(
        repository_id=repository.id,
        fingerprint=f"fp-{file_path}",
        category="formatting",
        rule_id="RULE-FMT",
        title="Formatting drift",
        severity="low",
        confidence="high",
        status="in-repair",
        source_scanner="ruff",
        file_path=file_path,
    )
    db.add(finding)
    db.flush()
    task = RepairTask(
        finding_id=finding.id,
        base_commit_sha="",
        status="queued",
        current_stage="queued",
    )
    db.add(task)
    db.commit()
    return task.id


def _no_model_config() -> AutoFixConfig:
    """The configuration ``--no-model`` resolves to, without touching the CLI."""
    config = AutoFixConfig()
    config.llm.provider = NO_MODEL_PROVIDER
    config.llm.data_sharing_consent = False
    config.sandbox.runtime = "process"
    return config


# ---------------------------------------------------------------------------
# The flag resolves to a provider that refuses, not to the test double
# ---------------------------------------------------------------------------


def test_no_model_resolves_to_the_null_provider(tmp_path: Path, monkeypatch) -> None:
    config_dir = tmp_path / "config"
    data_dir = tmp_path / "data"
    config_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("AUTOFIX_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("AUTOFIX_DATA_DIR", str(data_dir))

    ctx = SimpleNamespace(
        provider=None, model=None, no_model=True, offline=False, config_path=None
    )
    config, _paths, _spec_mode, _internal_mode = resolve_config(ctx, None)

    assert config.llm.provider == NO_MODEL_PROVIDER
    assert config.llm.data_sharing_consent is False

    provider = build_llm_provider(config)
    assert isinstance(provider, NullLLMProvider)
    assert not isinstance(provider, (FakeLLMProvider, MockLLMProvider))
    assert llm_provider_is_disabled(provider)

    # Reaching it must be impossible, not merely unused.
    with pytest.raises(ConfigurationError):
        provider.complete_structured("prompt", {})
    with pytest.raises(ConfigurationError):
        provider.generate_structured("prompt", dict)


def test_test_double_is_still_importable_for_tests() -> None:
    assert MockLLMProvider is FakeLLMProvider
    assert isinstance(FakeLLMProvider(), FakeLLMProvider)


# ---------------------------------------------------------------------------
# No deterministic fixer => named non-repair, never a fabricated patch
# ---------------------------------------------------------------------------


def test_no_model_without_a_deterministic_fixer_is_a_named_non_repair(
    repo: Path, monkeypatch
) -> None:
    """The direct proof: the test double is armed to explode and is never reached."""

    def _explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("FakeLLMProvider must not be reachable through --no-model")

    monkeypatch.setattr(FakeLLMProvider, "__init__", _explode)

    db = new_session()
    try:
        task_id = _seed_task(db, repo, file_path="NOTES.md")
        result = execute_repair(db, task_id, patch_diff=None, config=_no_model_config())

        assert result["status"] == "unresolved"
        assert result["reason"] == NO_DETERMINISTIC_FIXER_REASON
        assert result["exit_code"] == ExitCode.REPAIR_UNVERIFIED_OR_REJECTED.value
        assert result["changed_files"] == []

        task = db.query(RepairTask).filter(RepairTask.id == task_id).first()
        assert task is not None and task.status == "unresolved"
        assert task.outcome_reason == NO_DETERMINISTIC_FIXER_REASON

        attempt = (
            db.query(RepairAttempt).filter(RepairAttempt.repair_task_id == task_id).first()
        )
        assert attempt is not None and attempt.status == "unresolved"
        # The recorded diagnosis says model assistance did not run. It is not
        # fabricated model output dressed as a real diagnosis.
        recorded = json.loads(attempt.diagnosis or "{}")
        assert recorded["assessment"] == "not_run"
        assert json.loads(attempt.plan or "{}")["model_assistance"] == "disabled"

        artifacts = (
            db.query(PatchArtifact)
            .filter(PatchArtifact.repair_attempt_id == attempt.id)
            .all()
        )
        assert artifacts == []
    finally:
        db.close()


def test_no_model_still_produces_a_deterministic_patch(repo: Path) -> None:
    """The deterministic fixer path is the only patch source left, and it works."""
    db = new_session()
    try:
        task_id = _seed_task(db, repo, file_path="mod.py")
        result = execute_repair(db, task_id, patch_diff=None, config=_no_model_config())
    finally:
        db.close()

    assert result["status"] != "unresolved"
    # The ruff fixer ran and produced a real diff for the finding's own file.
    assert "mod.py" in result["changed_files"]

    attempt = None
    db = new_session()
    try:
        attempt = (
            db.query(RepairAttempt).filter(RepairAttempt.repair_task_id == task_id).first()
        )
        assert attempt is not None
        artifacts = (
            db.query(PatchArtifact)
            .filter(PatchArtifact.repair_attempt_id == attempt.id)
            .all()
        )
        assert artifacts, "a deterministic patch must still be recorded"
        assert "return name" in Path(artifacts[-1].diff_ref).read_text(encoding="utf-8")
    finally:
        db.close()
