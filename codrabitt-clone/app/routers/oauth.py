from fastapi import APIRouter, Depends, HTTPException, Request, Query
import secrets
import os
import httpx
from datetime import datetime, timezone
from urllib.parse import urlencode

from ..database import get_db
from ..auth import get_auth
from ..models import OAuthToken

router = APIRouter(prefix="/api/v1/oauth", tags=["oauth"])

OAUTH_STATE_STORE: dict = {}


@router.get("/github/authorize", response_model=dict)
async def oauth_github_authorize(
    repo_id: str,
    auth = Depends(get_auth),
):
    """Get GitHub OAuth authorization URL."""
    client_id = os.getenv("GITHUB_OAUTH_CLIENT_ID")
    if not client_id:
        raise HTTPException(status_code=500, detail="GITHUB_OAUTH_CLIENT_ID not configured")

    # Generate state parameter for CSRF protection
    state = secrets.token_urlsafe(32)

    params = {
        "client_id": client_id,
        "redirect_uri": os.getenv("GITHUB_OAUTH_REDIRECT_URI", "http://127.0.0.1:8000/api/v1/oauth/github/callback"),
        "scope": "repo,read:user",
        "state": state,
    }

    authorize_url = f"https://github.com/login/oauth/authorize?{urlencode(params)}"

    OAUTH_STATE_STORE[state] = {
        "repo_id": repo_id,
        "provider": "github",
        "created_at": datetime.now(timezone.utc),
    }

    return {
        "authorize_url": authorize_url,
        "state": state,
        "repo_id": repo_id,
    }


@router.get("/github/callback", response_model=dict)
async def oauth_github_callback(
    code: str,
    state: str,
    repo_id: str,
    db = Depends(get_db),
):
    """Handle GitHub OAuth callback."""
    # Validate OAuth state parameter (CSRF protection)
    state_data = OAUTH_STATE_STORE.pop(state, None)
    if not state_data:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state parameter")
    if state_data.get("repo_id") != repo_id:
        raise HTTPException(status_code=400, detail="OAuth state repo_id does not match request")
    if state_data.get("provider") != "github":
        raise HTTPException(status_code=400, detail="OAuth state provider mismatch")

    client_id = os.getenv("GITHUB_OAUTH_CLIENT_ID")
    client_secret = os.getenv("GITHUB_OAUTH_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="GitHub OAuth not configured")

    # Exchange code for access token
    async with httpx.AsyncClient() as client:
        token_response = await client.post(
            "https://github.com/login/oauth/access_token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": os.getenv("GITHUB_OAUTH_REDIRECT_URI", "http://127.0.0.1:8000/api/v1/oauth/github/callback"),
            },
            headers={"Accept": "application/json"},
        )

    if token_response.status_code != 200:
        raise HTTPException(status_code=400, detail="Failed to exchange OAuth code")

    token_data = token_response.json()
    access_token = token_data.get("access_token")

    if not access_token:
        raise HTTPException(status_code=400, detail="No access token in response")

    # Store OAuth token in database
    result = await db.execute(
        select(OAuthToken).filter(
            OAuthToken.repo_id == repo_id,
            OAuthToken.provider == "github",
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        existing.set_access_token(access_token)
        existing.set_refresh_token(token_data.get("refresh_token"))
        existing.scope = token_data.get("scope")
        existing.updated_at = datetime.now(timezone.utc)
    else:
        oauth_token = OAuthToken(
            repo_id=repo_id,
            provider="github",
        )
        oauth_token.set_access_token(access_token)
        oauth_token.set_refresh_token(token_data.get("refresh_token"))
        oauth_token.scope = token_data.get("scope")
        db.add(oauth_token)

    await db.commit()

    return {
        "status": "connected",
        "provider": "github",
        "repo_id": repo_id,
        "message": "GitHub OAuth connected successfully",
    }


@router.get("/gitlab/authorize", response_model=dict)
async def oauth_gitlab_authorize(
    repo_id: str,
    auth = Depends(get_auth),
):
    """Get GitLab OAuth authorization URL."""
    client_id = os.getenv("GITLAB_OAUTH_CLIENT_ID")
    if not client_id:
        raise HTTPException(status_code=500, detail="GITLAB_OAUTH_CLIENT_ID not configured")

    state = secrets.token_urlsafe(32)

    params = {
        "client_id": client_id,
        "redirect_uri": os.getenv("GITLAB_OAUTH_REDIRECT_URI", "http://127.0.0.1:8000/api/v1/oauth/gitlab/callback"),
        "response_type": "code",
        "scope": "api read_user",
        "state": state,
    }

    authorize_url = f"https://gitlab.com/oauth/authorize?{urlencode(params)}"

    OAUTH_STATE_STORE[state] = {
        "repo_id": repo_id,
        "provider": "gitlab",
        "created_at": datetime.now(timezone.utc),
    }

    return {
        "authorize_url": authorize_url,
        "state": state,
        "repo_id": repo_id,
    }


@router.get("/gitlab/callback", response_model=dict)
async def oauth_gitlab_callback(
    code: str,
    state: str,
    repo_id: str,
    db = Depends(get_db),
):
    """Handle GitLab OAuth callback."""
    state_data = OAUTH_STATE_STORE.pop(state, None)
    if not state_data:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state parameter")
    if state_data.get("repo_id") != repo_id:
        raise HTTPException(status_code=400, detail="OAuth state repo_id does not match request")
    if state_data.get("provider") != "gitlab":
        raise HTTPException(status_code=400, detail="OAuth state provider mismatch")

    client_id = os.getenv("GITLAB_OAUTH_CLIENT_ID")
    client_secret = os.getenv("GITLAB_OAUTH_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="GitLab OAuth not configured")

    async with httpx.AsyncClient() as client:
        token_response = await client.post(
            "https://gitlab.com/oauth/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": os.getenv("GITLAB_OAUTH_REDIRECT_URI", "http://127.0.0.1:8000/api/v1/oauth/gitlab/callback"),
                "grant_type": "authorization_code",
            },
            headers={"Accept": "application/json"},
        )

    if token_response.status_code != 200:
        raise HTTPException(status_code=400, detail="Failed to exchange OAuth code")

    token_data = token_response.json()
    access_token = token_data.get("access_token")

    if not access_token:
        raise HTTPException(status_code=400, detail="No access token in response")

    result = await db.execute(
        select(OAuthToken).filter(
            OAuthToken.repo_id == repo_id,
            OAuthToken.provider == "gitlab",
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        existing.set_access_token(access_token)
        existing.set_refresh_token(token_data.get("refresh_token"))
        existing.scope = token_data.get("scope")
        existing.updated_at = datetime.now(timezone.utc)
    else:
        oauth_token = OAuthToken(
            repo_id=repo_id,
            provider="gitlab",
        )
        oauth_token.set_access_token(access_token)
        oauth_token.set_refresh_token(token_data.get("refresh_token"))
        oauth_token.scope = token_data.get("scope")
        db.add(oauth_token)

    await db.commit()

    return {
        "status": "connected",
        "provider": "gitlab",
        "repo_id": repo_id,
        "message": "GitLab OAuth connected successfully",
    }


@router.get("/token/{repo_id}/{provider}", response_model=dict)
async def get_oauth_token(
    repo_id: str,
    provider: str,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get stored OAuth token for a repo/provider (returns masked value)."""

    result = await db.execute(
        select(OAuthToken).filter(
            OAuthToken.repo_id == repo_id,
            OAuthToken.provider == provider,
        )
    )
    token = result.scalar_one_or_none()

    if not token:
        raise HTTPException(status_code=404, detail="OAuth token not found")

    return {
        "repo_id": token.repo_id,
        "provider": token.provider,
        "access_token_prefix": token.get_access_token()[:8] + "..." if token.get_access_token() else "",
        "scope": token.scope,
        "created_at": token.created_at.isoformat() if token.created_at else None,
        "updated_at": token.updated_at.isoformat() if token.updated_at else None,
    }
