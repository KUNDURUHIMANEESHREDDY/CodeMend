from fastapi import APIRouter, Depends, HTTPException
from typing import Optional, List
from sqlalchemy import select
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import TriageItem

router = APIRouter(prefix="/api/v1/triage", tags=["triage"])


@router.get("", response_model=List[dict])
async def list_triage(
    pr_id: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """List triage items."""

    query = select(TriageItem)
    if pr_id:
        query = query.filter(TriageItem.pr_id == pr_id)

    items = (await db.execute(query.order_by(TriageItem.created_at.desc()))).scalars().all()
    return [
        {
            "id": t.id,
            "triage_item_id": t.triage_item_id,
            "pr_id": t.pr_id,
            "column": t.column,
            "previous_column": t.previous_column,
            "resolved_at": t.resolved_at.isoformat() if t.resolved_at else None,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        }
        for t in items
    ]


@router.patch("", response_model=dict)
async def update_triage(
    triage_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Update triage item column."""
    triage_item_id = triage_data.get("triage_item_id")
    new_column = triage_data.get("column")

    if not triage_item_id or not new_column:
        raise HTTPException(status_code=400, detail="Missing: triage_item_id or column")

    result = await db.execute(
        select(TriageItem).filter(TriageItem.triage_item_id == triage_item_id)
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=404, detail="Triage item not found")

    # Track previous column for notification
    item.previous_column = item.column
    item.column = new_column

    # Mark as resolved if moving to final state
    final_columns = {"approved", "merged", "safe_to_close", "resolved"}
    if new_column in final_columns:
        item.resolved_at = datetime.now(timezone.utc)
    else:
        item.resolved_at = None

    item.updated_at = datetime.now(timezone.utc)

    # Explicit database transaction for triage mutation
    async with db.begin():
        db.add(item)

    await db.refresh(item)

    return {
        "id": item.id,
        "triage_item_id": item.triage_item_id,
        "pr_id": item.pr_id,
        "column": item.column,
        "previous_column": item.previous_column,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        "message": f"Triage item moved to {new_column}",
    }
