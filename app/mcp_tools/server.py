"""MCP server exposing the AI booking tools over stdio.

Run:  python -m app.mcp_tools.server
      (set MCP_PATIENT_ID to the authenticated patient's id first)

The acting patient's identity comes from the server environment — standing in
for an authenticated session — and is injected into every patient-scoped tool.
The language model NEVER supplies a patient id, so the AI can only act for the
patient who opened the session.

The assistant using these tools must follow the platform's hard rule: no
diagnosis, no medical advice, no symptom interpretation. ``suggest_specialization``
is a lexical keyword lookup, and its emergency flag means: tell the user to
call 103 and stop the booking flow.
"""
from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP

from app.mcp_tools import tools

mcp = FastMCP("ai-medical-assistant")


def _acting_patient_id() -> int:
    raw = os.getenv("MCP_PATIENT_ID")
    if not raw:
        raise RuntimeError(
            "MCP_PATIENT_ID is not set — the server must know the authenticated patient."
        )
    return int(raw)


@mcp.tool()
async def find_doctors(
    specialization: str | None = None,
    city: str | None = None,
    hospital_id: int | None = None,
    min_rating: float | None = None,
) -> dict:
    """Find doctors at approved hospitals, sorted by rating (best first).

    Filter by specialization (e.g. 'cardiologist'), city (e.g. 'Dushanbe'),
    hospital_id, and/or minimum average rating (1-5)."""
    return await tools.find_doctors(
        specialization=specialization, city=city, hospital_id=hospital_id,
        min_rating=min_rating, acting_patient_id=_acting_patient_id(),
    )


@mcp.tool()
async def get_available_time(doctor_id: int, date: str | None = None) -> dict:
    """Get a doctor's free appointment slots.

    date: YYYY-MM-DD. If omitted, returns the nearest 3 days that have
    availability."""
    return await tools.get_available_time(
        doctor_id=doctor_id, date=date, acting_patient_id=_acting_patient_id()
    )


@mcp.tool()
async def book_appointment(
    doctor_id: int, date: str, time: str, reason: str | None = None
) -> dict:
    """Book an appointment for the current patient. date=YYYY-MM-DD, time=HH:MM.

    Returns the confirmed appointment or a structured error (e.g. slot_taken)."""
    return await tools.book_appointment(
        acting_patient_id=_acting_patient_id(),
        doctor_id=doctor_id, date=date, time=time, reason=reason,
    )


@mcp.tool()
async def cancel_appointment(appointment_id: int) -> dict:
    """Cancel one of the current patient's own booked appointments."""
    return await tools.cancel_appointment(
        acting_patient_id=_acting_patient_id(), appointment_id=appointment_id
    )


@mcp.tool()
async def reschedule_appointment(appointment_id: int, new_date: str, new_time: str) -> dict:
    """Move one of the current patient's own appointments to a new free slot.

    new_date=YYYY-MM-DD, new_time=HH:MM."""
    return await tools.reschedule_appointment(
        acting_patient_id=_acting_patient_id(),
        appointment_id=appointment_id, new_date=new_date, new_time=new_time,
    )


@mcp.tool()
async def get_my_appointments() -> dict:
    """List the current patient's upcoming and past appointments."""
    return await tools.get_my_appointments(acting_patient_id=_acting_patient_id())


@mcp.tool()
async def suggest_specialization(text: str) -> dict:
    """Map a free-text complaint to a doctor specialization via keyword lookup.

    NOT a diagnosis and not medical advice — a technical ru/tj/en keyword match.
    If the response has emergency=true, tell the user to call 103 immediately
    and STOP the booking flow."""
    return await tools.suggest_specialization(
        text=text, acting_patient_id=_acting_patient_id()
    )


@mcp.tool()
async def find_nearest_hospitals(
    latitude: float, longitude: float, specialization: str | None = None
) -> dict:
    """Approved hospitals nearest to a point (haversine distance), Tajikistan only.

    Optionally filter to hospitals that have a given specialization."""
    return await tools.find_nearest_hospitals(
        latitude=latitude, longitude=longitude, specialization=specialization,
        acting_patient_id=_acting_patient_id(),
    )


if __name__ == "__main__":
    mcp.run()
