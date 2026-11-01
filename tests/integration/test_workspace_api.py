"""Security regressions for atomic workspace file writes."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autofix_os.api import workspace_routes
from autofix_os.main import app


@pytest.fixture(autouse=True)
def _development_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOFIX_API_KEY", raising=False)
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")


def _create_git_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=path, check=True)
    (path / "main.py").write_text("print('test')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial commit"], cwd=path, check=True)


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks requires elevated privileges on Windows")
def test_workspace_write_does_not_follow_predictable_temp_symlink(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    target = repo_dir / "notes.txt"
    target.write_text("original\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside sentinel\n", encoding="utf-8")

    # The former implementation wrote through this attacker-controlled link
    # before replacing the link itself over the intended target.
    predictable_temp = repo_dir / "notes.txt.autofix-tmp"
    predictable_temp.symlink_to(outside)

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        json={"content": "updated\n", "expected_content": "original\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    assert target.read_text(encoding="utf-8") == "updated\n"
    assert outside.read_text(encoding="utf-8") == "outside sentinel\n"
    assert predictable_temp.is_symlink()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits are not portable to Windows")
def test_workspace_write_preserves_regular_mode_but_drops_special_bits(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo-mode"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    target = repo_dir / "script.sh"
    target.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    os.chmod(target, 0o4755)

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "script.sh"},
        json={"content": "#!/bin/sh\nexit 1\n", "expected_content": "#!/bin/sh\nexit 0\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    assert stat.S_IMODE(target.stat().st_mode) == 0o755


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is POSIX-specific")
def test_workspace_write_confirms_parent_directory_fsync(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo-fsync"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    target = repo_dir / "notes.txt"
    target.write_text("before\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        json={"content": "after\n", "expected_content": "before\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["directory_fsync_confirmed"] is True
    assert target.read_text(encoding="utf-8") == "after\n"


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is POSIX-specific")
def test_workspace_write_reports_unsupported_directory_fsync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_fsync = os.fsync

    def fsync_file_only(descriptor: int) -> None:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(errno.EINVAL, "directory fsync unsupported by test filesystem")
        real_fsync(descriptor)

    monkeypatch.setattr(workspace_routes.os, "fsync", fsync_file_only)
    assert workspace_routes._fsync_directory(tmp_path) is False


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is POSIX-specific")
def test_workspace_write_exposes_unsupported_directory_fsync_in_api_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "repo-fsync-unsupported"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    target = repo_dir / "notes.txt"
    target.write_text("before\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    real_fsync = os.fsync

    def fsync_file_only(descriptor: int) -> None:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(errno.EINVAL, "directory fsync unsupported by test filesystem")
        real_fsync(descriptor)

    monkeypatch.setattr(workspace_routes.os, "fsync", fsync_file_only)
    response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        json={"content": "after\n", "expected_content": "before\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["saved"] is True
    assert response.json()["directory_fsync_confirmed"] is False
    assert target.read_text(encoding="utf-8") == "after\n"
