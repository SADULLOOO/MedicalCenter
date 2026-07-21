"""Hospital, department, doctor, schedule schemas."""
from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import HospitalStatus


# --- Hospital application ----------------------------------------------------
class HospitalApply(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    inn: str = Field(min_length=4, max_length=30)
    license_number: str = Field(min_length=2, max_length=60)
    address: str = Field(min_length=5, max_length=300)
    city: str = Field(min_length=2, max_length=80)
    latitude: float
    longitude: float
    year_founded: int | None = Field(default=None, ge=1900, le=2100)
    description: str | None = Field(default=None, max_length=2000)


class HospitalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    address: str
    city: str
    latitude: float
    longitude: float
    year_founded: int | None = None
    description: str | None = None
    status: HospitalStatus


class HospitalOwnerOut(HospitalOut):
    """Owner/admin view — includes registration data and rejection reason."""
    inn: str
    license_number: str
    rejection_reason: str | None = None


class HospitalDecision(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)


class SuspendRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doc_type: str
    file_path: str
    uploaded_at: dt.datetime


# --- Departments / doctors / schedules (owner-managed) -----------------------
class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str | None = None


class DoctorCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    specialization: str = Field(min_length=2, max_length=120)
    department_id: int | None = None
    room: str | None = Field(default=None, max_length=50)
    # Optional login for the doctor:
    email: EmailStr | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


class DoctorUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    specialization: str | None = Field(default=None, min_length=2, max_length=120)
    department_id: int | None = None
    room: str | None = Field(default=None, max_length=50)


class DoctorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    specialization: str
    room: str | None = None
    hospital_id: int
    department_id: int | None = None


class DoctorSearchOut(DoctorOut):
    """Search hit — includes hospital info and computed rating."""
    hospital_name: str
    hospital_city: str
    hospital_address: str
    avg_rating: float | None = None
    ratings_count: int = 0


class ScheduleCreate(BaseModel):
    weekday: int = Field(ge=0, le=6, description="0=Monday .. 6=Sunday")
    start_time: dt.time
    end_time: dt.time
    slot_duration: int = Field(default=20, ge=5, le=240)


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doctor_id: int
    weekday: int
    start_time: dt.time
    end_time: dt.time
    slot_duration: int


class AbsenceCreate(BaseModel):
    date: dt.date
    reason: str | None = Field(default=None, max_length=200)


class AbsenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    doctor_id: int
    date: dt.date
    reason: str | None = None


class NearestHospitalOut(HospitalOut):
    distance_km: float
