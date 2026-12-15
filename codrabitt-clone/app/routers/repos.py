from fastapi import APIRouter, Depends, HTTPException
from typing import Optional, List
from sqlalchemy import select
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import Repo

router = APIRouter(prefix="/api/v1", tags=["repos"])


@router.get("/repo-config", response_model=dict)
async def get_repo_config(
    repo_id: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get repository configuration."""

    query = select(Repo)
    if repo_id:
        query = query.filter(Repo.repo_id == repo_id)
    else:
        # Return first repo if no repo_id specified
        query = query.limit(1)

    result = (await db.execute(query)).scalar_one_or_none()

    if not result:
        # Return default config
        return {
            "id": None,
            "repo_id": repo_id or "default",
            "default_severity": "medium",
            "auto_triage": False,
            "created_at": None,
            "updated_at": None,
        }

    return {
        "id": result.id,
        "repo_id": result.repo_id,
        "default_severity": result.default_severity,
        "auto_triage": result.auto_triage,
        "created_at": result.created_at.isoformat() if result.created_at else None,
        "updated_at": result.updated_at.isoformat() if result.updated_at else None,
    }


@router.patch("/repo-config", response_model=dict)
async def update_repo_config(
    config_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Update repository configuration."""
    repo_id = config_data.get("repo_id")
    default_severity = config_data.get("default_severity")
    auto_triage = config_data.get("auto_triage")

    if not repo_id:
        raise HTTPException(status_code=400, detail="Missing: repo_id")

    # Try to update existing
    result = await db.execute(
        select(Repo).filter(Repo.repo_id == repo_id)
    )
    config = result.scalar_one_or_none()

    if config:
        if default_severity is not None:
            config.default_severity = default_severity
        if auto_triage is not None:
            config.auto_triage = auto_triage
        config.updated_at = datetime.now(timezone.utc)
    else:
        # Create new
        config = Repo(
            repo_id=repo_id,
            default_severity=default_severity or "medium",
            auto_triage=auto_triage if auto_triage is not None else False,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(config)

    await db.commit()
    await db.refresh(config)

    return {
        "id": config.id,
        "repo_id": config.repo_id,
        "default_severity": config.default_severity,
        "auto_triage": config.auto_triage,
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        "message": "Repo config updated",
    }


@router.get("/repos", response_model=List[dict])
async def list_repos(
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """List all repositories."""

    result = await db.execute(select(Repo).order_by(Repo.created_at.desc()))
    repos = result.scalars().all()
    return [
        {
            "id": r.id,
            "repo_id": r.repo_id,
            "name": r.name,
            "description": r.description,
            "default_severity": r.default_severity,
            "auto_triage": r.auto_triage,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in repos
    ]


@router.post("/repos", response_model=dict)
async def create_repo(
    repo_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Create a new repository configuration."""

    repo_id = repo_data.get("repo_id")
    if not repo_id:
        raise HTTPException(status_code=400, detail="Missing: repo_id")

    # Check if repo already exists
    result = await db.execute(
        select(Repo).filter(Repo.repo_id == repo_id)
    )
    existing = result.scalar_one_or_none()

    if existing:
        raise HTTPException(status_code=409, detail="Repository already exists")

    repo = Repo(
        repo_id=repo_id,
        name=repo_data.get("name"),
        description=repo_data.get("description"),
        default_severity=repo_data.get("default_severity", "medium"),
        auto_triage=repo_data.get("auto_triage", False),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    db.add(repo)
    await db.commit()
    await db.refresh(repo)

    return {
        "id": repo.id,
        "repo_id": repo.repo_id,
        "name": repo.name,
        "description": repo.description,
        "default_severity": repo.default_severity,
        "auto_triage": repo.auto_triage,
        "created_at": repo.created_at.isoformat() if repo.created_at else None,
        "updated_at": repo.updated_at.isoformat() if repo.updated_at else None,
        "message": "Repository created",
    }
