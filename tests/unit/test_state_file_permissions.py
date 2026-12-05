"""Local state files and directories are owner-only on POSIX.

The database, artifacts and configuration can hold source excerpts, patch
diffs or a provider API key. Windows relies on profile ACLs instead, so the
mode assertions are POSIX-only.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from autofix_os.artifacts.registry import ArtifactRegistry
from autofix_os.config.paths import AppPaths
from autofix_os.persistence.database import create_sqlite_engine, ensure_schema

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")


@posix_only
def test_app_directories_are_owner_only(tmp_path: Path) -> None:
    paths = AppPaths(
        config_dir=tmp_path / "config",
        config_file=tmp_path / "config" / "config.toml",
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "autofix.db",
        artifacts_dir=tmp_path / "data" / "artifacts",
        worktrees_dir=tmp_path / "data" / "worktrees",
    )
    paths.ensure_directories()
    for directory in (paths.config_dir, paths.data_dir, paths.artifacts_dir, paths.worktrees_dir):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700


@posix_only
def test_the_database_and_artifacts_are_owner_only(tmp_path: Path) -> None:
    from autofix_os.db.models import AnalysisRun, Repository

    engine = create_sqlite_engine(tmp_path / "state.db")
    ensure_schema(engine)
    assert stat.S_IMODE((tmp_path / "state.db").stat().st_mode) == 0o600

    registry = ArtifactRegistry(tmp_path / "artifacts")
    with Session(engine) as db:
        repository = Repository(
            provider="local",
            display_name="repo",
            canonical_location=str(tmp_path / "repo"),
        )
        db.add(repository)
        db.flush()
        run = AnalysisRun(
            repository_id=repository.id,
            base_commit_sha="a" * 40,
            status="completed",
        )
        db.add(run)
        db.flush()
        artifact = registry.save_artifact(db, run.id, "scanner_raw", "tool output")
    assert stat.S_IMODE(Path(artifact.path).stat().st_mode) == 0o600
