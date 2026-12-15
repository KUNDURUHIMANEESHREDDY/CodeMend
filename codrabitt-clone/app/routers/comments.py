from fastapi import APIRouter, Depends, HTTPException
import httpx
import os
from sqlalchemy import select

from ..database import get_db
from ..auth import get_auth
from ..models import OAuthToken

router = APIRouter(prefix="/api/v1", tags=["comments"])


@router.post("/gh-comments", response_model=dict)
async def post_github_comment(
    comment_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Post a comment to a GitHub PR."""

    pr_id = comment_data.get("pr_id")
    repo_id = comment_data.get("repo_id")
    comment_body = comment_data.get("comment_body")

    if not all([pr_id, repo_id, comment_body]):
        raise HTTPException(status_code=400, detail="Missing: pr_id, repo_id, comment_body")

    # Get GitHub token from stored OAuth token or environment
    github_token = os.getenv("GITHUB_TOKEN")
    result = await db.execute(
        select(OAuthToken).filter(
            OAuthToken.repo_id == repo_id,
            OAuthToken.provider == "github",
        )
    )
    oauth_token = result.scalar_one_or_none()
    if oauth_token:
        github_token = oauth_token.get_access_token()

    if not github_token:
        raise HTTPException(status_code=500, detail="GitHub token not configured")

    # GitHub API endpoint
    api_url = f"https://api.github.com/repos/{repo_id}/issues/{pr_id}/comments"

    headers = {
        "Authorization": f"token {github_token}",
        "Accept": "application/vnd.github+json",
    }

    payload = {
        "body": comment_body,
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(api_url, headers=headers, json=payload)

    if response.status_code != 201:
        error_detail = f"GitHub API error {response.status_code}: {response.text}"
        raise HTTPException(status_code=500, detail=error_detail)

    return {
        "status": "posted",
        "pr_id": pr_id,
        "repo_id": repo_id,
        "comment_url": response.json().get("html_url"),
    }


@router.post("/gl-comments", response_model=dict)
async def post_gitlab_comment(
    comment_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Post a comment to a GitLab PR."""

    pr_id = comment_data.get("pr_id")
    repo_id = comment_data.get("repo_id")  # GitLab group/project URL
    comment_body = comment_data.get("comment_body")

    if not all([pr_id, repo_id, comment_body]):
        raise HTTPException(status_code=400, detail="Missing: pr_id, repo_id, comment_body")

    # Get GitLab token from stored OAuth token or environment
    gitlab_token = os.getenv("GITLAB_TOKEN")
    result = await db.execute(
        select(OAuthToken).filter(
            OAuthToken.repo_id == repo_id,
            OAuthToken.provider == "gitlab",
        )
    )
    oauth_token = result.scalar_one_or_none()
    if oauth_token:
        gitlab_token = oauth_token.get_access_token()

    if not gitlab_token:
        raise HTTPException(status_code=500, detail="GitLab token not configured")

    # GitLab API endpoint
    api_url = f"https://gitlab.com/api/v4/projects/{repo_id}/merge_requests/{pr_id}/notes"

    headers = {
        "PRIVATE-TOKEN": gitlab_token,
        "Content-Type": "application/json",
    }

    payload = {
        "body": comment_body,
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(api_url, headers=headers, json=payload)

    if response.status_code != 201:
        error_detail = f"GitLab API error {response.status_code}: {response.text}"
        raise HTTPException(status_code=500, detail=error_detail)

    return {
        "status": "posted",
        "pr_id": pr_id,
        "repo_id": repo_id,
        "comment_url": response.json().get("url"),
    }
