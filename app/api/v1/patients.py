"""Patient routes: availability, booking, own appointments, ratings.

Unauthenticated access to any of these returns 401 ("register/login to book").
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_patient, get_current_user
from app.core.export import appointments_to_ics
from app.core.ratelimit import booking_rate_limit
from app.db.session import get_db
from app.models import Patient, User
from app.schemas.appointment import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentReschedule,
    DayslotsOut,
    RatingCreate,
    RatingOut,
    SlotOut,
)
from app.services import booking
from app.services.ratings import rate_appointment
from app.services.slots import free_slots, next_available_days

router = APIRouter(prefix="/patients", tags=["patients"])


@router.get("/doctors/{doctor_id}/slots", response_model=list[SlotOut])
async def doctor_slots(
    doctor_id: int,
    date: dt.date = Query(default_factory=dt.date.today),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SlotOut]:
    times = await free_slots(db, doctor_id, date)
    return [SlotOut(date=date, time=t) for t in times]


@router.get("/doctors/{doctor_id}/next-available", response_model=list[DayslotsOut])
async def doctor_next_available(
    doctor_id: int,
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DayslotsOut]:
    days = await next_available_days(db, doctor_id)
    return [DayslotsOut(date=d, times=times) for d, times in days]


@router.post(
    "/appointments",
    response_model=AppointmentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(booking_rate_limit)],
)
async def book(
    payload: AppointmentCreate,
    patient: Patient = Depends(get_current_patient),
    db: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    return await booking.create_appointment(
        db, patient=patient, doctor_id=payload.doctor_id,
        date=payload.date, time=payload.time, reason=payload.reason,
        actor_user_id=patient.user_id, via="api",
    )


@router.get("/appointments", response_model=list[AppointmentOut])
async def my_appointments(
    patient: Patient = Depends(get_current_patient),
    db: AsyncSession = Depends(get_db),
) -> list[AppointmentOut]:
    return await booking.patient_appointments(db, patient)


@router.get("/appointments/export.ics")
async def export_my_appointments_ics(
    patient: Patient = Depends(get_current_patient),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download the patient's booked appointments as an .ics calendar file."""
    appts = await booking.booked_appointments_detailed(db, patient_id=patient.id)
    return Response(
        content=appointments_to_ics(appts),
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="my_appointments.ics"'},
    )


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
async def cancel(
    appointment_id: int,
    patient: Patient = Depends(get_current_patient),
    db: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    return await booking.cancel_appointment(
        db, appointment_id, patient, actor_user_id=patient.user_id, via="api"
    )


@router.post(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentOut,
    dependencies=[Depends(booking_rate_limit)],
)
async def reschedule(
    appointment_id: int,
    payload: AppointmentReschedule,
    patient: Patient = Depends(get_current_patient),
    db: AsyncSession = Depends(get_db),
) -> AppointmentOut:
    return await booking.reschedule_appointment(
        db, appointment_id, patient, payload.new_date, payload.new_time,
        actor_user_id=patient.user_id, via="api",
    )


@router.post("/ratings", response_model=RatingOut, status_code=status.HTTP_201_CREATED)
async def rate(
    payload: RatingCreate,
    patient: Patient = Depends(get_current_patient),
    db: AsyncSession = Depends(get_db),
) -> RatingOut:
    return await rate_appointment(
        db, patient=patient, appointment_id=payload.appointment_id,
        score=payload.score, comment=payload.comment,
    )
