"""Password hashing (bcrypt) and JWT access/refresh token handling."""
from __future__ import annotations

import datetime as dt
import uuid

import bcrypt
import jwt

from app.core.config import settings

ACCESS = "access"
REFRESH = "refresh"


# --- Passwords ---------------------------------------------------------------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


# --- JWT ---------------------------------------------------------------------
def _encode(payload: dict, expires: dt.timedelta) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {**payload, "iat": now, "exp": now + expires, "jti": uuid.uuid4().hex}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(*, user_id: int, role: str, hospital_id: int | None = None) -> str:
    return _encode(
        {"sub": str(user_id), "role": role, "hospital_id": hospital_id, "type": ACCESS},
        dt.timedelta(minutes=settings.access_token_expire_minutes),
    )


def create_refresh_token(*, user_id: int) -> tuple[str, str, dt.datetime]:
    """Return (token, jti, expires_at) so the jti can be persisted for rotation."""
    now = dt.datetime.now(dt.timezone.utc)
    expires_at = now + dt.timedelta(days=settings.refresh_token_expire_days)
    jti = uuid.uuid4().hex
    token = jwt.encode(
        {"sub": str(user_id), "type": REFRESH, "jti": jti, "iat": now, "exp": expires_at},
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    return token, jti, expires_at


def decode_token(token: str) -> dict:
    """Decode and validate a JWT; raises jwt.PyJWTError on any problem."""
    return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
