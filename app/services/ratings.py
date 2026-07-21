"""Ratings: one rating per completed appointment, by the patient who attended."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.models import Appointment, AppointmentStatus, Patient, Rating
from app.services.audit import log_action


async def rate_appointment(
    db: AsyncSession,
    *,
    patient: Patient,
    appointment_id: int,
    score: int,
    comment: str | None = None,
) -> Rating:
    if not 1 <= score <= 5:
        raise errors.invalid("Score must be between 1 and 5.")

    appt = await db.get(Appointment, appointment_id)
    if appt is None:
        raise errors.not_found("Appointment")
    if appt.patient_id != patient.id:
        raise errors.forbidden("You can only rate your own appointments.")
    if appt.status != AppointmentStatus.completed:
        raise errors.invalid("Only completed appointments can be rated.")

    existing = await db.scalar(select(Rating.id).where(Rating.appointment_id == appointment_id))
    if existing:
        raise errors.conflict("already_rated", "This appointment has already been rated.")

    rating = Rating(
        appointment_id=appointment_id,
        patient_id=patient.id,
        doctor_id=appt.doctor_id,
        hospital_id=appt.hospital_id,
        score=score,
        comment=comment,
    )
    db.add(rating)
    await log_action(
        db, action="rating_created", actor_user_id=None,
        entity="appointment", entity_id=appointment_id, payload={"score": score},
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise errors.conflict("already_rated", "This appointment has already been rated.")
    await db.refresh(rating)
    return rating
