"""Doctor, weekly Schedule template, and full-day DoctorAbsence (vacations)."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import Date, ForeignKey, Integer, String, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class Doctor(Base, TimestampMixin):
    __tablename__ = "doctors"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True, nullable=False)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True)

    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    specialization: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    room: Mapped[str | None] = mapped_column(String(50))


class Schedule(Base):
    """A doctor's recurring working-hours template for one weekday."""

    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), index=True, nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)  # 0=Mon .. 6=Sun
    start_time: Mapped[dt.time] = mapped_column(Time, nullable=False)
    end_time: Mapped[dt.time] = mapped_column(Time, nullable=False)
    slot_duration: Mapped[int] = mapped_column(Integer, default=20, nullable=False)  # minutes

    __table_args__ = (
        UniqueConstraint("doctor_id", "weekday", "start_time", name="uq_schedule_slot"),
    )


class DoctorAbsence(Base):
    """A full-day absence (vacation / sick leave) that removes all slots that day."""

    __tablename__ = "doctor_absences"

    id: Mapped[int] = mapped_column(primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), index=True, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (UniqueConstraint("doctor_id", "date", name="uq_absence_day"),)
