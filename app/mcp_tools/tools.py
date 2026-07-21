"""MCP tool implementations — the AI layer's only gateway into the platform.

Rules enforced here (platform spec):
  * every tool goes through the SERVICE layer — never raw DB queries;
  * the acting patient comes from the authenticated session, NEVER from the
    model's input, so the AI cannot act for someone else;
  * every call is written to the audit log with its parameters;
  * failures return structured ``{"error": {code, message}}`` payloads the AI
    can explain to the user;
  * ``suggest_specialization`` performs a lexical keyword lookup only and
    short-circuits to an emergency message (call 103) when needed — the AI
    never diagnoses.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.geo import validate_tj_coordinates
from app.db.session import AsyncSessionLocal
from app.models import Patient
from app.services import booking
from app.services.audit import log_action
from app.services.doctors import nearest_hospitals, search_doctors
from app.services.slots import free_slots, next_available_days
from app.services.triage import DISCLAIMER, analyze


def _parse_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise AppError("invalid_request", "date must be in YYYY-MM-DD format.")


def _parse_time(value: str) -> dt.time:
    try:
        return dt.time.fromisoformat(value)
    except ValueError:
        raise AppError("invalid_request", "time must be in HH:MM format.")


async def _get_patient(db: AsyncSession, patient_id: int) -> Patient:
    patient = await db.get(Patient, patient_id)
    if patient is None:
        raise AppError("not_found", "Patient profile not found.", 404)
    return patient


async def _audited(db: AsyncSession, patient_id: int | None, tool: str, params: dict) -> None:
    patient = await db.get(Patient, patient_id) if patient_id else None
    await log_action(
        db, action=f"ai_tool:{tool}",
        actor_user_id=patient.user_id if patient else None,
        entity="mcp", payload=params,
    )
    await db.commit()


# --- 1. find_doctors ----------------------------------------------------------
async def find_doctors(
    *, specialization: str | None = None, city: str | None = None,
    hospital_id: int | None = None, min_rating: float | None = None,
    acting_patient_id: int | None = None,
) -> dict:
    async with AsyncSessionLocal() as db:
        await _audited(db, acting_patient_id, "find_doctors", {
            "specialization": specialization, "city": city,
            "hospital_id": hospital_id, "min_rating": min_rating,
        })
        hits = await search_doctors(
            db, specialization=specialization, city=city,
            hospital_id=hospital_id, min_rating=min_rating,
        )
        return {
            "doctors": [
                {
                    "id": h.doctor.id,
                    "full_name": h.doctor.full_name,
                    "specialization": h.doctor.specialization,
                    "room": h.doctor.room,
                    "hospital": {
                        "id": h.hospital.id, "name": h.hospital.name,
                        "city": h.hospital.city, "address": h.hospital.address,
                    },
                    "avg_rating": h.avg_rating,
                    "ratings_count": h.ratings_count,
                }
                for h in hits
            ]
        }


# --- 2. get_available_time ----------------------------------------------------
async def get_available_time(*, doctor_id: int, date: str | None = None,
                             acting_patient_id: int | None = None) -> dict:
    async with AsyncSessionLocal() as db:
        await _audited(db, acting_patient_id, "get_available_time",
                       {"doctor_id": doctor_id, "date": date})
        try:
            if date:
                d = _parse_date(date)
                times = await free_slots(db, doctor_id, d)
                days = [(d, times)]
            else:
                days = await next_available_days(db, doctor_id)
        except AppError as exc:
            return exc.as_dict()
        return {
            "doctor_id": doctor_id,
            "days": [
                {"date": d.isoformat(), "times": [t.strftime("%H:%M") for t in times]}
                for d, times in days
            ],
        }


# --- 3. book_appointment ------------------------------------------------------
async def book_appointment(*, acting_patient_id: int, doctor_id: int,
                           date: str, time: str, reason: str | None = None) -> dict:
    async with AsyncSessionLocal() as db:
        try:
            patient = await _get_patient(db, acting_patient_id)
            appt = await booking.create_appointment(
                db, patient=patient, doctor_id=doctor_id,
                date=_parse_date(date), time=_parse_time(time), reason=reason,
                actor_user_id=patient.user_id, via="ai",
            )
        except AppError as exc:
            return exc.as_dict()
        return {
            "appointment_id": appt.id,
            "doctor_id": appt.doctor_id,
            "date": appt.date.isoformat(),
            "time": appt.time.strftime("%H:%M"),
            "status": appt.status.value,
        }


# --- 4. cancel / reschedule ---------------------------------------------------
async def cancel_appointment(*, acting_patient_id: int, appointment_id: int) -> dict:
    async with AsyncSessionLocal() as db:
        try:
            patient = await _get_patient(db, acting_patient_id)
            appt = await booking.cancel_appointment(
                db, appointment_id, patient, actor_user_id=patient.user_id, via="ai"
            )
        except AppError as exc:
            return exc.as_dict()
        return {"appointment_id": appt.id, "status": appt.status.value}


async def reschedule_appointment(*, acting_patient_id: int, appointment_id: int,
                                 new_date: str, new_time: str) -> dict:
    async with AsyncSessionLocal() as db:
        try:
            patient = await _get_patient(db, acting_patient_id)
            appt = await booking.reschedule_appointment(
                db, appointment_id, patient, _parse_date(new_date), _parse_time(new_time),
                actor_user_id=patient.user_id, via="ai",
            )
        except AppError as exc:
            return exc.as_dict()
        return {
            "appointment_id": appt.id,
            "date": appt.date.isoformat(),
            "time": appt.time.strftime("%H:%M"),
            "status": appt.status.value,
        }


# --- 5. get_my_appointments ---------------------------------------------------
async def get_my_appointments(*, acting_patient_id: int) -> dict:
    async with AsyncSessionLocal() as db:
        await _audited(db, acting_patient_id, "get_my_appointments", {})
        try:
            patient = await _get_patient(db, acting_patient_id)
        except AppError as exc:
            return exc.as_dict()
        appts = await booking.patient_appointments(db, patient)
        today = dt.date.today()
        fmt = lambda a: {
            "appointment_id": a.id, "doctor_id": a.doctor_id,
            "date": a.date.isoformat(), "time": a.time.strftime("%H:%M"),
            "status": a.status.value, "reason": a.reason,
        }
        return {
            "upcoming": [fmt(a) for a in appts if a.date >= today and a.status.value == "booked"],
            "past": [fmt(a) for a in appts if a.date < today or a.status.value != "booked"],
        }


# --- 6. suggest_specialization (NOT a diagnosis) ------------------------------
async def suggest_specialization(*, text: str, acting_patient_id: int | None = None) -> dict:
    async with AsyncSessionLocal() as db:
        result = analyze(text)
        await _audited(db, acting_patient_id, "suggest_specialization", {
            "text": text[:200],
            "emergency": result.is_emergency,
            "suggestion": result.suggested_specialization,
        })
    if result.is_emergency:
        return {
            "emergency": True,
            "message": result.emergency_message,
            "stop_booking_flow": True,
        }
    return {
        "emergency": False,
        "suggested_specialization": result.suggested_specialization,
        "matched_keywords": result.matched_keywords,
        "disclaimer": DISCLAIMER,
    }


# --- 7. find_nearest_hospitals ------------------------------------------------
async def find_nearest_hospitals(*, latitude: float, longitude: float,
                                 specialization: str | None = None,
                                 acting_patient_id: int | None = None) -> dict:
    async with AsyncSessionLocal() as db:
        await _audited(db, acting_patient_id, "find_nearest_hospitals", {
            "latitude": latitude, "longitude": longitude, "specialization": specialization,
        })
        try:
            validate_tj_coordinates(latitude, longitude)
            results = await nearest_hospitals(
                db, latitude=latitude, longitude=longitude, specialization=specialization
            )
        except AppError as exc:
            return exc.as_dict()
        return {
            "hospitals": [
                {
                    "id": h.id, "name": h.name, "city": h.city, "address": h.address,
                    "latitude": h.latitude, "longitude": h.longitude,
                    "distance_km": km,
                }
                for h, km in results
            ]
        }
