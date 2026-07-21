"""Booking service: create / cancel / reschedule / complete appointments.

Double-booking safety: besides the availability check, the DB partial-unique
index ``uq_active_slot`` (doctor_id, date, time WHERE status='booked') makes a
concurrent race impossible — the loser gets an IntegrityError which we surface
as a structured ``slot_taken`` error.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.models import Appointment, AppointmentStatus, Doctor, Patient
from app.services.audit import log_action
from app.services.slots import free_slots, get_bookable_doctor


async def create_appointment(
    db: AsyncSession,
    *,
    patient: Patient,
    doctor_id: int,
    date: dt.date,
    time: dt.time,
    reason: str | None = None,
    actor_user_id: int | None = None,
    via: str = "api",
) -> Appointment:
    if date < dt.date.today():
        raise errors.invalid("Cannot book an appointment in the past.")

    doctor = await get_bookable_doctor(db, doctor_id)

    if time not in await free_slots(db, doctor_id, date):
        raise errors.slot_taken()

    appt = Appointment(
        patient_id=patient.id,
        doctor_id=doctor_id,
        hospital_id=doctor.hospital_id,
        date=date,
        time=time,
        reason=reason,
        status=AppointmentStatus.booked,
    )
    db.add(appt)
    await log_action(
        db, action=f"book_appointment[{via}]", actor_user_id=actor_user_id,
        entity="appointment", payload={
            "doctor_id": doctor_id, "date": date.isoformat(), "time": time.isoformat(),
        },
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise errors.slot_taken()
    await db.refresh(appt)
    return appt


async def _own_appointment(db: AsyncSession, appointment_id: int, patient: Patient) -> Appointment:
    appt = await db.get(Appointment, appointment_id)
    if appt is None:
        raise errors.not_found("Appointment")
    if appt.patient_id != patient.id:
        raise errors.forbidden("You can only manage your own appointments.")
    return appt


async def cancel_appointment(
    db: AsyncSession, appointment_id: int, patient: Patient,
    *, actor_user_id: int | None = None, via: str = "api",
) -> Appointment:
    appt = await _own_appointment(db, appointment_id, patient)
    if appt.status != AppointmentStatus.booked:
        raise errors.invalid(f"Only booked appointments can be cancelled (status: {appt.status.value}).")
    appt.status = AppointmentStatus.cancelled
    await log_action(
        db, action=f"cancel_appointment[{via}]", actor_user_id=actor_user_id,
        entity="appointment", entity_id=appt.id, payload=None,
    )
    await db.commit()
    await db.refresh(appt)
    return appt


async def reschedule_appointment(
    db: AsyncSession, appointment_id: int, patient: Patient,
    new_date: dt.date, new_time: dt.time,
    *, actor_user_id: int | None = None, via: str = "api",
) -> Appointment:
    appt = await _own_appointment(db, appointment_id, patient)
    if appt.status != AppointmentStatus.booked:
        raise errors.invalid("Only booked appointments can be rescheduled.")
    if new_date < dt.date.today():
        raise errors.invalid("Cannot reschedule into the past.")
    if new_time not in await free_slots(db, appt.doctor_id, new_date):
        raise errors.slot_taken()

    old = {"date": appt.date.isoformat(), "time": appt.time.isoformat()}
    appt.date = new_date
    appt.time = new_time
    await log_action(
        db, action=f"reschedule_appointment[{via}]", actor_user_id=actor_user_id,
        entity="appointment", entity_id=appt.id,
        payload={"from": old, "to": {"date": new_date.isoformat(), "time": new_time.isoformat()}},
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise errors.slot_taken()
    await db.refresh(appt)
    return appt


async def patient_appointments(db: AsyncSession, patient: Patient) -> list[Appointment]:
    return list(
        (
            await db.scalars(
                select(Appointment)
                .where(Appointment.patient_id == patient.id)
                .order_by(Appointment.date.desc(), Appointment.time.desc())
            )
        ).all()
    )


async def booked_appointments_detailed(
    db: AsyncSession, *, patient_id: int | None = None, doctor_id: int | None = None
) -> list[dict]:
    """Booked appointments joined with doctor + hospital info, for calendar export."""
    from app.models import Hospital

    stmt = (
        select(
            Appointment, Doctor.full_name, Hospital.name, Hospital.address, Doctor.room
        )
        .join(Doctor, Appointment.doctor_id == Doctor.id)
        .join(Hospital, Appointment.hospital_id == Hospital.id)
        .where(Appointment.status == AppointmentStatus.booked)
    )
    if patient_id is not None:
        stmt = stmt.where(Appointment.patient_id == patient_id)
    if doctor_id is not None:
        stmt = stmt.where(Appointment.doctor_id == doctor_id)
    rows = (await db.execute(stmt.order_by(Appointment.date, Appointment.time))).all()
    return [
        {
            "id": a.id, "date": a.date, "time": a.time,
            "doctor_name": doc, "hospital_name": hosp, "hospital_address": addr, "room": room,
        }
        for a, doc, hosp, addr, room in rows
    ]


async def complete_appointment(db: AsyncSession, appointment_id: int, doctor: Doctor) -> Appointment:
    """Doctor marks their own appointment as completed."""
    appt = await db.get(Appointment, appointment_id)
    if appt is None:
        raise errors.not_found("Appointment")
    if appt.doctor_id != doctor.id:
        raise errors.forbidden("You can only complete your own appointments.")
    if appt.status != AppointmentStatus.booked:
        raise errors.invalid("Only booked appointments can be completed.")
    appt.status = AppointmentStatus.completed
    await db.commit()
    await db.refresh(appt)
    return appt
