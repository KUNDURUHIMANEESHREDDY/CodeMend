"""Unit tests for authentication, roles, and resource-level authorization."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from autofix_os.auth.auth import (
    ROLES,
    can_access_repository,
    check_repository_access,
    get_current_user,
    require_role,
)


def test_roles_hierarchy():
    assert ROLES["viewer"] < ROLES["developer"]
    assert ROLES["developer"] < ROLES["maintainer"]
    assert ROLES["maintainer"] < ROLES["admin"]


def test_require_role_allowed():
    dep_viewer = require_role("viewer")
    assert dep_viewer({"role": "viewer"})["role"] == "viewer"
    assert dep_viewer({"role": "developer"})["role"] == "developer"
    assert dep_viewer({"role": "admin"})["role"] == "admin"

    dep_dev = require_role("developer")
    assert dep_dev({"role": "developer"})["role"] == "developer"
    assert dep_dev({"role": "maintainer"})["role"] == "maintainer"
    assert dep_dev({"role": "admin"})["role"] == "admin"

    dep_maint = require_role("maintainer")
    assert dep_maint({"role": "maintainer"})["role"] == "maintainer"
    assert dep_maint({"role": "admin"})["role"] == "admin"

    dep_admin = require_role("admin")
    assert dep_admin({"role": "admin"})["role"] == "admin"


def test_require_role_forbidden():
    dep_dev = require_role("developer")
    with pytest.raises(HTTPException) as exc:
        dep_dev({"role": "viewer"})
    assert exc.value.status_code == 403

    dep_maint = require_role("maintainer")
    with pytest.raises(HTTPException) as exc:
        dep_maint({"role": "developer"})
    assert exc.value.status_code == 403

    dep_admin = require_role("admin")
    with pytest.raises(HTTPException) as exc:
        dep_admin({"role": "maintainer"})
    assert exc.value.status_code == 403


def test_can_access_repository_organization_tenancy():
    repo_org1 = MagicMock(id="repo-1", organization_id="org-1")
    repo_org2 = MagicMock(id="repo-2", organization_id="org-2")
    repo_no_org = MagicMock(id="repo-3", organization_id=None)

    user_org1 = {"role": "developer", "organization_id": "org-1", "allowed_repositories": None}
    user_no_org = {"role": "developer", "organization_id": None, "allowed_repositories": None}

    # Matching organization: allowed
    assert can_access_repository(repo_org1, user_org1) is True
    # Different organization: denied
    assert can_access_repository(repo_org2, user_org1) is False
    # User with no organization can access repo without org restriction
    assert can_access_repository(repo_org1, user_no_org) is True
    assert can_access_repository(repo_no_org, user_org1) is True


def test_can_access_repository_allowlist():
    repo1 = MagicMock(id="repo-1", organization_id=None)
    repo2 = MagicMock(id="repo-2", organization_id=None)

    user_scoped = {"role": "developer", "organization_id": None, "allowed_repositories": ["repo-1"]}

    assert can_access_repository(repo1, user_scoped) is True
    assert can_access_repository(repo2, user_scoped) is False


def test_check_repository_access_raises_403():
    repo_org2 = MagicMock(id="repo-2", organization_id="org-2")
    user_org1 = {"role": "developer", "organization_id": "org-1", "allowed_repositories": None}

    with pytest.raises(HTTPException) as exc:
        check_repository_access(repo_org2, user_org1)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_get_current_user_local_mode_is_closed_by_default(monkeypatch):
    """Without a key and without the explicit dev opt-in, the API refuses."""
    monkeypatch.delenv("AUTOFIX_API_KEY", raising=False)
    monkeypatch.delenv("AUTOFIX_DEV_AUTH", raising=False)
    req = MagicMock(headers={})
    with pytest.raises(HTTPException) as exc:
        await get_current_user(req, creds=None)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_dev_mode_is_opt_in(monkeypatch):
    monkeypatch.delenv("AUTOFIX_API_KEY", raising=False)
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")
    req = MagicMock(headers={})
    user = await get_current_user(req, creds=None)
    assert user["role"] == "admin"
    assert user["subject"] == "local"


@pytest.mark.asyncio
async def test_get_current_user_headers_parsed(monkeypatch):
    monkeypatch.delenv("AUTOFIX_API_KEY", raising=False)
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")
    req = MagicMock(
        headers={
            "X-User-Role": "developer",
            "X-Organization-Id": "org-test",
            "X-Allowed-Repositories": "repo-a, repo-b",
            "X-User-Subject": "dev-user-42",
        }
    )
    user = await get_current_user(req, creds=None)
    assert user["role"] == "developer"
    assert user["organization_id"] == "org-test"
    assert user["allowed_repositories"] == ["repo-a", "repo-b"]
    assert user["subject"] == "dev-user-42"


@pytest.mark.asyncio
async def test_get_current_user_invalid_role(monkeypatch):
    monkeypatch.delenv("AUTOFIX_API_KEY", raising=False)
    monkeypatch.setenv("AUTOFIX_DEV_AUTH", "1")
    req = MagicMock(headers={"X-User-Role": "super-hacker"})
    with pytest.raises(HTTPException) as exc:
        await get_current_user(req, creds=None)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_get_current_user_with_api_key_env(monkeypatch):
    monkeypatch.setenv("AUTOFIX_API_KEY", "secret-test-key")

    req = MagicMock(headers={})

    # Missing credentials: 401
    with pytest.raises(HTTPException) as exc:
        await get_current_user(req, creds=None)
    assert exc.value.status_code == 401

    # Wrong credentials: 401
    bad_creds = MagicMock(credentials="wrong-token")
    with pytest.raises(HTTPException) as exc:
        await get_current_user(req, creds=bad_creds)
    assert exc.value.status_code == 401

    # Valid API key: 200 Admin
    good_creds = MagicMock(credentials="secret-test-key")
    user = await get_current_user(req, creds=good_creds)
    assert user["role"] == "admin"
    assert user["subject"] == "api-key"
