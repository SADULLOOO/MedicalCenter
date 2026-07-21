"""Hospital-owner routes: application, documents, and (after approval)
managing departments, doctors, schedules, absences; viewing appointments
with minimized patient data; rating breakdown."""
from __future__ import annotations

import datetime as dt
import re
import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.core.config import settings
from app.core.deps import get_owner_hospital, require_role
from app.db.session import get_db
from app.models import (
    Appointment,
    Department,
    Doctor,
    DoctorAbsence,
    Hospital,
    Role,
    Schedule,
    User,
)
from app.schemas.appointment import HospitalAppointmentOut
from app.schemas.hospital import (
    AbsenceCreate,
    AbsenceOut,
    DepartmentCreate,
    DepartmentOut,
    DoctorCreate,
    DoctorOut,
    DoctorUpdate,
    DocumentOut,
    HospitalApply,
    HospitalOwnerOut,
    ScheduleCreate,
    ScheduleOut,
)
from app.core.export import build_csv
from app.core.security import hash_password
from app.services import hospitals as hospital_service
from app.services.analytics import hospital_stats
from app.services.hospitals import ensure_approved

router = APIRouter(prefix="/hospitals", tags=["hospital owner"])

ALLOWED_DOC_TYPES = {"license", "inn_certificate", "other"}
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}


# --- Application -------------------------------------------------------------
@router.post("/apply", response_model=HospitalOwnerOut, status_code=status.HTTP_201_CREATED)
async def apply(
    payload: HospitalApply,
    owner: User = Depends(require_role(Role.hospital_owner)),
    db: AsyncSession = Depends(get_db),
) -> HospitalOwnerOut:
    return await hospital_service.submit_application(
        db, owner=owner, name=payload.name, inn=payload.inn,
        license_number=payload.license_number, address=payload.address,
        city=payload.city, latitude=payload.latitude, longitude=payload.longitude,
        year_founded=payload.year_founded, description=payload.description,
    )


@router.get("/mine", response_model=HospitalOwnerOut)
async def my_hospital(hospital: Hospital = Depends(get_owner_hospital)) -> HospitalOwnerOut:
    return hospital


@router.post("/mine/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    if doc_type not in ALLOWED_DOC_TYPES:
        raise errors.invalid(f"doc_type must be one of: {', '.join(sorted(ALLOWED_DOC_TYPES))}.")
    suffix = ("." + file.filename.rsplit(".", 1)[-1].lower()) if "." in (file.filename or "") else ""
    if suffix not in ALLOWED_EXTENSIONS:
        raise errors.invalid(f"File type must be one of: {', '.join(sorted(ALLOWED_EXTENSIONS))}.")

    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", file.filename or "document")
    dest = settings.upload_dir / f"h{hospital.id}_{uuid.uuid4().hex[:8]}_{safe_name}"
    dest.write_bytes(await file.read())
    return await hospital_service.add_document(
        db, hospital=hospital, file_path=str(dest), doc_type=doc_type
    )


@router.get("/mine/documents", response_model=list[DocumentOut])
async def list_documents(
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentOut]:
    from app.models import HospitalDocument

    rows = (
        await db.scalars(
            select(HospitalDocument).where(HospitalDocument.hospital_id == hospital.id)
        )
    ).all()
    return list(rows)


# --- Departments -------------------------------------------------------------
@router.post("/mine/departments", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED)
async def create_department(
    payload: DepartmentCreate,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> DepartmentOut:
    ensure_approved(hospital)
    dept = Department(hospital_id=hospital.id, name=payload.name, description=payload.description)
    db.add(dept)
    await db.commit()
    await db.refresh(dept)
    return dept


@router.get("/mine/departments", response_model=list[DepartmentOut])
async def list_departments(
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> list[DepartmentOut]:
    rows = (await db.scalars(select(Department).where(Department.hospital_id == hospital.id))).all()
    return list(rows)


# --- Doctors -----------------------------------------------------------------
async def _own_doctor(db: AsyncSession, hospital: Hospital, doctor_id: int) -> Doctor:
    doctor = await db.get(Doctor, doctor_id)
    if doctor is None or doctor.hospital_id != hospital.id:
        raise errors.not_found("Doctor")
    return doctor


@router.post("/mine/doctors", response_model=DoctorOut, status_code=status.HTTP_201_CREATED)
async def create_doctor(
    payload: DoctorCreate,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> DoctorOut:
    ensure_approved(hospital)
    if payload.department_id is not None:
        dept = await db.get(Department, payload.department_id)
        if dept is None or dept.hospital_id != hospital.id:
            raise errors.not_found("Department")

    user_id = None
    if payload.email and payload.password:
        taken = await db.scalar(select(User.id).where(User.email == payload.email))
        if taken:
            raise errors.conflict("email_taken", "Email already registered.")
        doc_user = User(
            email=payload.email, password_hash=hash_password(payload.password),
            role=Role.doctor, full_name=payload.full_name,
        )
        db.add(doc_user)
        await db.flush()
        user_id = doc_user.id
    elif payload.email or payload.password:
        raise errors.invalid("Provide both email and password for a doctor login, or neither.")

    doctor = Doctor(
        hospital_id=hospital.id, department_id=payload.department_id, user_id=user_id,
        full_name=payload.full_name, specialization=payload.specialization, room=payload.room,
    )
    db.add(doctor)
    await db.commit()
    await db.refresh(doctor)
    return doctor


@router.get("/mine/doctors", response_model=list[DoctorOut])
async def list_doctors(
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> list[DoctorOut]:
    rows = (await db.scalars(select(Doctor).where(Doctor.hospital_id == hospital.id))).all()
    return list(rows)


@router.patch("/mine/doctors/{doctor_id}", response_model=DoctorOut)
async def update_doctor(
    doctor_id: int,
    payload: DoctorUpdate,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> DoctorOut:
    ensure_approved(hospital)
    doctor = await _own_doctor(db, hospital, doctor_id)
    updates = payload.model_dump(exclude_unset=True)
    if "department_id" in updates and updates["department_id"] is not None:
        dept = await db.get(Department, updates["department_id"])
        if dept is None or dept.hospital_id != hospital.id:
            raise errors.not_found("Department")
    for field, value in updates.items():
        setattr(doctor, field, value)
    await db.commit()
    await db.refresh(doctor)
    return doctor


# --- Schedules & absences ----------------------------------------------------
@router.post(
    "/mine/doctors/{doctor_id}/schedules",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_schedule(
    doctor_id: int,
    payload: ScheduleCreate,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> ScheduleOut:
    ensure_approved(hospital)
    doctor = await _own_doctor(db, hospital, doctor_id)
    if payload.end_time <= payload.start_time:
        raise errors.invalid("end_time must be after start_time.")
    sched = Schedule(
        doctor_id=doctor.id, weekday=payload.weekday,
        start_time=payload.start_time, end_time=payload.end_time,
        slot_duration=payload.slot_duration,
    )
    db.add(sched)
    await db.commit()
    await db.refresh(sched)
    return sched


@router.get("/mine/doctors/{doctor_id}/schedules", response_model=list[ScheduleOut])
async def list_schedules(
    doctor_id: int,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> list[ScheduleOut]:
    doctor = await _own_doctor(db, hospital, doctor_id)
    rows = (await db.scalars(select(Schedule).where(Schedule.doctor_id == doctor.id))).all()
    return list(rows)


@router.delete("/mine/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    schedule_id: int,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ensure_approved(hospital)
    sched = await db.get(Schedule, schedule_id)
    if sched is None:
        raise errors.not_found("Schedule")
    await _own_doctor(db, hospital, sched.doctor_id)
    await db.delete(sched)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/mine/doctors/{doctor_id}/absences",
    response_model=AbsenceOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_absence(
    doctor_id: int,
    payload: AbsenceCreate,
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> AbsenceOut:
    ensure_approved(hospital)
    doctor = await _own_doctor(db, hospital, doctor_id)
    existing = await db.scalar(
        select(DoctorAbsence.id).where(
            DoctorAbsence.doctor_id == doctor.id, DoctorAbsence.date == payload.date
        )
    )
    if existing:
        raise errors.conflict("absence_exists", "An absence for that date already exists.")
    absence = DoctorAbsence(doctor_id=doctor.id, date=payload.date, reason=payload.reason)
    db.add(absence)
    await db.commit()
    await db.refresh(absence)
    return absence


# --- Appointments (patient data minimized) & rating --------------------------
@router.get("/mine/appointments", response_model=list[HospitalAppointmentOut])
async def hospital_appointments(
    date: dt.date | None = Query(default=None),
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> list[HospitalAppointmentOut]:
    """Own hospital's appointments. Patient data minimized: name + time only."""
    from app.models import Patient

    stmt = (
        select(Appointment, Doctor.full_name, User.full_name)
        .join(Doctor, Appointment.doctor_id == Doctor.id)
        .join(Patient, Appointment.patient_id == Patient.id)
        .join(User, Patient.user_id == User.id)
        .where(Appointment.hospital_id == hospital.id)
    )
    if date is not None:
        stmt = stmt.where(Appointment.date == date)
    rows = (await db.execute(stmt.order_by(Appointment.date, Appointment.time))).all()
    return [
        HospitalAppointmentOut(
            id=a.id, doctor_id=a.doctor_id, doctor_name=doc_name,
            patient_name=pat_name, date=a.date, time=a.time, status=a.status,
        )
        for a, doc_name, pat_name in rows
    ]


@router.get("/mine/rating")
async def my_rating(
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await hospital_service.hospital_rating(db, hospital.id)


@router.get("/mine/stats")
async def my_stats(
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Dashboard stats for the owner's hospital (funnel, per-doctor load, trend)."""
    return await hospital_stats(db, hospital.id)


@router.get("/mine/appointments/export.csv")
async def export_appointments_csv(
    hospital: Hospital = Depends(get_owner_hospital),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Export the hospital's appointments as CSV (patient data minimized)."""
    from app.models import Patient

    rows = (
        await db.execute(
            select(Appointment, Doctor.full_name, User.full_name)
            .join(Doctor, Appointment.doctor_id == Doctor.id)
            .join(Patient, Appointment.patient_id == Patient.id)
            .join(User, Patient.user_id == User.id)
            .where(Appointment.hospital_id == hospital.id)
            .order_by(Appointment.date, Appointment.time)
        )
    ).all()
    csv_text = build_csv(
        ["date", "time", "doctor", "patient", "status"],
        [[a.date.isoformat(), a.time.strftime("%H:%M"), doc, pat,
          a.status.value if hasattr(a.status, "value") else a.status]
         for a, doc, pat in rows],
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="appointments.csv"'},
    )
