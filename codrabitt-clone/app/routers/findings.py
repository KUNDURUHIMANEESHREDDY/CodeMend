from fastapi import APIRouter, Depends, HTTPException
from typing import List, Optional
from sqlalchemy import select
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import Finding

router = APIRouter(prefix="/api/v1/findings", tags=["findings"])


@router.get("", response_model=List[dict])
async def list_findings(
    repo_id: Optional[str] = None,
    severity: Optional[str] = None,
    status: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """List findings with optional filtering."""
    query = select(Finding)

    if repo_id:
        query = query.filter(Finding.repo_id == repo_id)
    if severity:
        query = query.filter(Finding.severity == severity)
    if status:
        query = query.filter(Finding.status == status)

    findings = (await db.execute(query.order_by(Finding.created_at.desc()))).scalars().all()
    return [
        {
            "id": f.id,
            "analysis_run_id": f.analysis_run_id,
            "repo_id": f.repo_id,
            "path": f.path,
            "severity": f.severity,
            "title": f.title,
            "description": f.description,
            "start_line": f.start_line,
            "end_line": f.end_line,
            "commit_sha": f.commit_sha,
            "framework": f.framework,
            "category": f.category,
            "status": f.status,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        }
        for f in findings
    ]


@router.post("", response_model=dict)
async def create_finding(
    finding_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Create a new finding."""
    # Validate required fields
    required = ["analysis_run_id", "repo_id", "title", "severity"]
    for field in required:
        if not finding_data.get(field):
            raise HTTPException(status_code=400, detail=f"Missing required field: {field}")

    finding = Finding(
        analysis_run_id=finding_data["analysis_run_id"],
        repo_id=finding_data["repo_id"],
        path=finding_data.get("path"),
        severity=finding_data["severity"],
        title=finding_data["title"],
        description=finding_data.get("description"),
        start_line=finding_data.get("start_line"),
        end_line=finding_data.get("end_line"),
        commit_sha=finding_data.get("commit_sha"),
        framework=finding_data.get("framework"),
        category=finding_data.get("category"),
        status=finding_data.get("status", "open"),
    )

    db.add(finding)
    await db.commit()
    await db.refresh(finding)

    return {
        "id": finding.id,
        "analysis_run_id": finding.analysis_run_id,
        "repo_id": finding.repo_id,
        "path": finding.path,
        "severity": finding.severity,
        "title": finding.title,
        "description": finding.description,
        "start_line": finding.start_line,
        "end_line": finding.end_line,
        "commit_sha": finding.commit_sha,
        "framework": finding.framework,
        "category": finding.category,
        "status": finding.status,
        "created_at": finding.created_at.isoformat() if finding.created_at else None,
    }


@router.get("/{finding_id}", response_model=dict)
async def get_finding(
    finding_id: int,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get a single finding."""
    result = await db.execute(
        select(Finding).filter(Finding.id == finding_id)
    )
    finding = result.scalar_one_or_none()

    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    return {
        "id": finding.id,
        "analysis_run_id": finding.analysis_run_id,
        "repo_id": finding.repo_id,
        "path": finding.path,
        "severity": finding.severity,
        "title": finding.title,
        "description": finding.description,
        "start_line": finding.start_line,
        "end_line": finding.end_line,
        "commit_sha": finding.commit_sha,
        "framework": finding.framework,
        "category": finding.category,
        "status": finding.status,
        "created_at": finding.created_at.isoformat() if finding.created_at else None,
        "updated_at": finding.updated_at.isoformat() if finding.updated_at else None,
    }


@router.patch("/{finding_id}", response_model=dict)
async def update_finding(
    finding_id: int,
    finding_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Update a finding."""

    result = await db.execute(
        select(Finding).filter(Finding.id == finding_id)
    )
    finding = result.scalar_one_or_none()

    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    # Update allowed fields
    if "severity" in finding_data:
        finding.severity = finding_data["severity"]
    if "title" in finding_data:
        finding.title = finding_data["title"]
    if "description" in finding_data:
        finding.description = finding_data["description"]
    if "status" in finding_data:
        finding.status = finding_data["status"]
    if "path" in finding_data:
        finding.path = finding_data["path"]

    finding.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(finding)

    return {
        "id": finding.id,
        "analysis_run_id": finding.analysis_run_id,
        "repo_id": finding.repo_id,
        "path": finding.path,
        "severity": finding.severity,
        "title": finding.title,
        "description": finding.description,
        "start_line": finding.start_line,
        "end_line": finding.end_line,
        "commit_sha": finding.commit_sha,
        "framework": finding.framework,
        "category": finding.category,
        "status": finding.status,
        "updated_at": finding.updated_at.isoformat() if finding.updated_at else None,
    }


@router.delete("/{finding_id}")
async def delete_finding(
    finding_id: int,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Delete a finding."""

    result = await db.execute(
        select(Finding).filter(Finding.id == finding_id)
    )
    finding = result.scalar_one_or_none()

    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    db.delete(finding)
    await db.commit()

    return {"detail": "Finding deleted"}
