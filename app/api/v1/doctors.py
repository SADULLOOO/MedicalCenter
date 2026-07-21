"""Doctor portal: a doctor with a login sees ONLY their own schedule and
appointments, and can mark their own appointments completed."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.core.deps import require_role
from app.core.export import appointments_to_ics
from app.db.session import get_db
from app.models import Appointment, Doctor, Role, Schedule, User
from app.schemas.appointment import AppointmentOut
from app.schemas.hospital import ScheduleOut
from app.services.booking import booked_appointments_detailed, complete_appointment

router = APIRouter(prefix="/doctors", tags=["doctor portal"])


async def _current_doctor(
    current_user: User = Depends(require_role(Role.doctor)),
    db: AsyncSession = Depends(get_db),
) -> Doctor:
    doctor = await db.scalar(select(Doctor).where(Doctor.user_id == current_user.id))
    if doctor is None:
        raise errors.not_found("Doctor profile")
    return doctor


@router.get("/me/schedules", response_model=list[ScheduleOut])
async def my_schedules(
    doctor: Doctor = Depends(_current_doctor),
    db: AsyncSession = Depends(get_db),
) -> list[ScheduleOut]:
    rows = (await db.scalars(select(Schedule).where(Schedule.doctor_id == doctor.id))).all()
    return list(rows)


@router.get("/me/appointments", response_model=list[AppointmentOut])
async def my_appointments(
    date: dt.date | None = Query(default=None),
    doctor: Doctor = Depends(_current_doctor),
    db: AsyncSession = Depends(get_db),
) -> list[AppointmentOut]:
    stmt = select(Appointment).where(Appointment.doctor_id == doctor.id)
    if date is not None:
        stmt = stmt.where(Appointment.date == date)
    rows = (await db.scalars(stmt.order_by(Appointment.date, Appointment.time))).all()
    return list(rows)


@router.get("/me/appointments/export.ics")
async def export_my_schedule_ics(
    doctor: Doctor = Depends(_current_doctor),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download the doctor's booked appointments as an .ics calendar file."""
    appts = await booked_appointments_detailed(db, doctor_id=doctor.id)
    return Response(
        content=appointments_to_ics(appts),
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="my_schedule.ics"'},
    )


@router.post("/me/appointments/{appointment_id}/complete", response_model=AppointmentOut)
async def complete(
    appointment_id: int,
    doctor: Doctor = Depends(_current_doctor),
    db: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    return await complete_appointment(db, appointment_id, doctor)
