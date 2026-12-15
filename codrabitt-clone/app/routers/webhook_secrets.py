from fastapi import APIRouter, Depends, HTTPException
from typing import Optional, List
from sqlalchemy import select
from datetime import datetime, timezone

from ..database import get_db
from ..auth import get_auth
from ..models import WebhookSecret

router = APIRouter(prefix="/api/v1/webhook-secrets", tags=["webhook-secrets"])


@router.get("", response_model=List[dict])
async def list_webhook_secrets(
    repo_id: Optional[str] = None,
    provider: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """List webhook secrets."""

    query = select(WebhookSecret)
    if repo_id:
        query = query.filter(WebhookSecret.repo_id == repo_id)
    if provider:
        query = query.filter(WebhookSecret.provider == provider)

    secrets = (await db.execute(query.order_by(WebhookSecret.created_at.desc()))).scalars().all()
    return [
        {
            "id": s.id,
            "repo_id": s.repo_id,
            "provider": s.provider,
            "is_active": s.is_active,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            # Never return the actual secret value
            "secret_prefix": s.secret[:8] + "..." if s.secret else "",
        }
        for s in secrets
    ]


@router.post("", response_model=dict)
async def create_webhook_secret(
    secret_data: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Create a webhook secret for a repository."""
    repo_id = secret_data.get("repo_id")
    provider = secret_data.get("provider")
    secret_value = secret_data.get("secret")

    if not repo_id or not provider or not secret_value:
        raise HTTPException(status_code=400, detail="Missing: repo_id, provider, or secret")

    if provider not in ("github", "gitlab"):
        raise HTTPException(status_code=400, detail="Provider must be 'github' or 'gitlab'")

    # Check if already exists
    result = await db.execute(
        select(WebhookSecret).filter(
            WebhookSecret.repo_id == repo_id,
            WebhookSecret.provider == provider,
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        existing.secret = secret_value
        existing.is_active = True
        existing.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(existing)

        return {
            "id": existing.id,
            "repo_id": existing.repo_id,
            "provider": existing.provider,
            "is_active": existing.is_active,
            "message": "Webhook secret updated",
        }

    webhook_secret = WebhookSecret(
        repo_id=repo_id,
        provider=provider,
        secret=secret_value,
        is_active=True,
    )
    db.add(webhook_secret)
    await db.commit()
    await db.refresh(webhook_secret)

    return {
        "id": webhook_secret.id,
        "repo_id": webhook_secret.repo_id,
        "provider": webhook_secret.provider,
        "is_active": webhook_secret.is_active,
        "message": "Webhook secret created",
    }


@router.delete("/{secret_id}", response_model=dict)
async def delete_webhook_secret(
    secret_id: int,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Delete a webhook secret."""

    result = await db.execute(
        select(WebhookSecret).filter(WebhookSecret.id == secret_id)
    )
    secret = result.scalar_one_or_none()

    if not secret:
        raise HTTPException(status_code=404, detail="Webhook secret not found")

    db.delete(secret)
    await db.commit()

    return {"detail": f"Webhook secret {secret_id} deleted"}
