"""Authentication routes: register, login, refresh (rotation), logout, me."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.ratelimit import auth_rate_limit
from app.db.session import get_db
from app.models import User
from app.schemas.auth import (
    LoginRequest,
    OwnerRegister,
    PatientRegister,
    RefreshRequest,
    TokenPair,
    UserOut,
)
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(auth_rate_limit)])


@router.post("/register/patient", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register_patient(payload: PatientRegister, db: AsyncSession = Depends(get_db)) -> TokenPair:
    return await auth_service.register_patient(db, payload)


@router.post("/register/hospital", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register_hospital_owner(payload: OwnerRegister, db: AsyncSession = Depends(get_db)) -> TokenPair:
    return await auth_service.register_owner(db, payload)


@router.post("/login", response_model=TokenPair)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> TokenPair:
    user = await auth_service.authenticate(db, payload.email, payload.password)
    return await auth_service.issue_tokens(db, user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(payload: RefreshRequest, db: AsyncSession = Depends(get_db)) -> TokenPair:
    return await auth_service.rotate_refresh(db, payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(payload: RefreshRequest, db: AsyncSession = Depends(get_db)) -> Response:
    await auth_service.logout(db, payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)) -> User:
    return current_user
