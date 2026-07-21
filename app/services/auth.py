"""Auth service: registration, login, refresh-token rotation, logout."""
from __future__ import annotations

import datetime as dt

import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.core.security import (
    REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import Hospital, Patient, RefreshToken, Role, User
from app.schemas.auth import OwnerRegister, PatientRegister, TokenPair


async def _email_taken(db: AsyncSession, email: str) -> bool:
    return await db.scalar(select(User.id).where(User.email == email)) is not None


async def _hospital_id_for(db: AsyncSession, user: User) -> int | None:
    if user.role != Role.hospital_owner:
        return None
    return await db.scalar(select(Hospital.id).where(Hospital.owner_user_id == user.id))


async def issue_tokens(db: AsyncSession, user: User) -> TokenPair:
    """Create an access token + a stored, rotatable refresh token."""
    hospital_id = await _hospital_id_for(db, user)
    access = create_access_token(user_id=user.id, role=user.role.value, hospital_id=hospital_id)
    refresh, jti, expires_at = create_refresh_token(user_id=user.id)
    db.add(RefreshToken(user_id=user.id, jti=jti, expires_at=expires_at))
    await db.commit()
    return TokenPair(access_token=access, refresh_token=refresh, role=user.role)


async def register_patient(db: AsyncSession, payload: PatientRegister) -> TokenPair:
    if await _email_taken(db, payload.email):
        raise errors.conflict("email_taken", "Email already registered.")
    user = User(
        email=payload.email, password_hash=hash_password(payload.password),
        role=Role.patient, full_name=payload.full_name,
    )
    db.add(user)
    await db.flush()
    db.add(Patient(user_id=user.id, phone=payload.phone, date_of_birth=payload.date_of_birth))
    await db.flush()
    return await issue_tokens(db, user)


async def register_owner(db: AsyncSession, payload: OwnerRegister) -> TokenPair:
    if await _email_taken(db, payload.email):
        raise errors.conflict("email_taken", "Email already registered.")
    user = User(
        email=payload.email, password_hash=hash_password(payload.password),
        role=Role.hospital_owner, full_name=payload.full_name,
    )
    db.add(user)
    await db.flush()
    return await issue_tokens(db, user)


async def authenticate(db: AsyncSession, email: str, password: str) -> User:
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(password, user.password_hash):
        raise errors.unauthorized("Incorrect email or password.")
    if not user.is_active:
        raise errors.forbidden("Account is disabled.")
    return user


async def rotate_refresh(db: AsyncSession, refresh_token: str) -> TokenPair:
    """Validate a refresh token, revoke it, and issue a fresh pair (rotation)."""
    try:
        payload = decode_token(refresh_token)
    except jwt.PyJWTError:
        raise errors.unauthorized("Invalid or expired refresh token.")
    if payload.get("type") != REFRESH:
        raise errors.unauthorized("Not a refresh token.")

    stored = await db.scalar(select(RefreshToken).where(RefreshToken.jti == payload["jti"]))
    if stored is None or stored.revoked:
        raise errors.unauthorized("Refresh token has been revoked. Please log in again.")
    if stored.expires_at < dt.datetime.now(dt.timezone.utc):
        raise errors.unauthorized("Refresh token expired. Please log in again.")

    stored.revoked = True  # rotation: the old token can never be reused
    user = await db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise errors.unauthorized("User no longer active.")
    return await issue_tokens(db, user)


async def logout(db: AsyncSession, refresh_token: str) -> None:
    try:
        payload = decode_token(refresh_token)
    except jwt.PyJWTError:
        return  # nothing to revoke
    stored = await db.scalar(select(RefreshToken).where(RefreshToken.jti == payload.get("jti")))
    if stored and not stored.revoked:
        stored.revoked = True
        await db.commit()
