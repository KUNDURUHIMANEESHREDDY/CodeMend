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


def test_workspace_requests_return_their_database_connection(tmp_path: Path) -> None:
    """A request-scoped session must not leak a pooled connection."""
    from autofix_os.db.session import engine

    repo_dir = tmp_path / "repo-pool"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    client = TestClient(app)
    before = engine.pool.checkedout()

    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    assert client.get(
        "/workspace/security/challenge-catalog",
        headers={"X-User-Role": "admin"},
    ).status_code == 200

    assert engine.pool.checkedout() == before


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

def test_workspace_write_rejects_utf8_content_over_byte_limit(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo-byte-limit"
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

    # This is below the Pydantic character limit but exceeds the API's byte limit.
    oversized = "é" * ((workspace_routes.MAX_FILE_BYTES // 2) + 1)
    assert len(oversized) <= 500_000
    assert len(oversized.encode("utf-8")) > workspace_routes.MAX_FILE_BYTES
    response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        json={"content": oversized, "expected_content": "before\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 413, response.text
    assert target.read_text(encoding="utf-8") == "before\n"


@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="race-resistant directory-descriptor operations require POSIX dir_fd support",
)
def test_workspace_read_uses_pinned_parent_after_path_is_replaced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "repo-read-dirfd"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    nested = repo_dir / "nested"
    nested.mkdir()
    (nested / "notes.txt").write_text("inside repository\n", encoding="utf-8")
    outside = tmp_path / "outside-read"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside sentinel\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    real_open_parent = workspace_routes._open_parent_directory

    def replace_parent_after_open(root: Path, relative_path: str) -> tuple[int, str, str]:
        descriptor, name, normalized = real_open_parent(root, relative_path)
        if relative_path == "nested/notes.txt":
            os.rename(nested, repo_dir / "nested-original")
            os.symlink(outside, nested, target_is_directory=True)
        return descriptor, name, normalized

    monkeypatch.setattr(workspace_routes, "_open_parent_directory", replace_parent_after_open)
    response = client.get(
        f"/workspace/{repository_id}/file",
        params={"path": "nested/notes.txt"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["content"] == "inside repository\n"
    assert (outside / "notes.txt").read_text(encoding="utf-8") == "outside sentinel\n"


@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="race-resistant directory-descriptor operations require POSIX dir_fd support",
)
def test_workspace_write_uses_pinned_parent_after_path_is_replaced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "repo-write-dirfd"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    nested = repo_dir / "nested"
    nested.mkdir()
    (nested / "notes.txt").write_text("before\n", encoding="utf-8")
    outside = tmp_path / "outside-write"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside sentinel\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    real_open_parent = workspace_routes._open_parent_directory

    def replace_parent_after_open(root: Path, relative_path: str) -> tuple[int, str, str]:
        descriptor, name, normalized = real_open_parent(root, relative_path)
        if relative_path == "nested/notes.txt":
            os.rename(nested, repo_dir / "nested-original")
            os.symlink(outside, nested, target_is_directory=True)
        return descriptor, name, normalized

    monkeypatch.setattr(workspace_routes, "_open_parent_directory", replace_parent_after_open)
    response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "nested/notes.txt"},
        json={"content": "updated\n", "expected_content": "before\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["path"] == "nested/notes.txt"
    assert (repo_dir / "nested-original" / "notes.txt").read_text(encoding="utf-8") == "updated\n"
    assert (outside / "notes.txt").read_text(encoding="utf-8") == "outside sentinel\n"



@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="no-follow descriptor-relative access requires POSIX dir_fd support",
)
def test_workspace_read_rejects_symlink_target(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo-read-link"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    outside = tmp_path / "outside-read-link.txt"
    outside.write_text("outside sentinel\n", encoding="utf-8")
    (repo_dir / "linked.txt").symlink_to(outside)

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    response = client.get(
        f"/workspace/{repository_id}/file",
        params={"path": "linked.txt"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 400
    assert outside.read_text(encoding="utf-8") == "outside sentinel\n"
    assert (repo_dir / "linked.txt").is_symlink()


@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="no-follow descriptor-relative access requires POSIX dir_fd support",
)
def test_workspace_write_rejects_symlink_target_without_touching_outside_file(
    tmp_path: Path,
) -> None:
    repo_dir = tmp_path / "repo-write-link"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    outside = tmp_path / "outside-write-link.txt"
    outside.write_text("outside sentinel\n", encoding="utf-8")
    (repo_dir / "linked.txt").symlink_to(outside)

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
        params={"path": "linked.txt"},
        json={"content": "attacker-controlled\n", "expected_content": "outside sentinel\n"},
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 400
    assert outside.read_text(encoding="utf-8") == "outside sentinel\n"
    assert (repo_dir / "linked.txt").is_symlink()



def test_workspace_file_operations_fail_closed_when_dirfd_access_is_unsupported(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "repo-dirfd-unsupported"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    target = repo_dir / "notes.txt"
    target.write_text("original\\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    monkeypatch.setattr(workspace_routes, "_supports_dirfd_file_access", lambda: False)

    read_response = client.get(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        headers={"X-User-Role": "admin"},
    )
    write_response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        json={"content": "attacker-controlled\\n", "expected_content": "original\\n"},
        headers={"X-User-Role": "admin"},
    )

    tree_response = client.get(
        f"/workspace/{repository_id}/tree",
        headers={"X-User-Role": "admin"},
    )

    assert read_response.status_code == 501, read_response.text
    assert tree_response.status_code == 501, tree_response.text
    assert write_response.status_code == 501, write_response.text
    assert target.read_text(encoding="utf-8") == "original\\n"



@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access() or not hasattr(os, "mkfifo"),
    reason="FIFO safety regression requires POSIX descriptor-relative access",
)
def test_workspace_file_operations_reject_fifo_without_blocking(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo-fifo"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    fifo = repo_dir / "events.pipe"
    os.mkfifo(fifo)

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    read_response = client.get(
        f"/workspace/{repository_id}/file",
        params={"path": "events.pipe"},
        headers={"X-User-Role": "admin"},
    )
    write_response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "events.pipe"},
        json={"content": "must not replace a FIFO"},
        headers={"X-User-Role": "admin"},
    )

    assert read_response.status_code == 400, read_response.text
    assert write_response.status_code == 400, write_response.text
    assert stat.S_ISFIFO(fifo.stat().st_mode)


@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="bounded no-follow tree enumeration requires POSIX dir_fd support",
)
def test_workspace_tree_is_bounded_and_does_not_follow_symlink_directories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "repo-tree-bounded"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    outside = tmp_path / "outside-tree"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside sentinel\n", encoding="utf-8")
    (repo_dir / "external").symlink_to(outside, target_is_directory=True)
    for index in range(12):
        (repo_dir / f"note-{index:02d}.txt").write_text("inside\n", encoding="utf-8")

    monkeypatch.setattr(workspace_routes, "MAX_TREE_ENTRIES", 4)
    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    response = client.get(
        f"/workspace/{repository_id}/tree",
        headers={"X-User-Role": "admin"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["truncated"] is True
    assert len(payload["files"]) <= 4
    assert all(not item["path"].startswith("external/") for item in payload["files"])
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "outside sentinel\n"

def test_workspace_tree_route_is_registered_exactly_once() -> None:
    """Keep the private directory opener from shadowing the tree API route."""
    tree_routes = [
        route
        for route in workspace_routes.router.routes
        if getattr(route, "path", None) == "/workspace/{repository_id}/tree"
        and "GET" in getattr(route, "methods", set())
    ]

    assert len(tree_routes) == 1
    assert tree_routes[0].endpoint is workspace_routes.workspace_tree


@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="no-follow descriptor-relative access requires POSIX dir_fd support",
)
def test_workspace_file_access_rejects_symlinked_repository_ancestor_after_registration(
    tmp_path: Path,
) -> None:
    parent = tmp_path / "workspace-parent"
    repo_dir = parent / "repo"
    repo_dir.mkdir(parents=True)
    _create_git_repo(repo_dir)
    (repo_dir / "notes.txt").write_text("inside sentinel\\n", encoding="utf-8")

    outside_parent = tmp_path / "outside-parent"
    outside_repo = outside_parent / "repo"
    outside_repo.mkdir(parents=True)
    _create_git_repo(outside_repo)
    outside_file = outside_repo / "notes.txt"
    outside_file.write_text("outside sentinel\\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    # Replace an ancestor after registration. The stored canonical path must
    # not be re-resolved through this attacker-controlled symlink.
    os.rename(parent, tmp_path / "workspace-parent-original")
    parent.symlink_to(outside_parent, target_is_directory=True)

    read_response = client.get(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        headers={"X-User-Role": "admin"},
    )
    write_response = client.put(
        f"/workspace/{repository_id}/file",
        params={"path": "notes.txt"},
        json={"content": "attacker-controlled\\n"},
        headers={"X-User-Role": "admin"},
    )

    assert read_response.status_code == 400, read_response.text
    assert write_response.status_code == 400, write_response.text
    assert (tmp_path / "workspace-parent-original" / "repo" / "notes.txt").read_text(encoding="utf-8") == "inside sentinel\\n"
    assert outside_file.read_text(encoding="utf-8") == "outside sentinel\\n"



@pytest.mark.skipif(
    not workspace_routes._supports_dirfd_file_access(),
    reason="secret-path API regression requires POSIX descriptor-relative access",
)
def test_workspace_tree_and_file_api_exclude_common_secret_material(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo-secret-paths"
    repo_dir.mkdir()
    _create_git_repo(repo_dir)
    (repo_dir / "nested").mkdir()
    secret_files = {
        ".env.development": "DATABASE_URL=fixture-only\n",
        ".npmrc": "//registry.example/:_authToken=fixture-only\n",
        "credentials.json": '{"private_key": "fixture-only"}\n',
        "server.key": "fixture private key material\n",
        "nested/.env.staging": "API_TOKEN=fixture-only\n",
        ".AWS/credentials": "aws_access_key_id=fixture-only\n",
        ".envrc": "export API_TOKEN=fixture-only\n",
        ".CONFIG/GCLOUD/application_default_credentials.json": '{"client_id": "fixture-only"}\n',
        ".DOCKER/config.json": '{"auths": {"registry.example": {"auth": "fixture-only"}}}\n',
        "production-service-account.json": '{"private_key": "fixture-only"}\n',
        ".pgpass": "db:5432:*:user:fixture-only\n",
        ".terraformrc": "credentials \"registry.example\" {}\n",
        ".config/GH/hosts.yml": "oauth_token: fixture-only\n",
        ".config/CONTAINERS/auth.json": '{"auths": {"registry.example": {"auth": "fixture-only"}}}\n',
        ".config/PIP/pip.conf": "[global]\\nindex-url = https://fixture-user:fixture-only@packages.example/simple\\n",
        ".config/PYPOETRY/auth.toml": "[http-basic.private]\\nusername = \"fixture-user\"\\npassword = \"fixture-only\"\\n",
        ".config/UV/uv.toml": "[[index]]\\nname = \"private\"\\nurl = \"https://fixture-user:fixture-only@packages.example/simple\"\\n",
        ".config/HELM/registry/config.json": '{"auths": {"registry.example": {"auth": "fixture-only"}}}\n',
        ".config/AGE/keys.txt": "AGE-SECRET-KEY-1FIXTUREONLY\\n",
        ".config/SOPS/age/keys.txt": "AGE-SECRET-KEY-1FIXTUREONLY\\n",
        ".terraform.d/credentials.tfrc.json": '{"credentials": {"registry.terraform.io": {"token": "fixture-only"}}}\n',
        ".oci/config": "[DEFAULT]\\nauth=api_key\\nkey_file=/tmp/fixture-only.pem\\n",
        ".config/YARN/config.yml": "npmRegistryServer: https://registry.example\\nnpmAuthToken: fixture-only\\n",
        ".config/RCLONE/rclone.conf": "[remote]\\ntoken = fixture-only\\n",
        ".config/CONFIGSTORE/npm.json": '{"_authToken": "fixture-only"}\n',
        ".config/GH-COPILOT/hosts.json": '{"token": "fixture-only"}\n',
        ".cargo/credentials.toml": "[registries.private]\\ntoken = \"fixture-only\"\\n",
        ".gem/credentials": "---\\n:rubygems_api_key: fixture-only\\n",
        ".bundle/config": "BUNDLE_PRIVATE__PASSWORD: fixture-only\\n",
        ".gradle/gradle.properties": "repoUser=fixture-only\\nrepoPassword=fixture-only\\n",
        ".m2/settings.xml": "<settings><servers><server><password>fixture-only</password></server></servers></settings>\\n",
        ".password-store/work/fixture.gpg": "fixture ciphertext\\n",
        ".config/opencode/opencode.json": '{"provider": {"openai": {"options": {"apiKey": "fixture-only"}}}}\n',
        ".local/share/opencode/auth.json": '{"provider": "openai", "key": "fixture-only"}\n',
        ".codex/auth.json": '{"OPENAI_API_KEY": "fixture-only"}\n',
    }
    for relative_path, content in secret_files.items():
        target = repo_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (repo_dir / "README.md").write_text("safe workspace content\n", encoding="utf-8")

    client = TestClient(app)
    registered = client.post(
        "/repositories/local",
        json={"path": str(repo_dir)},
        headers={"X-User-Role": "admin"},
    )
    assert registered.status_code == 200, registered.text
    repository_id = registered.json()["id"]

    tree_response = client.get(
        f"/workspace/{repository_id}/tree",
        headers={"X-User-Role": "admin"},
    )
    assert tree_response.status_code == 200, tree_response.text
    visible_paths = {entry["path"] for entry in tree_response.json()["files"]}
    assert "README.md" in visible_paths
    assert all(path not in visible_paths for path in secret_files)

    for relative_path, original_content in secret_files.items():
        read_response = client.get(
            f"/workspace/{repository_id}/file",
            params={"path": relative_path},
            headers={"X-User-Role": "admin"},
        )
        write_response = client.put(
            f"/workspace/{repository_id}/file",
            params={"path": relative_path},
            json={"content": "must not replace secret material"},
            headers={"X-User-Role": "admin"},
        )
        assert read_response.status_code == 403, (relative_path, read_response.text)
        assert write_response.status_code == 403, (relative_path, write_response.text)
        assert (repo_dir / relative_path).read_text(encoding="utf-8") == original_content
