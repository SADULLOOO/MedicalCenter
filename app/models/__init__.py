"""Import all models so they register on Base.metadata (migrations, create_all)."""
from app.db.base import Base
from app.models.appointment import Appointment, AppointmentStatus, AppointmentStatusType
from app.models.audit import AuditLog
from app.models.doctor import Doctor, DoctorAbsence, Schedule
from app.models.hospital import (
    Department,
    Hospital,
    HospitalDocument,
    HospitalStatus,
    HospitalStatusType,
)
from app.models.rating import Rating
from app.models.user import Patient, RefreshToken, Role, RoleType, User

__all__ = [
    "Base",
    "User",
    "Patient",
    "RefreshToken",
    "Role",
    "RoleType",
    "Hospital",
    "HospitalDocument",
    "HospitalStatus",
    "HospitalStatusType",
    "Department",
    "Doctor",
    "Schedule",
    "DoctorAbsence",
    "Appointment",
    "AppointmentStatus",
    "AppointmentStatusType",
    "Rating",
    "AuditLog",
]
