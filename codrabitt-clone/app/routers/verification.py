from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from typing import List, Optional
from sqlalchemy import select, update
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import VerificationRun, TriageItem

router = APIRouter(prefix="/api/v1/verify/runs", tags=["verification"])


@router.get("", response_model=List[dict])
async def list_verification_runs(
    repo_id: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """List verification runs."""
    query = select(VerificationRun)
    if repo_id:
        query = query.filter(VerificationRun.repo_id == repo_id)

    runs = (await db.execute(query.order_by(VerificationRun.started_at.desc()))).scalars().all()
    return [
        {
            "id": r.id,
            "run_id": r.run_id,
            "pr_id": r.pr_id,
            "repo_id": r.repo_id,
            "status": r.status,
            "passed_count": r.passed_count,
            "failed_count": r.failed_count,
            "scenario_count": r.scenario_count,
            "evidence": r.evidence or [],
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in runs
    ]


@router.post("", response_model=dict)
async def start_verification_run(
    run_data: dict,
    background_tasks: BackgroundTasks,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Start a new verification run."""
    run_id = run_data.get("run_id")
    pr_id = run_data.get("pr_id")
    repo_id = run_data.get("repo_id")

    if not all([run_id, pr_id, repo_id]):
        raise HTTPException(status_code=400, detail="Missing: run_id, pr_id, repo_id")

    # Check if run already exists
    result = await db.execute(
        select(VerificationRun).filter(VerificationRun.run_id == run_id)
    )
    existing = result.scalar_one_or_none()

    if existing:
        raise HTTPException(status_code=409, detail="Verification run already exists")

    run = VerificationRun(
        run_id=run_id,
        pr_id=pr_id,
        repo_id=repo_id,
        status="started",
        passed_count=0,
        failed_count=0,
        scenario_count=run_data.get("scenario_count", 0),
    )

    db.add(run)
    await db.commit()
    await db.refresh(run)

    # TODO: In a real system, this would trigger actual analysis
    # For now, we just create the run record

    return {
        "id": run.id,
        "run_id": run.run_id,
        "pr_id": run.pr_id,
        "repo_id": run.repo_id,
        "status": run.status,
        "passed_count": run.passed_count,
        "failed_count": run.failed_count,
        "scenario_count": run.scenario_count,
        "evidence": run.evidence or [],
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "message": "Verification run started",
    }


@router.get("/{run_id}", response_model=dict)
async def get_verification_run(
    run_id: str,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get verification run status."""

    result = await db.execute(
        select(VerificationRun).filter(VerificationRun.run_id == run_id)
    )
    run = result.scalar_one_or_none()

    if not run:
        raise HTTPException(status_code=404, detail="Verification run not found")

    return {
        "id": run.id,
        "run_id": run.run_id,
        "pr_id": run.pr_id,
        "repo_id": run.repo_id,
        "status": run.status,
        "passed_count": run.passed_count,
        "failed_count": run.failed_count,
        "scenario_count": run.scenario_count,
        "evidence": run.evidence or [],
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


@router.post("/{run_id}/finish", response_model=dict)
async def finish_verification_run(
    run_id: str,
    finish_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Finish a verification run."""

    result = await db.execute(
        select(VerificationRun).filter(VerificationRun.run_id == run_id)
    )
    run = result.scalar_one_or_none()

    if not run:
        raise HTTPException(status_code=404, detail="Verification run not found")

    # Update status
    status = finish_data.get("status", "passed")
    passed_count = finish_data.get("passed_count", 0)
    failed_count = finish_data.get("failed_count", 0)
    scenario_count = finish_data.get("scenario_count", run.scenario_count)
    evidence = finish_data.get("evidence", run.evidence or [])

    run.status = status
    run.passed_count = passed_count
    run.failed_count = failed_count
    run.scenario_count = scenario_count
    run.evidence = evidence
    run.finished_at = datetime.now(timezone.utc)

    # Update triage items based on status
    if status == "passed":
        # Mark triage items as approved
        result = await db.execute(
            select(TriageItem).filter(TriageItem.pr_id == run.pr_id)
        )
        triage_items = result.scalars().all()
        for item in triage_items:
            item.column = "approved"
            item.resolved_at = datetime.now(timezone.utc)

    elif status == "failed":
        # Mark triage items as in review
        result = await db.execute(
            select(TriageItem).filter(TriageItem.pr_id == run.pr_id)
        )
        triage_items = result.scalars().all()
        for item in triage_items:
            item.column = "in_review"
            item.resolved_at = datetime.now(timezone.utc)

    elif status == "error":
        # Mark triage as safe to close
        result = await db.execute(
            select(TriageItem).filter(TriageItem.pr_id == run.pr_id)
        )
        triage_items = result.scalars().all()
        for item in triage_items:
            item.column = "safe_to_close"
            item.resolved_at = datetime.now(timezone.utc)

    await db.commit()

    return {
        "id": run.id,
        "run_id": run.run_id,
        "pr_id": run.pr_id,
        "repo_id": run.repo_id,
        "status": run.status,
        "passed_count": run.passed_count,
        "failed_count": run.failed_count,
        "scenario_count": run.scenario_count,
        "evidence": run.evidence or [],
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "message": f"Verification run {status}",
    }
