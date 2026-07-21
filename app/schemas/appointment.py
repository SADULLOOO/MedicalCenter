"""Appointment, slot, and rating schemas."""
from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field

from app.models import AppointmentStatus


class SlotOut(BaseModel):
    date: dt.date
    time: dt.time


class DayslotsOut(BaseModel):
    date: dt.date
    times: list[dt.time]


class AppointmentCreate(BaseModel):
    doctor_id: int
    date: dt.date
    time: dt.time
    reason: str | None = Field(default=None, max_length=500)


class AppointmentReschedule(BaseModel):
    new_date: dt.date
    new_time: dt.time


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doctor_id: int
    hospital_id: int
    date: dt.date
    time: dt.time
    status: AppointmentStatus
    reason: str | None = None
    created_at: dt.datetime


class HospitalAppointmentOut(BaseModel):
    """Owner view — patient personal data minimized to name + time."""
    id: int
    doctor_id: int
    doctor_name: str
    patient_name: str
    date: dt.date
    time: dt.time
    status: AppointmentStatus


class RatingCreate(BaseModel):
    appointment_id: int
    score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class RatingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    appointment_id: int
    doctor_id: int
    hospital_id: int
    score: int
    comment: str | None = None
    created_at: dt.datetime
