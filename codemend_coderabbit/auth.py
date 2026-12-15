import time
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, Union
import jwt
from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# =============================================================================
# Auth Error Hierarchy
# =============================================================================


class AuthError(Exception):
    """Base auth error."""
    def __init__(self, message: str, code: str = "auth_error"):
        self.message = message
        self.code = code
        super().__init__(self.message)


class InsufficientScopeError(AuthError):
    """JWT has insufficient scope for the requested endpoint."""
    def __init__(self, required: str, has: str):
        self.required = required
        self.has = has
        super().__init__(
            f"Insufficient scope: required={required}, has={has}",
            code="insufficient_scope"
        )


class KeyExpiredError(AuthError):
    """API key or JWT has expired."""
    def __init__(self, remaining_ms: int):
        self.remaining_ms = remaining_ms
        super().__init__(
            f"Key expired, {remaining_ms}ms remaining",
            code="key_expired"
        )


class RateLimitError(AuthError):
    """Rate limit exceeded."""
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__(
            f"Rate limit exceeded, retry after {retry_after}s",
            code="rate_limit"
        )


# =============================================================================
# Auth Configuration
# =============================================================================


class AuthConfig:
    """Configuration for dual-auth mode."""
    
    def __init__(
        self,
        jwt_secret: str,
        jwt_algorithm: str = "HS256",
        api_key_header: str = "X-API-Key",
        rate_limit_per_minute: int = 60,
        rate_limit_per_hour: int = 1000,
    ):
        self.jwt_secret = jwt_secret
        self.jwt_algorithm = jwt_algorithm
        self.api_key_header = api_key_header
        self.rate_limit_per_minute = rate_limit_per_minute
        self.rate_limit_per_hour = rate_limit_per_hour


# =============================================================================
# JWT Auth
# =============================================================================


def generate_jwt(
    sub: str,
    scopes: list,
    expires_in: int = 86400,  # 24 hours default
    issued_at: Optional[datetime] = None,
) -> str:
    """Generate a Supabase/JWT auth token."""
    now = issued_at or datetime.now(timezone.utc)
    exp = now + timedelta(seconds=expires_in)
    iat = now
    
    payload = {
        "sub": sub,
        "scopes": scopes,
        "iat": int(iat.timestamp()),
        "exp": int(exp.timestamp()),
    }
    
    return jwt.encode(payload, key=None, algorithm="HS256")  # secret handled by caller


def validate_jwt(token: str, secret: str) -> dict:
    """Validate a JWT and return decoded payload. Raises AuthError on failure."""
    try:
        payload = jwt.decode(
            token,
            key=secret,
            algorithms=[jwt.ALGORITHMS[jwt.__dict__.get('algorithm', 'HS256')]] 
            if False else [jwt.ALGORITHMS.HS256],
        )
        # Check required claims
        if "sub" not in payload:
            raise AuthError("JWT missing 'sub' claim", code="invalid_token")
        if "scopes" not in payload:
            raise AuthError("JWT missing 'scopes' claim", code="invalid_token")
        return payload
    except jwt.ExpiredSignatureError:
        raise KeyExpiredError(0)
    except jwt.InvalidTokenError as e:
        raise AuthError(f"Invalid JWT: {str(e)}", code="invalid_token")


def check_scopes(
    payload: dict,
    required_scopes: Union[str, list],
) -> bool:
    """Check if the JWT has the required scopes."""
    payload_scopes = payload.get("scopes", [])
    if isinstance(required_scopes, str):
        required_scopes = [required_scopes]
    
    for req in required_scopes:
        if req not in payload_scopes:
            return False
    return True


# =============================================================================
# API Key Auth
# =============================================================================


class APIKeyManager:
    """Manage API keys for fallback auth."""
    
    def __init__(self, keys: Optional[Dict[str, dict]] = None):
        """
        keys: dict of {key_id: {"key": str, "scopes": list, "created": datetime, "expires": datetime or None}}
        """
        self.keys: Dict[str, dict] = keys or {}
    
    def generate_key(self, scopes: list, expires_in: int = 86400 * 30) -> dict:
        """Generate a new API key with scopes."""
        import secrets
        key_id = secrets.token_hex(16)
        key_value = secrets.token_urlsafe(32)
        
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=expires_in)
        
        self.keys[key_id] = {
            "key": key_value,
            "scopes": scopes,
            "created": now,
            "expires": expires,
        }
        
        return {"key_id": key_id, "key": key_value}
    
    def validate_key(self, key: str) -> Optional[dict]:
        """Validate an API key and return key info. Returns None if invalid/expired."""
        for key_id, key_info in self.keys.items():
            if key_info["key"] == key:
                # Check expiration
                if key_info["expires"] and datetime.now(timezone.utc) > key_info["expires"]:
                    # Remove expired key
                    del self.keys[key_id]
                    return None
                
                return key_info
        return None
    
    def revoke_key(self, key_id: str) -> bool:
        """Revoke an API key."""
        if key_id in self.keys:
            del self.keys[key_id]
            return True
        return False
    
    def check_scope(self, key_info: dict, required_scopes: Union[str, list]) -> bool:
        """Check if API key has required scopes."""
        if isinstance(required_scopes, str):
            required_scopes = [required_scopes]
        return any(req in key_info.get("scopes", []) for req in required_scopes)


# =============================================================================
# Rate Limiting Middleware
# =============================================================================


class RateLimiter:
    """Simple in-memory rate limiter (use Redis in production)."""
    
    def __init__(self):
        self._counters: Dict[str, Dict[str, int]] = {}
    
    def _make_key(self, request: Request, prefix: str) -> str:
        """Create a rate limit key based on client identifier."""
        # Use client host + path as key
        client_id = f"{request.client.host}:{request.url.path}"
        return f"{prefix}:{client_id}"
    
    def check_rate_limit(
        self,
        request: Request,
        per_minute: int,
        per_hour: int,
    ) -> Optional[dict]:
        """
        Check rate limits. Returns dict with status and remaining time if limited,
        or None if within limits.
        
        Returns None if within limits, dict with 'limited': True if exceeded.
        """
        now = time.time()
        minute_key = self._make_key(request, "minute")
        hour_key = self._make_key(request, "hour")
        
        # Initialize counters if needed
        if minute_key not in self._counters:
            self._counters[minute_key] = {"count": 0, "reset_at": now + 60}
        if hour_key not in self._counters:
            self._counters[hour_key] = {"count": 0, "reset_at": now + 3600}
        
        # Check minute reset
        if now > self._counters[minute_key]["reset_at"]:
            self._counters[minute_key] = {"count": 0, "reset_at": now + 60}
        
        # Check hour reset
        if now > self._counters[hour_key]["reset_at"]:
            self._counters[hour_key] = {"count": 0, "reset_at": now + 3600}
        
        # Increment counters
        self._counters[minute_key]["count"] += 1
        self._counters[hour_key]["count"] += 1
        
        # Check minute limit
        if self._counters[minute_key]["count"] > per_minute:
            remaining_ms = int((self._counters[minute_key]["reset_at"] - now) * 1000)
            return {
                "limited": True,
                "retry_after": max(1, int(self._counters[minute_key]["reset_at"] - now)),
                "remaining_ms": remaining_ms,
                "limit": per_minute,
                "type": "per_minute",
            }
        
        # Check hour limit
        if self._counters[hour_key]["count"] > per_hour:
            remaining_ms = int((self._counters[hour_key]["reset_at"] - now) * 1000)
            return {
                "limited": True,
                "retry_after": max(1, int(self._counters[hour_key]["reset_at"] - now)),
                "remaining_ms": remaining_ms,
                "limit": per_hour,
                "type": "per_hour",
            }
        
        return None


# =============================================================================
# Dual-Auth Dependency
# =============================================================================


class DualAuth:
    """Dual-auth: Supabase JWT first, then API key fallback."""
    
    def __init__(self, auth_config: AuthConfig, key_manager: APIKeyManager, rate_limiter: RateLimiter):
        self.auth_config = auth_config
        self.key_manager = key_manager
        self.rate_limiter = rate_limiter
        self.security = HTTPBearer(auto_error=False)
    
    async def __call__(
        self,
        request: Request,
        required_scopes: Union[str, list] = "",
    ) -> dict:
        """
        Perform dual-auth authentication.
        
        Returns dict with:
        - "auth_type": "jwt" or "api_key"
        - "payload": decoded payload or key info
        - "key_id": key identifier (for api_key) or None (for jwt)
        
        Raises HTTPException on auth failure.
        """
        # 1. Try JWT auth first (Supabase token)
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[7:]  # Strip "Bearer "
            try:
                payload = validate_jwt(token, self.auth_config.jwt_secret)
                
                # Check scopes if required
                if required_scopes and not check_scopes(payload, required_scopes):
                    raise InsufficientScopeError(
                        required=str(required_scopes),
                        has=str(payload.get("scopes", []))
                    )
                
                # Check rate limit
                rate_result = self.rate_limiter.check_rate_limit(
                    request,
                    self.auth_config.rate_limit_per_minute,
                    self.auth_config.rate_limit_per_hour,
                )
                if rate_result:
                    raise RateLimitError(rate_result["retry_after"])
                
                return {
                    "auth_type": "jwt",
                    "payload": payload,
                    "key_id": None,
                }
            except (AuthError, RateLimitError) as e:
                # JWT failed, fall through to API key
                pass
        
        # 2. Try API key fallback
        api_key = request.headers.get(self.auth_config.api_key_header)
        if api_key:
            key_info = self.key_manager.validate_key(api_key)
            if key_info is None:
                raise HTTPException(
                    status_code=401,
                    detail="Invalid or expired API key",
                    headers={"WWW-Authenticate": "ApiKey"},
                )
            
            # Check scopes if required
            if required_scopes and not self.key_manager.check_scope(key_info, required_scopes):
                raise InsufficientScopeError(
                    required=str(required_scopes),
                    has=str(key_info.get("scopes", []))
                )
            
            # Check rate limit
            rate_result = self.rate_limiter.check_rate_limit(
                request,
                self.auth_config.rate_limit_per_minute,
                self.auth_config.rate_limit_per_hour,
            )
            if rate_result:
                raise RateLimitError(rate_result["retry_after"])
            
            return {
                "auth_type": "api_key",
                "payload": key_info,
                "key_id": key_info.get("key_id", "unknown"),
            }
        
        # 3. No auth provided
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Use Bearer JWT or X-API-Key header.",
            headers={"WWW-Authenticate": "Bearer"},
        )


# =============================================================================
# FastAPI Dependency Injection
# =============================================================================


def get_dual_auth(
    auth_config: AuthConfig = None,
    key_manager: APIKeyManager = None,
    rate_limiter: RateLimiter = None,
    required_scopes: Union[str, list] = "",
):
    """
    FastAPI dependency for dual-auth.
    
    Usage:
    @app.get("/api/findings")
    async def list_findings(auth: dict = Depends(get_dual_auth(required_scopes=["read:findings"]))):
        ...
    """
    if auth_config is None:
        auth_config = AuthConfig(jwt_secret="change-me-production")
    if key_manager is None:
        key_manager = APIKeyManager()
    if rate_limiter is None:
        rate_limiter = RateLimiter()
    
    return DualAuth(auth_config, key_manager, rate_limiter).__call__


# =============================================================================
# Convenience: Auth helper for SDK users
# =============================================================================


class AuthManager:
    """High-level auth manager for SDK users."""
    
    def __init__(self, config: AuthConfig, key_manager: APIKeyManager):
        self.config = config
        self.key_manager = key_manager
    
    def create_jwt(self, sub: str, scopes: list, expires_in: int = 86400) -> str:
        """Create a JWT for the given subject and scopes."""
        return generate_jwt(sub, scopes, expires_in)
    
    def create_api_key(self, scopes: list, expires_in: int = 86400 * 30) -> dict:
        """Create an API key with the given scopes."""
        return self.key_manager.generate_key(scopes, expires_in)
    
    def authenticate_request(
        self,
        request: Request,
    ) -> dict:
        """Authenticate an incoming request (for SDK internal use)."""
        # This is a convenience wrapper; use get_dual_auth for FastAPI deps
        from .auth import DualAuth, RateLimiter
        dl = RateLimiter()
        da = DualAuth(self.config, self.key_manager, dl)
        return da(request)