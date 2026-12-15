"""Self-contained HS256 bearer tokens for login/signup.

Manual JWT using only the standard library (hmac, hashlib, base64, json) so no
extra dependency is required. Tokens issued by POST /auth/login and
POST /auth/signup are validated here and recognised by ``get_current_user``
in ``auth.py``.

The signing secret is resolved from ``AUTOFIX_AUTH_TOKEN_SECRET``, falling back
to ``AUTOFIX_API_KEY``, then a dev-only placeholder. Never use the dev fallback
in production.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

_TOKEN_SECRET_ENV = "AUTOFIX_AUTH_TOKEN_SECRET"
_TOKEN_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days


def _token_secret() -> str:
    return (
        os.getenv(_TOKEN_SECRET_ENV)
        or os.getenv("AUTOFIX_API_KEY")
        or "dev-auth-token-secret-change-me"
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode_b64url(part: str) -> bytes:
    padding = "=" * (-len(part) % 4)
    return base64.urlsafe_b64decode(part + padding)


def make_token(user_id: str, email: str, name: str | None) -> str:
    now = int(time.time())
    exp = now + _TOKEN_TTL_SECONDS
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url(
        json.dumps(
            {"sub": user_id, "email": email, "name": name, "iat": now, "exp": exp},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("utf-8")
    signature = _b64url(
        hmac.new(_token_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()
    )
    return f"{header}.{payload}.{signature}"


def verify_token(token: str) -> dict[str, Any] | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(_decode_b64url(parts[1]).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("exp", 0) < time.time():
        return None
    signing_input = f"{parts[0]}.{parts[1]}".encode("utf-8")
    expected_sig = _b64url(
        hmac.new(_token_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()
    )
    if not hmac.compare_digest(expected_sig, parts[2]):
        return None
    return payload


def user_from_token(token: str) -> dict[str, Any] | None:
    """Validate a login-issued bearer token and return a get_current_user dict."""
    payload = verify_token(token)
    if payload is None:
        return None
    return {
        "subject": str(payload.get("sub", "")),
        "role": "developer",
        "organization_id": None,
        "allowed_repositories": None,
    }
