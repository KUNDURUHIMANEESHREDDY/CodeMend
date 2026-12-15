"""Authentication and authorization (local-first baseline with resource-level access control)."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from autofix_os.auth.token import user_from_token, verify_token

bearer = HTTPBearer(auto_error=False)

ROLES: dict[str, int] = {
    "viewer": 0,
    "developer": 1,
    "maintainer": 2,
    "admin": 3,
}

#: Opt-in for the local development posture. Without it the API refuses every
#: request: an unauthenticated caller used to receive the ``admin`` role, and
#: the role names doubled as passwords (``Bearer admin``).
DEV_AUTH_ENV = "AUTOFIX_DEV_AUTH"

#: Opt-in that lets a client choose its own role. Test-only: in production the
#: role comes from the API key alone.
TEST_ROLE_HEADER_ENV = "AUTOFIX_ALLOW_TEST_ROLE_HEADER"


def _api_key() -> str | None:
    return os.getenv("AUTOFIX_API_KEY")


def _dev_mode() -> bool:
    return os.getenv(DEV_AUTH_ENV) == "1"


async def get_current_user(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer)
) -> dict[str, Any]:
    key = _api_key()
    dev_mode = _dev_mode()
    if key is None and not dev_mode:
        # Default deny. The API is disabled unless the operator configured a
        # key or explicitly opted into the development posture.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "API is disabled. Set AUTOFIX_API_KEY to enable it, or "
                f"{DEV_AUTH_ENV}=1 for local development only."
            ),
        )

    role: str = "admin"
    subject: str = "local"
    org_id: str | None = None
    allowed_repos: list[str] | None = None

    # A login-issued bearer token is a valid credential in any mode. Verify it
    # before falling through to API-key or development-role authentication.
    if creds and creds.credentials:
        token_user = user_from_token(creds.credentials)
        if token_user is not None:
            return token_user

    if key is not None:
        # Authenticated mode: the API key is the only accepted credential.
        provided_token = creds.credentials if creds else request.headers.get("X-API-Key")
        if not provided_token or provided_token != key:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
        subject = "api-key"
        role = "admin"
        if os.getenv(TEST_ROLE_HEADER_ENV) == "1" and "X-User-Role" in request.headers:
            r_hdr = request.headers["X-User-Role"].lower()
            if r_hdr not in ROLES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=f"invalid role: {r_hdr}"
                )
            role = r_hdr
    else:
        # Explicit local-development mode: the role may be claimed by a token
        # or a header. This is opt-in and must never be the default.
        if creds and creds.credentials:
            token_lower = creds.credentials.lower()
            if token_lower in ROLES:
                role = token_lower
                subject = f"token-{token_lower}"
            else:
                for r in ("admin", "maintainer", "developer", "viewer"):
                    if r in token_lower:
                        role = r
                        subject = f"token-{r}"
                        break
        if "X-User-Role" in request.headers:
            r_hdr = request.headers["X-User-Role"].lower()
            if r_hdr not in ROLES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=f"invalid role: {r_hdr}"
                )
            role = r_hdr

        # The organisation and repository scope are client-declared, so they
        # are only honoured in the explicit development posture.
        org_id = request.headers.get("X-Organization-Id")
        allowed_repos_raw = request.headers.get("X-Allowed-Repositories")
        allowed_repos = (
            [r.strip() for r in allowed_repos_raw.split(",") if r.strip()]
            if allowed_repos_raw is not None
            else None
        )
        custom_sub = request.headers.get("X-User-Subject") or request.headers.get("X-User-Id")
        if custom_sub:
            subject = custom_sub

    return {
        "subject": subject,
        "role": role,
        "organization_id": org_id,
        "allowed_repositories": allowed_repos,
    }


def require_role(min_role: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Enforce minimum role required for endpoint access."""

    def dep(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        user_role = user.get("role", "viewer")
        if ROLES.get(user_role, -1) < ROLES.get(min_role, 99):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"forbidden: requires {min_role} role (current: {user_role})",
            )
        return user

    return dep


def can_access_repository(repo: Any, user: dict[str, Any]) -> bool:
    """Check if user has authorization to access the specific repository."""
    # Organization tenancy check
    user_org = user.get("organization_id")
    repo_org = getattr(repo, "organization_id", None)
    if user_org is not None and repo_org is not None and user_org != repo_org:
        return False

    # Explicit repository allowlist check
    allowed_repos = user.get("allowed_repositories")
    if allowed_repos is not None:
        return getattr(repo, "id", None) in allowed_repos

    return True


def check_repository_access(repo: Any, user: dict[str, Any]) -> Any:
    """Validate repository access or raise 403 Forbidden."""
    if not can_access_repository(repo, user):
        user_org = user.get("organization_id")
        repo_org = getattr(repo, "organization_id", None)
        if user_org is not None and repo_org is not None and user_org != repo_org:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="forbidden: repository belongs to another organization",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="forbidden: access to this repository is not permitted",
        )
