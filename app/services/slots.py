"""Free-slot computation: working hours − booked appointments − absences."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.models import (
    Appointment,
    AppointmentStatus,
    Doctor,
    DoctorAbsence,
    Hospital,
    HospitalStatus,
    Schedule,
)


def _expand(start: dt.time, end: dt.time, minutes: int) -> list[dt.time]:
    out: list[dt.time] = []
    cursor = dt.datetime.combine(dt.date.min, start)
    end_dt = dt.datetime.combine(dt.date.min, end)
    step = dt.timedelta(minutes=minutes)
    while cursor + step <= end_dt:
        out.append(cursor.time())
        cursor += step
    return out


async def get_bookable_doctor(db: AsyncSession, doctor_id: int) -> Doctor:
    """Return the doctor if they belong to an approved (not suspended) hospital."""
    doctor = await db.get(Doctor, doctor_id)
    if doctor is None:
        raise errors.not_found("Doctor")
    status = await db.scalar(select(Hospital.status).where(Hospital.id == doctor.hospital_id))
    if status != HospitalStatus.approved:
        raise errors.AppError(
            "hospital_unavailable",
            "This doctor's hospital is not currently accepting bookings.",
            status_code=409,
        )
    return doctor


async def free_slots(db: AsyncSession, doctor_id: int, date: dt.date) -> list[dt.time]:
    """Free start-times for a doctor on a date."""
    await get_bookable_doctor(db, doctor_id)

    absent = await db.scalar(
        select(DoctorAbsence.id).where(
            DoctorAbsence.doctor_id == doctor_id, DoctorAbsence.date == date
        )
    )
    if absent:
        return []

    templates = (
        await db.scalars(
            select(Schedule).where(
                Schedule.doctor_id == doctor_id, Schedule.weekday == date.weekday()
            )
        )
    ).all()
    if not templates:
        return []

    slots: set[dt.time] = set()
    for tpl in templates:
        slots.update(_expand(tpl.start_time, tpl.end_time, tpl.slot_duration))

    taken = set(
        (
            await db.scalars(
                select(Appointment.time).where(
                    Appointment.doctor_id == doctor_id,
                    Appointment.date == date,
                    Appointment.status == AppointmentStatus.booked,
                )
            )
        ).all()
    )

    now = dt.datetime.now()
    return sorted(
        s for s in slots
        if s not in taken and not (date == now.date() and s <= now.time())
    )


async def next_available_days(
    db: AsyncSession, doctor_id: int, *, days_with_slots: int = 3, horizon: int = 30
) -> list[tuple[dt.date, list[dt.time]]]:
    """The nearest ``days_with_slots`` days (within ``horizon``) that have free slots."""
    found: list[tuple[dt.date, list[dt.time]]] = []
    day = dt.date.today()
    for _ in range(horizon):
        slots = await free_slots(db, doctor_id, day)
        if slots:
            found.append((day, slots))
            if len(found) >= days_with_slots:
                break
        day += dt.timedelta(days=1)
    return found
