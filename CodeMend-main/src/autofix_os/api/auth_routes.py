"""Auth endpoints: login and signup.

These are the public entry points that turn email/password credentials into a
self-contained signed bearer token plus a user record shaped like the
AuthUser/TokenResponse interfaces in ``web/lib/api.ts``.

The token is a manual HS256 JWT built only from the standard library
(``hmac``, ``hashlib``, ``base64``, ``json``) so no extra dependency is
required. ``get_current_user`` in ``auth/auth.py`` recognises it as a valid
bearer credential, so a client that stores ``access_token`` and sends it as
``Authorization: Bearer <token>`` is authenticated on protected endpoints.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from autofix_os.auth.token import make_token
from autofix_os.db import get_session
from autofix_os.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])

_PBKDF2_ITERATIONS = 100_000


class LoginRequest(BaseModel):
    email: str
    password: str


class SignupRequest(BaseModel):
    name: str
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, str | None]


# ---------------------------------------------------------------------------
# Password hashing (stdlib only, no bcrypt/passlib dependency)
# ---------------------------------------------------------------------------


def _hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return (
        "pbkdf2_sha256$"
        f"{_PBKDF2_ITERATIONS}$"
        f"{base64.b64encode(salt).decode('ascii')}$"
        f"{base64.b64encode(digest).decode('ascii')}"
    )


def _verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_b64, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    try:
        expected = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            base64.b64decode(salt_b64),
            int(iterations),
        )
    except Exception:
        return False
    return hmac.compare_digest(expected, base64.b64decode(digest_b64))


# ---------------------------------------------------------------------------
# Self-contained signed bearer token (manual HS256 JWT)
# ---------------------------------------------------------------------------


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


def _make_token(user: User) -> str:
    now = int(time.time())
    exp = now + _TOKEN_TTL_SECONDS
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url(
        json.dumps(
            {
                "sub": user.id,
                "email": user.email,
                "name": user.display_name,
                "iat": now,
                "exp": exp,
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("utf-8")
    signature = _b64url(hmac.new(_token_secret().encode("utf-8"), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


def _verify_token(token: str) -> dict[str, Any] | None:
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
    expected_sig = _b64url(hmac.new(_token_secret().encode("utf-8"), signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(expected_sig, parts[2]):
        return None
    return payload


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, db: Session = Depends(get_session)) -> TokenResponse:
    user = db.query(User).filter(User.email == req.email).first()
    if user is None or not user.password_hash or not _verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid email or password")
    token = _make_token(user)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user={"id": user.id, "email": user.email or "", "name": user.display_name},
    )


@router.post("/signup", response_model=TokenResponse)
def signup(req: SignupRequest, db: Session = Depends(get_session)) -> TokenResponse:
    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email already registered")
    user = User(
        id=str(uuid.uuid4()),
        subject=req.email,
        email=req.email,
        display_name=req.name,
        password_hash=_hash_password(req.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = _make_token(user)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user={"id": user.id, "email": user.email or "", "name": user.display_name},
    )
