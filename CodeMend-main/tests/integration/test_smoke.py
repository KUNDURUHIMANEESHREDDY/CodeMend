"""Basic smoke tests."""

from __future__ import annotations

import tempfile

import pytest
from fastapi.testclient import TestClient

from autofix_os.main import app


@pytest.fixture(autouse=True)
def _dev_auth(monkeypatch):
    """The legacy HTTP API is closed by default; these tests opt in explicitly."""
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")


def test_health():
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_register_non_git_returns_400():
    client = TestClient(app)
    with tempfile.TemporaryDirectory() as d:
        r = client.post("/repositories/local", json={"path": d})
        assert r.status_code == 400


def test_register_git_repo_and_scan(tmp_path):
    # create a git repo
    repo = tmp_path / "repo"
    repo.mkdir()
    import subprocess
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "a.py").write_text("print('hi')\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

    client = TestClient(app)
    r = client.post("/repositories/local", json={"path": str(repo)})
    assert r.status_code == 200
    rid = r.json()["id"]
    # discovery
    r2 = client.get(f"/repositories/{rid}/discovery")
    assert r2.status_code == 200
    assert "python" in r2.json()["languages"]
    # scan
    r3 = client.post(f"/repositories/{rid}/scans", json={})
    assert r3.status_code == 200
    assert r3.json()["status"] == "completed"