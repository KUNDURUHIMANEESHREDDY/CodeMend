from fastapi import APIRouter, Depends, HTTPException
from typing import Optional
from sqlalchemy import select, func
from datetime import datetime, timezone, timedelta

from ..database import get_db
from ..auth import get_auth
from ..models import Finding, VerificationRun, TriageItem, Review

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.get("/overview", response_model=dict)
async def get_analytics_overview(
    repo_id: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get analytics overview for a repository."""

    # Build base filters
    findings_cond = True
    verification_cond = True
    triage_cond = True
    reviews_cond = True

    if repo_id:
        findings_cond = Finding.repo_id == repo_id
        verification_cond = VerificationRun.repo_id == repo_id
        triage_cond = TriageItem.repo_id == repo_id
        reviews_cond = Review.repo_id == repo_id

    # Count findings by severity - use separate queries for SQLite compatibility
    severity_counts_raw = (await db.execute(
        select(Finding.severity, func.count(Finding.id))
        .filter(findings_cond)
        .group_by(Finding.severity)
    )).all()

    # Convert to dict - handle SQLite row format
    severity_counts = {}
    for row in severity_counts_raw:
        if isinstance(row, tuple):
            severity = row[0]
            count = row[1]
        else:
            severity = row.severity
            count = row.count_1 if hasattr(row, 'count_1') else 0
        severity_counts[severity] = count

    # Count verification runs by status
    run_status_raw = (await db.execute(
        select(VerificationRun.status, func.count(VerificationRun.id))
        .filter(verification_cond)
        .group_by(VerificationRun.status)
    )).all()

    run_status_counts = {}
    for row in run_status_raw:
        if isinstance(row, tuple):
            status = row[0]
            count = row[1]
        else:
            status = row.status
            count = row.count_1 if hasattr(row, 'count_1') else 0
        run_status_counts[status] = count

    # Count triage items by column
    triage_column_raw = (await db.execute(
        select(TriageItem.column, func.count(TriageItem.id))
        .filter(triage_cond)
        .group_by(TriageItem.column)
    )).all()

    triage_column_counts = {}
    for row in triage_column_raw:
        if isinstance(row, tuple):
            column = row[0]
            count = row[1]
        else:
            column = row.column
            count = row.count_1 if hasattr(row, 'count_1') else 0
        triage_column_counts[column] = count

    # Count reviews
    review_count = (await db.execute(
        select(func.count(Review.id)).filter(reviews_cond)
    )).scalar()

    return {
        "repo_id": repo_id,
        "findings_by_severity": severity_counts,
        "verification_runs_by_status": run_status_counts,
        "triage_items_by_column": triage_column_counts,
        "total_reviews": review_count if review_count else 0,
    }


@router.get("/trends", response_model=dict)
async def get_analytics_trends(
    repo_id: Optional[str] = None,
    days: int = 30,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get analytics trends for a repository over specified days."""

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # Findings created in last N days
    findings_trend = (await db.execute(
        select(func.count(Finding.id))
        .filter(
            Finding.created_at >= cutoff,
            Finding.repo_id == repo_id if repo_id else True
        )
    )).scalar()

    # Verification runs created in last N days
    runs_trend = (await db.execute(
        select(func.count(VerificationRun.id))
        .filter(
            VerificationRun.started_at >= cutoff,
            VerificationRun.repo_id == repo_id if repo_id else True
        )
    )).scalar()

    # Reviews generated in last N days
    reviews_trend = (await db.execute(
        select(func.count(Review.id))
        .filter(
            Review.generated_at >= cutoff,
            Review.repo_id == repo_id if repo_id else True
        )
    )).scalar()

    return {
        "period_days": days,
        "repo_id": repo_id,
        "findings_created": findings_trend,
        "verification_runs_started": runs_trend,
        "ai_reviews_generated": reviews_trend,
    }
