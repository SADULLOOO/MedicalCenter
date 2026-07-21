"""Proof that double-booking is impossible even under concurrent requests.

Two booking attempts for the same slot run in parallel on separate DB
sessions/connections. Exactly one must win; the loser gets the structured
``slot_taken`` error raised from the DB partial-unique index."""
from __future__ import annotations

import asyncio
import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.errors import AppError
from app.models import Appointment, AppointmentStatus
from app.services.booking import create_appointment

TOMORROW = dt.date.today() + dt.timedelta(days=1)
SLOT = dt.time(9, 0)


async def test_parallel_double_booking(db_engine, db, seeded):
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    doctor_id = seeded["doctor"].id
    pat1, pat2 = seeded["pat1"], seeded["pat2"]

    async def attempt(patient):
        async with factory() as session:  # own session -> own connection
            try:
                appt = await create_appointment(
                    db=session, patient=patient, doctor_id=doctor_id,
                    date=TOMORROW, time=SLOT,
                )
                return ("ok", appt.id)
            except AppError as exc:
                return ("err", exc.code)

    results = await asyncio.gather(attempt(pat1), attempt(pat2))
    outcomes = sorted(r[0] for r in results)
    assert outcomes == ["err", "ok"], f"expected exactly one winner, got: {results}"
    assert [r[1] for r in results if r[0] == "err"] == ["slot_taken"]

    # And the DB really contains exactly one active booking for that slot.
    count = await db.scalar(
        select(func.count()).select_from(Appointment).where(
            Appointment.doctor_id == doctor_id,
            Appointment.date == TOMORROW,
            Appointment.time == SLOT,
            Appointment.status == AppointmentStatus.booked,
        )
    )
    assert count == 1


async def test_rebooking_after_cancellation_allowed(db, seeded):
    """The partial index only blocks ACTIVE bookings — a cancelled slot can be reused."""
    from app.services.booking import cancel_appointment

    appt = await create_appointment(
        db, patient=seeded["pat1"], doctor_id=seeded["doctor"].id, date=TOMORROW, time=SLOT
    )
    await cancel_appointment(db, appt.id, seeded["pat1"])
    appt2 = await create_appointment(
        db, patient=seeded["pat2"], doctor_id=seeded["doctor"].id, date=TOMORROW, time=SLOT
    )
    assert appt2.id != appt.id
