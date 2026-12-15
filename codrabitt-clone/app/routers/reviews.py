from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Optional, List, Dict, Any
from sqlalchemy import select
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import Review
from ..ai_review import generate_ai_review, get_claude_client_safe, ClaudeReviewResult

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])


@router.get("", response_model=List[dict])
async def list_reviews(
    repo_id: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """List stored AI reviews."""

    query = select(Review)
    if repo_id:
        query = query.filter(Review.repo_id == repo_id)

    result = await db.execute(query.order_by(Review.generated_at.desc()))
    reviews = result.scalars().all()
    return [
        {
            "id": r.id,
            "review_id": r.review_id,
            "repo_id": r.repo_id,
            "pr_id": r.pr_id,
            "summary": r.summary,
            "overall_severity": r.overall_severity,
            "total_issues": r.total_issues,
            "generated_at": r.generated_at.isoformat() if r.generated_at else None,
        }
        for r in reviews
    ]


@router.post("/generate", response_model=ClaudeReviewResult)
async def generate_review_endpoint(
    request: Request,
    findings: List[Dict[str, Any]],
    pr_id: str,
    repo_id: str,
    system_prompt: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Generate an AI-powered code review from findings."""

    review_result = await generate_ai_review(
        findings=findings,
        pr_id=pr_id,
        repo_id=repo_id,
        system_prompt=system_prompt,
    )

    return review_result


@router.get("/health", response_model=dict)
async def ai_health_check():
    """Check if the AI review service is operational."""

    client = get_claude_client_safe()

    if client is None:
        return {
            "status": "configured_missing",
            "message": "CLAUDE_API_KEY not set. Set the environment variable to enable AI reviews.",
            "model": None,
            "api_key_configured": False,
        }

    return {
        "status": "healthy",
        "message": "AI review service is configured and ready",
        "model": client.model,
        "api_key_configured": True,
    }


@router.post("/batch", response_model=List[ClaudeReviewResult])
async def batch_generate_reviews(
    requests: List[dict],
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Batch generate AI reviews for multiple pull requests."""

    client = get_claude_client_safe()
    results = []

    for req in requests:
        findings = req.get("findings", [])
        pr_id = req.get("pr_id", "")
        repo_id = req.get("repo_id", "")

        review_result = await generate_ai_review(
            findings=findings,
            pr_id=pr_id,
            repo_id=repo_id,
        )
        results.append(review_result)

    return results


@router.get("/{review_id}", response_model=dict)
async def get_review(
    review_id: str,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get a single stored review."""

    result = await db.execute(
        select(Review).filter(Review.review_id == review_id)
    )
    review = result.scalar_one_or_none()

    if not review:
        raise HTTPException(status_code=404, detail="Review not found")

    return {
        "id": review.id,
        "review_id": review.review_id,
        "repo_id": review.repo_id,
        "pr_id": review.pr_id,
        "summary": review.summary,
        "overall_severity": review.overall_severity,
        "total_issues": review.total_issues,
        "review_data": review.review_data,
        "generated_at": review.generated_at.isoformat() if review.generated_at else None,
    }
