from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy import select
import hmac
import hashlib
import json
import os
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import WebhookSecret, OAuthToken, TriageItem

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


async def post_github_commit_status(
    repo_full_name: str,
    sha: str,
    state: str,
    target_url: str = None,
    description: str = None,
    context: str = "codrabitt/code-review",
    oauth_token: str = None,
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
    target_url: str = None,
    description: str = None,
    oauth_token: str = None,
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


@router.post("/github")
async def github_webhook(
    request: Request,
    db = Depends(get_db),
):
    """Receive GitHub webhook events."""

    # Get the webhook secret from database or environment
    webhook_secret = None
    result = await db.execute(
        select(WebhookSecret).filter(
            WebhookSecret.provider == "github",
            WebhookSecret.is_active == True,
        )
    )
    db_secret = result.scalar_one_or_none()
    if db_secret:
        webhook_secret = db_secret.secret
    if not webhook_secret:
        webhook_secret = os.getenv("GITHUB_WEBHOOK_SECRET")

    if not webhook_secret:
        raise HTTPException(
            status_code=500,
            detail="GitHub webhook secret not configured. Set GITHUB_WEBHOOK_SECRET or add a webhook secret in the database.",
        )

    # Verify GitHub webhook signature
    signature = request.headers.get("X-Hub-Signature-256")
    if not signature:
        raise HTTPException(status_code=401, detail="Missing X-Hub-Signature-256 header")

    body = await request.body()
    expected = "sha256=" + hmac.new(
        webhook_secret.encode(), body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    # Parse event from already-read body (avoid double-read of request stream)
    event_type = request.headers.get("X-GitHub-Event", "unknown")
    body_data = json.loads(body) if body else {}

    # Handle different event types
    if event_type == "pull_request":
        action = body_data.get("action")
        pr = body_data.get("pull_request", {})
        repo = body_data.get("repository", {})

        status_result = None

        if action in ("opened", "synchronize", "reopened"):
            pr_id = str(pr.get("number"))
            repo_id = repo.get("full_name", repo.get("name", "unknown"))
            pr_head_sha = pr.get("head", {}).get("sha", "")

            # Check if triage item already exists
            result = await db.execute(
                select(TriageItem).filter(
                    TriageItem.pr_id == pr_id,
                    TriageItem.repo_id == repo_id,
                )
            )
            existing = result.scalar_one_or_none()

            if not existing:
                triage = TriageItem(
                    triage_item_id=f"gh-{repo_id}-{pr_id}",
                    repo_id=repo_id,
                    pr_id=pr_id,
                    column="in_review",
                    previous_column=None,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                async with db.begin():
                    db.add(triage)

            # Post status back to GitHub
            oauth_result = await db.execute(
                select(OAuthToken).filter(
                    OAuthToken.repo_id == repo_id,
                    OAuthToken.provider == "github",
                )
            )
            oauth_token = oauth_result.scalar_one_or_none()
            status_result = await post_github_commit_status(
                repo_full_name=repo_id,
                sha=pr_head_sha,
                state="pending",
                description="CodeRabbit review in progress",
                oauth_token=oauth_token.get_access_token() if oauth_token else None,
            )

        return {
            "status": "received",
            "event": event_type,
            "action": action,
            "pr_id": str(pr.get("number", "")),
            "repo_id": repo.get("full_name", repo.get("name", "")),
            "webhook_status": status_result if action in ("opened", "synchronize", "reopened") else None,
        }

    if event_type == "push":
        return {
            "status": "received",
            "event": event_type,
            "action": body_data.get("ref", ""),
            "repo_id": body_data.get("repository", {}).get("full_name", ""),
        }

    return {
        "status": "received",
        "event": event_type,
        "message": "Event processed",
    }


@router.post("/gitlab")
async def gitlab_webhook(
    request: Request,
    db = Depends(get_db),
):
    """Receive GitLab webhook events."""

    # Get the webhook secret/token from database or environment
    webhook_token = None
    result = await db.execute(
        select(WebhookSecret).filter(
            WebhookSecret.provider == "gitlab",
            WebhookSecret.is_active == True,
        )
    )
    db_secret = result.scalar_one_or_none()
    if db_secret:
        webhook_token = db_secret.secret
    if not webhook_token:
        webhook_token = os.getenv("GITLAB_WEBHOOK_TOKEN")

    if not webhook_token:
        raise HTTPException(
            status_code=500,
            detail="GitLab webhook token not configured. Set GITLAB_WEBHOOK_TOKEN or add a webhook secret in the database.",
        )

    token = request.headers.get("X-Gitlab-Token")
    if not token or not hmac.compare_digest(token, webhook_token):
        raise HTTPException(status_code=401, detail="Invalid webhook token")

    body = await request.json()

    event_type = body.get("object_kind", "unknown")

    # Handle different event types
    if event_type == "merge_request":
        mr = body.get("object_attributes", {})
        project = body.get("project", {})

        mr_iid = str(mr.get("iid", ""))
        project_id = str(project.get("id", ""))
        action = mr.get("action", "update")

        status_result = None

        if action in ("open", "update", "reopen"):
            # Check if triage item already exists
            result = await db.execute(
                select(TriageItem).filter(
                    TriageItem.pr_id == mr_iid,
                    TriageItem.repo_id == project_id,
                )
            )
            existing = result.scalar_one_or_none()

            if not existing:
                triage = TriageItem(
                    triage_item_id=f"gl-{project_id}-{mr_iid}",
                    repo_id=project_id,
                    pr_id=mr_iid,
                    column="in_review",
                    previous_column=None,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                async with db.begin():
                    db.add(triage)

            # Post status back to GitLab
            mr_sha = mr.get("last_commit_id", "") or mr.get("sha", "")
            oauth_result = await db.execute(
                select(OAuthToken).filter(
                    OAuthToken.repo_id == project_id,
                    OAuthToken.provider == "gitlab",
                )
            )
            oauth_token = oauth_result.scalar_one_or_none()
            status_result = await post_gitlab_commit_status(
                project_id=project_id,
                sha=mr_sha,
                state="pending",
                description="CodeRabbit review in progress",
                oauth_token=oauth_token.get_access_token() if oauth_token else None,
            )

        return {
            "status": "received",
            "event": event_type,
            "action": action,
            "pr_id": mr_iid,
            "repo_id": project_id,
            "webhook_status": status_result if action in ("open", "update", "reopen") else None,
        }

    return {
        "status": "received",
        "event": event_type,
        "message": "Event processed",
    }
