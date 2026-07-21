"""FastAPI dependencies: JWT authentication, RBAC, and pagination."""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.core.security import ACCESS, decode_token
from app.db.session import get_db
from app.models import Hospital, Patient, Role, User

bearer = HTTPBearer(auto_error=False)


async def _user_from_token(token: str | None, db: AsyncSession) -> User | None:
    if not token:
        return None
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        raise errors.unauthorized("Invalid or expired token.")
    if payload.get("type") != ACCESS:
        raise errors.unauthorized("Not an access token.")
    user = await db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise errors.unauthorized("User no longer active.")
    return user


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Require a valid access token; raise 401 otherwise."""
    user = await _user_from_token(creds.credentials if creds else None, db)
    if user is None:
        raise errors.unauthorized("Register or log in to continue.")
    return user


async def get_current_user_optional(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Return the user if a valid token is present, else None (public routes)."""
    return await _user_from_token(creds.credentials if creds else None, db)


def require_role(*roles: Role):
    """Dependency factory enforcing that the caller holds one of ``roles``."""
    allowed = {r.value for r in roles}

    async def _guard(current_user: User = Depends(get_current_user)) -> User:
        role = current_user.role.value if hasattr(current_user.role, "value") else current_user.role
        if role not in allowed:
            raise errors.forbidden(f"Requires role: {', '.join(sorted(allowed))}.")
        return current_user

    return _guard


async def get_current_patient(
    current_user: User = Depends(require_role(Role.patient)),
    db: AsyncSession = Depends(get_db),
) -> Patient:
    patient = await db.scalar(select(Patient).where(Patient.user_id == current_user.id))
    if patient is None:
        raise errors.not_found("Patient profile")
    return patient


async def get_owner_hospital(
    current_user: User = Depends(require_role(Role.hospital_owner)),
    db: AsyncSession = Depends(get_db),
) -> Hospital:
    """Resolve the hospital owned by the current hospital_owner."""
    hospital = await db.scalar(select(Hospital).where(Hospital.owner_user_id == current_user.id))
    if hospital is None:
        raise errors.not_found("Hospital application")
    return hospital


@dataclass
class Pagination:
    page: int
    size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size

    @property
    def limit(self) -> int:
        return self.size


def pagination(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> Pagination:
    return Pagination(page=page, size=size)
