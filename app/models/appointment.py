"""Appointment model with a partial-unique index preventing double-booking."""
from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import Date, Enum as SAEnum, ForeignKey, Index, String, Time, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class AppointmentStatus(str, enum.Enum):
    booked = "booked"
    completed = "completed"
    cancelled = "cancelled"
    no_show = "no_show"


AppointmentStatusType = SAEnum(AppointmentStatus, native_enum=False, length=20, validate_strings=True)


class Appointment(Base, TimestampMixin):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True, nullable=False)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), index=True, nullable=False)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    time: Mapped[dt.time] = mapped_column(Time, nullable=False)
    status: Mapped[AppointmentStatus] = mapped_column(
        AppointmentStatusType, default=AppointmentStatus.booked, nullable=False
    )
    reason: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        # No two *active* bookings can share a doctor/date/time. A cancelled or
        # no-show slot frees up again. This DB-level guarantee is what makes
        # concurrent booking races safe (platform spec §slot integrity).
        Index(
            "uq_active_slot",
            "doctor_id",
            "date",
            "time",
            unique=True,
            postgresql_where=text("status = 'booked'"),
            sqlite_where=text("status = 'booked'"),
        ),
    )
