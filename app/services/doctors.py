"""Doctor search across approved hospitals, with computed ratings and geo."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.geo import haversine_km
from app.models import Doctor, Hospital, HospitalStatus, Rating
from app.services.triage import normalize_city, normalize_specialization


@dataclass
class DoctorHit:
    doctor: Doctor
    hospital: Hospital
    avg_rating: float | None
    ratings_count: int


def _base_query() -> Select:
    """Doctors of approved hospitals with rating aggregates (computed, not stored)."""
    return (
        select(
            Doctor,
            Hospital,
            func.avg(Rating.score).label("avg_rating"),
            func.count(Rating.id).label("ratings_count"),
        )
        .join(Hospital, Doctor.hospital_id == Hospital.id)
        .outerjoin(Rating, Rating.doctor_id == Doctor.id)
        .where(Hospital.status == HospitalStatus.approved)
        .group_by(Doctor.id, Hospital.id)
    )


async def search_doctors(
    db: AsyncSession,
    *,
    specialization: str | None = None,
    city: str | None = None,
    hospital_id: int | None = None,
    min_rating: float | None = None,
) -> list[DoctorHit]:
    """Search bookable doctors; sorted by average rating (rated first), then name."""
    specialization = normalize_specialization(specialization)
    city = normalize_city(city)
    stmt = _base_query()
    if specialization:
        stmt = stmt.where(func.lower(Doctor.specialization).contains(specialization.strip().lower()))
    if city:
        stmt = stmt.where(func.lower(Hospital.city) == city.strip().lower())
    if hospital_id is not None:
        stmt = stmt.where(Hospital.id == hospital_id)
    if min_rating is not None:
        stmt = stmt.having(func.avg(Rating.score) >= min_rating)

    rows = (await db.execute(stmt)).all()
    hits = [
        DoctorHit(doctor=r[0], hospital=r[1],
                  avg_rating=round(float(r[2]), 2) if r[2] is not None else None,
                  ratings_count=r[3])
        for r in rows
    ]
    hits.sort(key=lambda h: (-(h.avg_rating or 0.0), h.doctor.full_name))
    return hits


async def nearest_hospitals(
    db: AsyncSession,
    *,
    latitude: float,
    longitude: float,
    specialization: str | None = None,
    limit: int = 10,
) -> list[tuple[Hospital, float]]:
    """Approved hospitals sorted by haversine distance from a point."""
    specialization = normalize_specialization(specialization)
    stmt = select(Hospital).where(Hospital.status == HospitalStatus.approved)
    if specialization:
        stmt = stmt.join(Doctor, Doctor.hospital_id == Hospital.id).where(
            func.lower(Doctor.specialization).contains(specialization.strip().lower())
        ).distinct()
    hospitals = (await db.scalars(stmt)).all()
    with_distance = [
        (h, round(haversine_km(latitude, longitude, h.latitude, h.longitude), 2))
        for h in hospitals
    ]
    with_distance.sort(key=lambda pair: pair[1])
    return with_distance[:limit]
