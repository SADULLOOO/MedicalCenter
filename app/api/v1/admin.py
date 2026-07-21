"""Admin routes: hospital application review, suspension, stats, audit log.

Admin does NOT manage doctor schedules — that's the owner's job (separation
of duties)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Pagination, pagination, require_role
from app.db.session import get_db
from app.models import (
    Appointment,
    AuditLog,
    Doctor,
    Hospital,
    HospitalDocument,
    HospitalStatus,
    Patient,
    Role,
    User,
)
from app.schemas.common import Page
from app.schemas.hospital import DocumentOut, HospitalDecision, HospitalOwnerOut, SuspendRequest
from app.services import hospitals as hospital_service
from app.services.analytics import platform_analytics

router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(require_role(Role.admin))]
)


# --- Hospital applications ----------------------------------------------------
@router.get("/hospitals", response_model=Page[HospitalOwnerOut])
async def hospitals(
    status_filter: HospitalStatus | None = Query(default=None, alias="status"),
    page: Pagination = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> Page[HospitalOwnerOut]:
    stmt = select(Hospital)
    if status_filter is not None:
        stmt = stmt.where(Hospital.status == status_filter)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        await db.scalars(stmt.order_by(Hospital.created_at.desc()).offset(page.offset).limit(page.limit))
    ).all()
    return Page.build([HospitalOwnerOut.model_validate(h) for h in rows], total, page.page, page.size)


@router.get("/hospitals/{hospital_id}/documents", response_model=list[DocumentOut])
async def hospital_documents(hospital_id: int, db: AsyncSession = Depends(get_db)) -> list[DocumentOut]:
    rows = (
        await db.scalars(select(HospitalDocument).where(HospitalDocument.hospital_id == hospital_id))
    ).all()
    return list(rows)


@router.post("/hospitals/{hospital_id}/decision", response_model=HospitalOwnerOut)
async def decide(
    hospital_id: int,
    payload: HospitalDecision,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
) -> HospitalOwnerOut:
    return await hospital_service.decide_application(
        db, hospital_id=hospital_id, admin=admin,
        approve=payload.approve, reason=payload.reason,
    )


@router.post("/hospitals/{hospital_id}/suspend", response_model=HospitalOwnerOut)
async def suspend(
    hospital_id: int,
    payload: SuspendRequest,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
) -> HospitalOwnerOut:
    return await hospital_service.suspend_hospital(
        db, hospital_id=hospital_id, admin=admin, reason=payload.reason
    )


@router.post("/hospitals/{hospital_id}/reinstate", response_model=HospitalOwnerOut)
async def reinstate(
    hospital_id: int,
    admin: User = Depends(require_role(Role.admin)),
    db: AsyncSession = Depends(get_db),
) -> HospitalOwnerOut:
    return await hospital_service.reinstate_hospital(db, hospital_id=hospital_id, admin=admin)


# --- Platform stats & audit ---------------------------------------------------
@router.get("/stats")
async def stats(db: AsyncSession = Depends(get_db)) -> dict:
    async def count(model, *where) -> int:
        stmt = select(func.count()).select_from(model)
        for w in where:
            stmt = stmt.where(w)
        return await db.scalar(stmt) or 0

    return {
        "hospitals": {
            s.value: await count(Hospital, Hospital.status == s) for s in HospitalStatus
        },
        "doctors": await count(Doctor),
        "patients": await count(Patient),
        "appointments": await count(Appointment),
        "users": await count(User),
    }


@router.get("/analytics")
async def analytics(db: AsyncSession = Depends(get_db)) -> dict:
    """Platform-wide KPIs, time series and top lists for the admin dashboard."""
    return await platform_analytics(db)


@router.get("/audit", response_model=None)
async def audit(
    action: str | None = Query(default=None),
    page: Pagination = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> dict:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.contains(action))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        await db.scalars(stmt.order_by(AuditLog.id.desc()).offset(page.offset).limit(page.limit))
    ).all()
    return {
        "items": [
            {
                "id": r.id, "actor_user_id": r.actor_user_id, "action": r.action,
                "entity": r.entity, "entity_id": r.entity_id,
                "payload": r.payload_json, "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": total, "page": page.page, "size": page.size,
    }
