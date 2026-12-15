"""Integration tests for API authorization and resource-level access control."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autofix_os.main import app


@pytest.fixture(autouse=True)
def _dev_auth(monkeypatch):
    """The legacy HTTP API is closed by default; these tests opt in explicitly."""
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")


def _create_git_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=path, check=True)
    (path / "main.py").write_text("print('test')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial commit"], cwd=path, check=True)


def test_role_based_access_control(tmp_path):
    repo_dir = tmp_path / "repo_rbac"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    client = TestClient(app)

    # 1. Viewer and Developer cannot register a repository (requires Admin)
    r_viewer = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "viewer"},
    )
    assert r_viewer.status_code == 403

    r_dev = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "developer"},
    )
    assert r_dev.status_code == 403

    # Admin registers successfully
    r_admin = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert r_admin.status_code == 200
    rid = r_admin.json()["id"]

    # 2. Viewer cannot start a scan (requires Developer)
    r_scan_viewer = client.post(
        f"/repositories/{rid}/scans",
        json={},
        headers={"X-User-Role": "viewer"},
    )
    assert r_scan_viewer.status_code == 403

    # Developer can start a scan
    r_scan_dev = client.post(
        f"/repositories/{rid}/scans",
        json={},
        headers={"X-User-Role": "developer"},
    )
    assert r_scan_dev.status_code == 200

    # Viewer can read findings and discovery
    r_disc = client.get(f"/repositories/{rid}/discovery", headers={"X-User-Role": "viewer"})
    assert r_disc.status_code == 200

    r_find = client.get(f"/repositories/{rid}/findings", headers={"X-User-Role": "viewer"})
    assert r_find.status_code == 200


def test_resource_level_organization_isolation(tmp_path):
    repo_dir = tmp_path / "repo_org"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    client = TestClient(app)

    # Admin registers repo under org-alpha
    r_reg = client.post(
        "/repositories/local",
        json={"path": str(repo_dir), "organization_id": "org-alpha"},
        headers={"X-User-Role": "admin", "X-Organization-Id": "org-alpha"},
    )
    assert r_reg.status_code == 200
    rid = r_reg.json()["id"]

    # User from org-beta cannot access repo from org-alpha
    r_get_beta = client.get(
        f"/repositories/{rid}",
        headers={"X-User-Role": "viewer", "X-Organization-Id": "org-beta"},
    )
    assert r_get_beta.status_code == 403

    # User from org-beta cannot start scan on repo from org-alpha
    r_scan_beta = client.post(
        f"/repositories/{rid}/scans",
        json={},
        headers={"X-User-Role": "developer", "X-Organization-Id": "org-beta"},
    )
    assert r_scan_beta.status_code == 403

    # User from org-alpha can access successfully
    r_get_alpha = client.get(
        f"/repositories/{rid}",
        headers={"X-User-Role": "viewer", "X-Organization-Id": "org-alpha"},
    )
    assert r_get_alpha.status_code == 200


def test_resource_level_allowed_repositories_isolation(tmp_path):
    repo_dir = tmp_path / "repo_allow"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    client = TestClient(app)
    r_reg = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert r_reg.status_code == 200
    rid = r_reg.json()["id"]

    # User whose allowlist does NOT include rid is denied
    r_denied = client.get(
        f"/repositories/{rid}",
        headers={"X-User-Role": "viewer", "X-Allowed-Repositories": "other-repo-1,other-repo-2"},
    )
    assert r_denied.status_code == 403

    # User whose allowlist DOES include rid is permitted
    r_allowed = client.get(
        f"/repositories/{rid}",
        headers={"X-User-Role": "viewer", "X-Allowed-Repositories": f"other-repo-1,{rid}"},
    )
    assert r_allowed.status_code == 200


def test_api_key_authentication_enforcement(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOFIX_API_KEY", "production-secret-token")

    repo_dir = tmp_path / "repo_auth_env"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)

    client = TestClient(app)

    # 1. No credentials provided: 401 Unauthorized
    r_no_auth = client.post("/repositories/local", json={"path": str(repo_dir)})
    assert r_no_auth.status_code == 401

    # 2. Invalid credentials provided: 401 Unauthorized
    r_bad_auth = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"Authorization": "Bearer invalid-token"},
    )
    assert r_bad_auth.status_code == 401

    # 3. Valid API Key: 200 OK
    r_valid_auth = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"Authorization": "Bearer production-secret-token"},
    )
    assert r_valid_auth.status_code == 200
