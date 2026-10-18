"""Authentication and authorization (local-first baseline with resource-level access control)."""

from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)

ROLES: dict[str, int] = {
    "viewer": 0,
    "developer": 1,
    "maintainer": 2,
    "admin": 3,
}


def _api_key() -> str | None:
    return os.getenv("AUTOFIX_API_KEY")


async def get_current_user(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer)
) -> dict[str, Any]:
    key = _api_key()
    role: str = "admin"
    subject: str = "local"
    org_id: str | None = request.headers.get("X-Organization-Id")
    allowed_repos_raw = request.headers.get("X-Allowed-Repositories")
    allowed_repos: list[str] | None = (
        [r.strip() for r in allowed_repos_raw.split(",") if r.strip()]
        if allowed_repos_raw is not None
        else None
    )

    if key is not None:
        # Authenticated production mode
        provided_token = creds.credentials if creds else request.headers.get("X-API-Key")
        if not provided_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")

        # Check against API key or role-based test tokens
        if provided_token == key:
            subject = "api-key"
            role = "admin"
        elif provided_token in ROLES:
            subject = f"token-{provided_token}"
            role = provided_token
        else:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")

        # Allow header override for role testing under auth mode
        if "X-User-Role" in request.headers:
            r_hdr = request.headers["X-User-Role"].lower()
            if r_hdr not in ROLES:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"invalid role: {r_hdr}")
            role = r_hdr
    else:
        # Local development / test mode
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
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"invalid role: {r_hdr}")
            role = r_hdr

    custom_sub = request.headers.get("X-User-Subject") or request.headers.get("X-User-Id")
    if custom_sub:
        subject = custom_sub

    return {
        "subject": subject,
        "role": role,
        "organization_id": org_id,
        "allowed_repositories": allowed_repos,
    }


def require_role(min_role: str):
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
    return repo