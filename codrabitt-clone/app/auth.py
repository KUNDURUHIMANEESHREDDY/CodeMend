import jwt
import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select

from .database import AsyncSessionLocal
from .models import TriageItem, Finding, VerificationRun, APIKey


# =============================================================================
# JWT Authentication
# =============================================================================


def generate_jwt(
    sub: str,
    scopes: list,
    expires_in: int = 86400,
    issued_at: Optional[datetime] = None,
    secret: Optional[str] = None,
) -> str:
    """Generate a JWT token."""
    jwt_secret = secret or os.getenv("JWT_SECRET")
    if not jwt_secret:
        raise ValueError("JWT_SECRET is required to sign tokens")

    now = issued_at or datetime.now(timezone.utc)
    exp = now + timedelta(seconds=expires_in)
    iat = now

    payload = {
        "sub": sub,
        "scopes": scopes,
        "iat": int(iat.timestamp()),
        "exp": int(exp.timestamp()),
    }

    return jwt.encode(payload, key=jwt_secret, algorithm="HS256")


def validate_jwt(token: str, secret: str) -> dict:
    """Validate a JWT and return decoded payload."""
    try:
        payload = jwt.decode(token, key=secret, algorithms=["HS256"])
        if "sub" not in payload:
            raise HTTPException(status_code=401, detail="Invalid JWT: missing 'sub' claim")
        if "scopes" not in payload:
            raise HTTPException(status_code=401, detail="Invalid JWT: missing 'scopes' claim")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="JWT expired")
    except jwt.InvalidTokenError as e:
        raise HTTPException(status_code=401, detail=f"Invalid JWT: {str(e)}")


def check_scopes(payload: dict, required_scopes: list) -> bool:
    """Check if JWT has required scopes."""
    payload_scopes = payload.get("scopes", [])
    if not isinstance(required_scopes, list):
        required_scopes = [required_scopes]
    return all(req in payload_scopes for req in required_scopes)


# =============================================================================
# API Key Authentication
# =============================================================================


async def generate_api_key(key_id: str, scopes: list, db=None) -> str:
    """Generate an API key value and store it in the database."""
    import secrets
    key_value = secrets.token_urlsafe(32)

    api_key = APIKey(
        key_id=key_id,
        key_value=key_value,
        scopes=",".join(scopes),
    )

    if db is None:
        async with AsyncSessionLocal() as db:
            db.add(api_key)
            await db.commit()
            await db.refresh(api_key)
    else:
        db.add(api_key)
        await db.commit()
        await db.refresh(api_key)

    return key_value


async def validate_api_key(key: str, db=None) -> Optional[dict]:
    """Validate an API key. Returns key info or None."""
    if db is None:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(APIKey).filter(
                    APIKey.key_value == key,
                    APIKey.is_active == True,
                )
            )
            api_key = result.scalar_one_or_none()
            if not api_key:
                return None
            if api_key.expires_at and datetime.now(timezone.utc) > api_key.expires_at:
                return None
            return {
                "key_id": api_key.key_id,
                "scopes": api_key.scopes.split(",") if api_key.scopes else [],
                "created": api_key.created_at,
            }
    else:
        result = await db.execute(
            select(APIKey).filter(
                APIKey.key_value == key,
                APIKey.is_active == True,
            )
        )
        api_key = result.scalar_one_or_none()
        if not api_key:
            return None
        if api_key.expires_at and datetime.now(timezone.utc) > api_key.expires_at:
            return None
        return {
            "key_id": api_key.key_id,
            "scopes": api_key.scopes.split(",") if api_key.scopes else [],
            "created": api_key.created_at,
        }


# =============================================================================
# Auth Dependency
# =============================================================================


class AuthResult:
    """Result of authentication."""

    def __init__(
        self,
        auth_type: str,
        payload: dict,
        key_id: Optional[str] = None,
    ):
        self.auth_type = auth_type  # "jwt" or "api_key"
        self.payload = payload
        self.key_id = key_id


async def get_auth(
    request: Request,
) -> AuthResult:
    """
    Dual-auth: Try JWT first, then API key fallback.
    
    Returns AuthResult with auth type and payload.
    """
    # 1. Try JWT auth first
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:]
        jwt_secret = os.getenv("JWT_SECRET")
        if not jwt_secret:
            raise HTTPException(status_code=500, detail="JWT_SECRET not configured")
        try:
            payload = validate_jwt(token, jwt_secret)
            # Check scopes from payload
            required_scopes = payload.get("scopes", [])
            return AuthResult(auth_type="jwt", payload=payload)
        except HTTPException:
            pass  # JWT failed, fall through to API key

    # 2. Try API key fallback
    api_key = request.headers.get("X-API-Key")
    if api_key:
        key_info = await validate_api_key(api_key)
        if key_info:
            return AuthResult(
                auth_type="api_key",
                payload=key_info,
                key_id=key_info.get("key_id"),
            )

    # 3. No valid auth
    raise HTTPException(
        status_code=401,
        detail="Authentication required. Use Bearer JWT or X-API-Key header.",
    )


# =============================================================================
# Database Dependency (async)
# =============================================================================


async def get_db():
    """FastAPI async dependency for database session."""
    async with AsyncSessionLocal() as db:
        yield db
