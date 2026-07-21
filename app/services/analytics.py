"""Analytics: hospital-owner dashboard stats and platform-wide admin KPIs.

All figures are computed on the fly from the operational tables — nothing is
denormalized or stored, so numbers are always consistent with the data.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Appointment,
    AppointmentStatus,
    Doctor,
    Hospital,
    HospitalStatus,
    Patient,
    Rating,
    Role,
    User,
)


async def _status_counts(db: AsyncSession, *where) -> dict[str, int]:
    stmt = select(Appointment.status, func.count()).group_by(Appointment.status)
    for w in where:
        stmt = stmt.where(w)
    rows = (await db.execute(stmt)).all()
    counts = {s.value: 0 for s in AppointmentStatus}
    for status, n in rows:
        counts[status.value if hasattr(status, "value") else status] = n
    return counts


def _completion_rate(counts: dict[str, int]) -> float | None:
    done = counts.get("completed", 0)
    attended_or_missed = done + counts.get("no_show", 0)
    return round(done / attended_or_missed, 3) if attended_or_missed else None


async def _per_day(db: AsyncSession, column, *where, days: int = 30) -> list[dict]:
    """Counts per calendar day over the last `days`, zero-filled."""
    since = dt.date.today() - dt.timedelta(days=days - 1)
    day = cast(column, Date).label("day")
    stmt = select(day, func.count()).where(cast(column, Date) >= since).group_by(day)
    for w in where:
        stmt = stmt.where(w)
    found = {d: n for d, n in (await db.execute(stmt)).all()}
    return [
        {"date": (since + dt.timedelta(days=i)).isoformat(),
         "count": found.get(since + dt.timedelta(days=i), 0)}
        for i in range(days)
    ]


# --- Hospital owner dashboard ------------------------------------------------
async def hospital_stats(db: AsyncSession, hospital_id: int) -> dict:
    counts = await _status_counts(db, Appointment.hospital_id == hospital_id)
    total = sum(counts.values())
    today = dt.date.today()
    upcoming = await db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.status == AppointmentStatus.booked,
            Appointment.date >= today,
        )
    ) or 0

    per_doctor = (
        await db.execute(
            select(
                Doctor.id, Doctor.full_name, Doctor.specialization,
                func.count(Appointment.id),
                func.avg(Rating.score),
            )
            .select_from(Doctor)
            .outerjoin(Appointment, Appointment.doctor_id == Doctor.id)
            .outerjoin(Rating, Rating.doctor_id == Doctor.id)
            .where(Doctor.hospital_id == hospital_id)
            .group_by(Doctor.id, Doctor.full_name, Doctor.specialization)
            .order_by(func.count(Appointment.id).desc())
        )
    ).all()

    avg_rating, ratings_count = (
        await db.execute(
            select(func.avg(Rating.score), func.count(Rating.id)).where(
                Rating.hospital_id == hospital_id
            )
        )
    ).one()

    return {
        "hospital_id": hospital_id,
        "appointments": {"total": total, **counts, "upcoming": upcoming},
        "completion_rate": _completion_rate(counts),
        "rating": {
            "avg": round(float(avg_rating), 2) if avg_rating is not None else None,
            "count": ratings_count,
        },
        "bookings_per_day": await _per_day(db, Appointment.created_at,
                                           Appointment.hospital_id == hospital_id),
        "doctors": [
            {
                "doctor_id": d_id, "full_name": name, "specialization": spec,
                "appointments": appts,
                "avg_rating": round(float(rating), 2) if rating is not None else None,
            }
            for d_id, name, spec, appts, rating in per_doctor
        ],
    }


# --- Platform-wide admin analytics -------------------------------------------
async def platform_analytics(db: AsyncSession) -> dict:
    async def count(model, *where) -> int:
        stmt = select(func.count()).select_from(model)
        for w in where:
            stmt = stmt.where(w)
        return await db.scalar(stmt) or 0

    users_by_role = {r.value: await count(User, User.role == r) for r in Role}
    hospitals_by_status = {
        s.value: await count(Hospital, Hospital.status == s) for s in HospitalStatus
    }
    appt_counts = await _status_counts(db)

    top_hospitals = (
        await db.execute(
            select(Hospital.id, Hospital.name, Hospital.city, func.count(Appointment.id))
            .join(Appointment, Appointment.hospital_id == Hospital.id)
            .group_by(Hospital.id, Hospital.name, Hospital.city)
            .order_by(func.count(Appointment.id).desc())
            .limit(5)
        )
    ).all()

    top_specializations = (
        await db.execute(
            select(Doctor.specialization, func.count(Appointment.id))
            .join(Appointment, Appointment.doctor_id == Doctor.id)
            .group_by(Doctor.specialization)
            .order_by(func.count(Appointment.id).desc())
            .limit(5)
        )
    ).all()

    rating_rows = (
        await db.execute(select(Rating.score, func.count()).group_by(Rating.score))
    ).all()
    rating_distribution = {str(i): 0 for i in range(1, 6)}
    for score, n in rating_rows:
        rating_distribution[str(score)] = n

    return {
        "totals": {
            "users_by_role": users_by_role,
            "hospitals_by_status": hospitals_by_status,
            "doctors": await count(Doctor),
            "patients": await count(Patient),
            "appointments": {"total": sum(appt_counts.values()), **appt_counts},
        },
        "pending_applications": hospitals_by_status.get("pending", 0),
        "completion_rate": _completion_rate(appt_counts),
        "bookings_per_day": await _per_day(db, Appointment.created_at),
        "new_patients_per_day": await _per_day(db, Patient.created_at),
        "top_hospitals": [
            {"hospital_id": h_id, "name": name, "city": city, "appointments": n}
            for h_id, name, city, n in top_hospitals
        ],
        "top_specializations": [
            {"specialization": spec, "appointments": n} for spec, n in top_specializations
        ],
        "rating_distribution": rating_distribution,
    }
