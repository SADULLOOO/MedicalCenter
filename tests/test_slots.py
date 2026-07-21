"""Slot computation: template expansion, bookings and absences subtract."""
from __future__ import annotations

import datetime as dt

import pytest

from app.core.errors import AppError
from app.models import DoctorAbsence
from app.services.booking import create_appointment
from app.services.slots import free_slots

TOMORROW = dt.date.today() + dt.timedelta(days=1)


async def test_slots_expand_template(db, seeded):
    slots = await free_slots(db, seeded["doctor"].id, TOMORROW)
    # 09:00–11:00 by 20 min = 6 slots
    assert len(slots) == 6
    assert slots[0] == dt.time(9, 0)
    assert slots[-1] == dt.time(10, 40)


async def test_booking_removes_slot(db, seeded):
    await create_appointment(
        db, patient=seeded["pat1"], doctor_id=seeded["doctor"].id,
        date=TOMORROW, time=dt.time(9, 0),
    )
    slots = await free_slots(db, seeded["doctor"].id, TOMORROW)
    assert dt.time(9, 0) not in slots
    assert len(slots) == 5


async def test_absence_removes_all_slots(db, seeded):
    db.add(DoctorAbsence(doctor_id=seeded["doctor"].id, date=TOMORROW, reason="vacation"))
    await db.commit()
    assert await free_slots(db, seeded["doctor"].id, TOMORROW) == []


async def test_cancelled_slot_frees_up(db, seeded):
    from app.services.booking import cancel_appointment

    appt = await create_appointment(
        db, patient=seeded["pat1"], doctor_id=seeded["doctor"].id,
        date=TOMORROW, time=dt.time(9, 0),
    )
    await cancel_appointment(db, appt.id, seeded["pat1"])
    assert dt.time(9, 0) in await free_slots(db, seeded["doctor"].id, TOMORROW)


async def test_unknown_doctor_raises(db, seeded):
    with pytest.raises(AppError) as exc:
        await free_slots(db, 99999, TOMORROW)
    assert exc.value.code == "not_found"


async def test_pending_hospital_doctor_not_bookable(db, seeded):
    """Doctors of non-approved hospitals are not bookable."""
    from app.models import Doctor

    hidden = Doctor(hospital_id=seeded["pending"].id, full_name="Dr. Hidden",
                    specialization="dentist")
    db.add(hidden)
    await db.commit()
    with pytest.raises(AppError) as exc:
        await free_slots(db, hidden.id, TOMORROW)
    assert exc.value.code == "hospital_unavailable"
