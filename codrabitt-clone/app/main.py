from fastapi import FastAPI, Depends, HTTPException, Request, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from .database import get_db, init_db
from .models import Finding, VerificationRun, TriageItem, Repo, Review, ChatMessage
from .models import OAuthToken, WebhookSecret, APIKey
from .auth import get_auth, generate_jwt, check_scopes
from .ai_review import generate_ai_review, ClaudeReviewResult, get_claude_client, CLAUDE_API_KEY

import os
import uuid
import asyncio
import secrets
import base64
import hashlib
import hmac
import json
import httpx
from datetime import datetime, timezone
from urllib.parse import urlencode, parse_qs, urlparse
from typing import List, Optional, Dict, Any
from sqlalchemy import select

# OAuth state store for CSRF protection (in-memory; use Redis/DB in production)
OAUTH_STATE_STORE: Dict[str, dict] = {}

app = FastAPI(title="CodeRabbit API Clone", version="0.1.0")

# CORS - Restrictive by default, configure via CORS_ORIGINS env var
_cors_origins = os.getenv("CORS_ORIGINS", "")
allow_origins = [o.strip() for o in _cors_origins.split(",") if o.strip()] if _cors_origins else []

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Accept-Language",
        "Content-Language",
        "Content-Type",
        "Authorization",
        "X-API-Key",
        "X-Hub-Signature-256",
        "X-Gitlab-Token",
        "X-Requested-With",
    ],
)

# Initialize database tables on startup
@app.on_event("startup")
async def startup_init_db():
    await init_db()

# Dependency shortcuts
get_db_dep = Depends(get_db)

from .routers import findings, verification, triage, repos, reviews, comments, analytics, auth, oauth, chat, webhook_secrets, webhooks


# Include all route routers
app.include_router(findings.router)
app.include_router(verification.router)
app.include_router(triage.router)
app.include_router(repos.router)
app.include_router(reviews.router)
app.include_router(comments.router)
app.include_router(analytics.router)
app.include_router(auth.router)
app.include_router(oauth.router)
app.include_router(chat.router)
app.include_router(webhook_secrets.router)
app.include_router(webhooks.router)

@app.get("/health")
async def health():
    """Health check."""
    return {
        "status": "healthy",
        "service": "codrabitt-clone-api",
        "version": "0.1.0",
    }


async def post_github_commit_status(
    repo_full_name: str,
    sha: str,
    state: str,
    target_url: Optional[str] = None,
    description: Optional[str] = None,
    context: str = "codrabitt/code-review",
    oauth_token: Optional[str] = None,
) -> dict:
    """Post commit status back to GitHub."""
    if not oauth_token:
        return {"status": "skipped", "reason": "no_oauth_token"}

    url = f"https://api.github.com/repos/{repo_full_name}/statuses/{sha}"
    headers = {
        "Authorization": f"Bearer {oauth_token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    payload = {
        "state": state,
        "target_url": target_url,
        "description": description or "CodeRabbit review",
        "context": context,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(url, json=payload, headers=headers, timeout=10.0)
        return {
            "status": "posted" if resp.status_code in (200, 201) else "failed",
            "status_code": resp.status_code,
            "response": resp.text[:200] if resp.status_code not in (200, 201) else None,
        }


async def post_gitlab_commit_status(
    project_id: str,
    sha: str,
    state: str,
    target_url: Optional[str] = None,
    description: Optional[str] = None,
    oauth_token: Optional[str] = None,
) -> dict:
    """Post commit status back to GitLab."""
    if not oauth_token:
        return {"status": "skipped", "reason": "no_oauth_token"}

    url = f"https://gitlab.com/api/v4/projects/{project_id}/statuses/{sha}"
    headers = {
        "PRIVATE-TOKEN": oauth_token,
        "Content-Type": "application/json",
    }
    payload = {
        "state": state,
        "target_url": target_url,
        "description": description or "CodeRabbit review",
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(url, json=payload, headers=headers, timeout=10.0)
        return {
            "status": "posted" if resp.status_code in (200, 201) else "failed",
            "status_code": resp.status_code,
            "response": resp.text[:200] if resp.status_code not in (200, 201) else None,
        }


