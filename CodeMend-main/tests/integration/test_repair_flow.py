"""Repair flow integration test."""

from __future__ import annotations

import subprocess

import pytest
from fastapi.testclient import TestClient

from autofix_os.main import app


@pytest.fixture(autouse=True)
def _dev_auth(monkeypatch):
    """The legacy HTTP API is closed by default; these tests opt in explicitly.

    The trusted-local ``process`` runtime is declared here too: the repair
    executor refuses to run a repository test suite on the host unless the
    operator asked for it, and this test exercises that path deliberately.
    """
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")
    monkeypatch.setenv("AUTOFIX_SANDBOX_RUNTIME", "process")


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def test_repair_flow_verified(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t.com")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "a.py").write_text('API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"\n', newline="\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")

    client = TestClient(app)
    r = client.post("/repositories/local", json={"path": str(repo)})
    assert r.status_code == 200
    rid = r.json()["id"]

    r = client.post(f"/repositories/{rid}/scans", json={})
    assert r.status_code == 200

    r = client.get(f"/repositories/{rid}/findings")
    assert r.status_code == 200
    findings = r.json()
    assert findings
    fid = findings[0]["id"]

    r = client.post(f"/findings/{fid}/repair-tasks", json={})
    assert r.status_code == 202
    tid = r.json()["id"]

    patch = """--- a/a.py
+++ b/a.py
@@ -1 +1 @@
-API_KEY = "sk-abcdefghijklmnopqrstuvwxyz123456"
+API_KEY = None
"""
    r = client.post(f"/repair-tasks/{tid}/execute", json={"patch_diff": patch})
    assert r.status_code == 200
    assert r.json()["status"] == "verified"