from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Dict, Any

from ..database import get_db
from ..auth import get_auth, validate_api_key, generate_api_key, generate_jwt, validate_jwt
from ..models import APIKey
import os

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login")
async def auth_login(
    request: Request,
    db = Depends(get_db),
):
    """Login with X-API-Key, returns JWT token."""
    api_key = request.headers.get("X-API-Key")
    if not api_key:
        raise HTTPException(status_code=400, detail="Missing X-API-Key header")

    # Validate API key
    key_info = await validate_api_key(api_key, db=db)
    if not key_info:
        raise HTTPException(status_code=401, detail="Invalid API key")

    # Generate JWT
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=500, detail="JWT_SECRET not configured")
    expires_in = int(os.getenv("JWT_EXPIRES_IN", "86400"))

    token = generate_jwt(
        sub=key_info.get("key_id", "api-key-user"),
        scopes=key_info.get("scopes", []),
        expires_in=expires_in,
        secret=secret,
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "key_id": key_info.get("key_id"),
    }


@router.post("/refresh")
async def auth_refresh(
    request: Request,
):
    """Refresh a JWT token."""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")

    token = auth_header[7:]
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=500, detail="JWT_SECRET not configured")

    try:
        payload = validate_jwt(token, secret)
    except HTTPException:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    # Generate new JWT with same scopes
    expires_in = int(os.getenv("JWT_EXPIRES_IN", "86400"))
    new_token = generate_jwt(
        sub=payload.get("sub", "user"),
        scopes=payload.get("scopes", []),
        expires_in=expires_in,
        secret=secret,
    )

    return {
        "access_token": new_token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }


@router.get("/api-keys")
async def list_api_keys(
    auth = Depends(get_auth),
    db = Depends(get_db),
):
    """List all API keys (admin only)."""
    # Check if user has admin scope
    payload = auth.payload
    scopes = payload.get("scopes", [])
    if "admin" not in scopes and "write:keys" not in scopes:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    result = await db.execute(select(APIKey).filter(APIKey.is_active == True))
    api_keys = result.scalars().all()

    keys = []
    for api_key in api_keys:
        keys.append({
            "key_id": api_key.key_id,
            "scopes": api_key.scopes.split(",") if api_key.scopes else [],
            "created": api_key.created_at.isoformat() if api_key.created_at else None,
            "key_prefix": api_key.key_value[:8] + "...",
        })

    return {"api_keys": keys}


@router.post("/api-keys")
async def create_api_key(
    key_data: dict,
    auth = Depends(get_auth),
    db = Depends(get_db),
):
    """Create a new API key (admin only)."""
    payload = auth.payload
    scopes = payload.get("scopes", [])
    if "admin" not in scopes and "write:keys" not in scopes:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    key_id = key_data.get("key_id")
    key_scopes = key_data.get("scopes", ["read:findings"])

    if not key_id:
        raise HTTPException(status_code=400, detail="Missing: key_id")

    # Check if key_id already exists
    result = await db.execute(select(APIKey).filter(APIKey.key_id == key_id))
    existing = result.scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail=f"API key with key_id '{key_id}' already exists")

    key_value = await generate_api_key(key_id, key_scopes, db=db)

    return {
        "key_id": key_id,
        "key_value": key_value,
        "scopes": key_scopes,
        "message": "API key created. Save the key value - it won't be shown again.",
    }


@router.delete("/api-keys/{key_id}")
async def delete_api_key(
    key_id: str,
    auth = Depends(get_auth),
    db = Depends(get_db),
):
    """Delete an API key (admin only)."""
    payload = auth.payload
    scopes = payload.get("scopes", [])
    if "admin" not in scopes and "write:keys" not in scopes:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    result = await db.execute(select(APIKey).filter(APIKey.key_id == key_id))
    api_key = result.scalar_one_or_none()

    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")

    db.delete(api_key)
    await db.commit()

    return {"detail": f"API key {key_id} deleted"}
