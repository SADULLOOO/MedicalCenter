"""Public browse endpoints — no authentication required (spec: unauthenticated
users can browse approved hospitals, doctors, specializations, ratings, geo).
Booking anything requires login (enforced in the patient routes)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.core.deps import Pagination, pagination
from app.core.geo import validate_tj_coordinates
from app.db.session import get_db
from app.models import Doctor, Hospital, HospitalStatus
from app.schemas.common import Page
from app.schemas.hospital import DoctorSearchOut, HospitalOut, NearestHospitalOut
from app.schemas.review import ReviewOut
from app.services.doctors import nearest_hospitals, search_doctors
from app.services.hospitals import hospital_rating
from app.services.reviews import list_reviews

router = APIRouter(prefix="/public", tags=["public"])


@router.get("/hospitals", response_model=Page[HospitalOut])
async def list_hospitals(
    city: str | None = Query(default=None),
    page: Pagination = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> Page[HospitalOut]:
    from app.services.triage import normalize_city

    stmt = select(Hospital).where(Hospital.status == HospitalStatus.approved)
    if city:
        city = normalize_city(city)
        stmt = stmt.where(func.lower(Hospital.city) == city.strip().lower())
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.scalars(stmt.order_by(Hospital.name).offset(page.offset).limit(page.limit))).all()
    return Page.build([HospitalOut.model_validate(h) for h in rows], total, page.page, page.size)


@router.get("/hospitals/nearest", response_model=list[NearestHospitalOut])
async def nearest(
    latitude: float = Query(...),
    longitude: float = Query(...),
    specialization: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> list[NearestHospitalOut]:
    """Approved hospitals sorted by distance (haversine). Tajikistan only."""
    validate_tj_coordinates(latitude, longitude)
    results = await nearest_hospitals(
        db, latitude=latitude, longitude=longitude, specialization=specialization
    )
    return [
        NearestHospitalOut(**HospitalOut.model_validate(h).model_dump(), distance_km=km)
        for h, km in results
    ]


@router.get("/hospitals/{hospital_id}", response_model=HospitalOut)
async def hospital_detail(hospital_id: int, db: AsyncSession = Depends(get_db)) -> HospitalOut:
    """One approved hospital (public profile page)."""
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None or hospital.status != HospitalStatus.approved:
        raise errors.not_found("Hospital")
    return HospitalOut.model_validate(hospital)


@router.get("/hospitals/{hospital_id}/rating")
async def hospital_rating_public(hospital_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    return await hospital_rating(db, hospital_id)


@router.get("/doctors", response_model=list[DoctorSearchOut])
async def doctors(
    specialization: str | None = Query(default=None),
    city: str | None = Query(default=None),
    hospital_id: int | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=1, le=5),
    db: AsyncSession = Depends(get_db),
) -> list[DoctorSearchOut]:
    """Doctors of approved hospitals, sorted by rating."""
    hits = await search_doctors(
        db, specialization=specialization, city=city,
        hospital_id=hospital_id, min_rating=min_rating,
    )
    return [
        DoctorSearchOut(
            id=h.doctor.id, full_name=h.doctor.full_name,
            specialization=h.doctor.specialization, room=h.doctor.room,
            hospital_id=h.hospital.id, department_id=h.doctor.department_id,
            hospital_name=h.hospital.name, hospital_city=h.hospital.city,
            hospital_address=h.hospital.address,
            avg_rating=h.avg_rating, ratings_count=h.ratings_count,
        )
        for h in hits
    ]


@router.get("/doctors/{doctor_id}/reviews", response_model=Page[ReviewOut])
async def doctor_reviews(
    doctor_id: int,
    min_score: int | None = Query(default=None, ge=1, le=5),
    has_comment: bool = Query(default=False),
    sort: str = Query(default="recent", pattern="^(recent|oldest|score_desc|score_asc)$"),
    page: Pagination = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> Page[ReviewOut]:
    reviews, total = await list_reviews(
        db, doctor_id=doctor_id, min_score=min_score, has_comment=has_comment,
        sort=sort, offset=page.offset, limit=page.limit,
    )
    return Page.build([ReviewOut(**r) for r in reviews], total, page.page, page.size)


@router.get("/hospitals/{hospital_id}/reviews", response_model=Page[ReviewOut])
async def hospital_reviews(
    hospital_id: int,
    min_score: int | None = Query(default=None, ge=1, le=5),
    has_comment: bool = Query(default=False),
    sort: str = Query(default="recent", pattern="^(recent|oldest|score_desc|score_asc)$"),
    page: Pagination = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> Page[ReviewOut]:
    reviews, total = await list_reviews(
        db, hospital_id=hospital_id, min_score=min_score, has_comment=has_comment,
        sort=sort, offset=page.offset, limit=page.limit,
    )
    return Page.build([ReviewOut(**r) for r in reviews], total, page.page, page.size)


@router.get("/specializations", response_model=list[str])
async def specializations(db: AsyncSession = Depends(get_db)) -> list[str]:
    rows = (
        await db.scalars(
            select(Doctor.specialization)
            .join(Hospital, Doctor.hospital_id == Hospital.id)
            .where(Hospital.status == HospitalStatus.approved)
            .distinct()
            .order_by(Doctor.specialization)
        )
    ).all()
    return list(rows)
