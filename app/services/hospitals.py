"""Hospital marketplace: application flow, admin decisions, owner management."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import errors
from app.core.geo import validate_tj_coordinates
from app.models import (
    Department,
    Doctor,
    Hospital,
    HospitalDocument,
    HospitalStatus,
    Rating,
    User,
)
from app.services.audit import log_action


# --- Owner: application ------------------------------------------------------
async def submit_application(
    db: AsyncSession,
    *,
    owner: User,
    name: str,
    inn: str,
    license_number: str,
    address: str,
    city: str,
    latitude: float,
    longitude: float,
    year_founded: int | None,
    description: str | None,
) -> Hospital:
    """One application per owner. Re-submission is allowed after rejection."""
    validate_tj_coordinates(latitude, longitude)

    existing = await db.scalar(select(Hospital).where(Hospital.owner_user_id == owner.id))
    if existing and existing.status != HospitalStatus.rejected:
        raise errors.conflict(
            "application_exists",
            f"You already have a hospital in status '{existing.status.value}'.",
        )

    inn_owner = await db.scalar(
        select(Hospital.id).where(Hospital.inn == inn, Hospital.owner_user_id != owner.id)
    )
    if inn_owner:
        raise errors.conflict("inn_taken", "A hospital with this INN is already registered.")

    if existing:  # rejected — allow editing and re-submitting the same row
        hospital = existing
        hospital.name, hospital.inn, hospital.license_number = name, inn, license_number
        hospital.address, hospital.city = address, city
        hospital.latitude, hospital.longitude = latitude, longitude
        hospital.year_founded, hospital.description = year_founded, description
        hospital.status = HospitalStatus.pending
        hospital.rejection_reason = None
    else:
        hospital = Hospital(
            owner_user_id=owner.id, name=name, inn=inn, license_number=license_number,
            address=address, city=city, latitude=latitude, longitude=longitude,
            year_founded=year_founded, description=description,
            status=HospitalStatus.pending,
        )
        db.add(hospital)

    await db.flush()
    await log_action(
        db, action="hospital_application_submitted", actor_user_id=owner.id,
        entity="hospital", entity_id=hospital.id, payload={"name": name, "inn": inn},
    )
    await db.commit()
    await db.refresh(hospital)
    return hospital


async def add_document(
    db: AsyncSession, *, hospital: Hospital, file_path: str, doc_type: str
) -> HospitalDocument:
    doc = HospitalDocument(hospital_id=hospital.id, file_path=file_path, doc_type=doc_type)
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    return doc


# --- Admin: decisions ---------------------------------------------------------
async def decide_application(
    db: AsyncSession, *, hospital_id: int, admin: User,
    approve: bool, reason: str | None = None,
) -> Hospital:
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None:
        raise errors.not_found("Hospital")
    if hospital.status not in (HospitalStatus.pending,):
        raise errors.invalid(f"Application is not pending (status: {hospital.status.value}).")
    if not approve and not (reason and reason.strip()):
        raise errors.invalid("A written reason is required to reject an application.")

    hospital.status = HospitalStatus.approved if approve else HospitalStatus.rejected
    hospital.rejection_reason = None if approve else reason.strip()
    await log_action(
        db, action="hospital_application_" + ("approved" if approve else "rejected"),
        actor_user_id=admin.id, entity="hospital", entity_id=hospital.id,
        payload={"reason": reason} if reason else None,
    )
    await db.commit()
    await db.refresh(hospital)
    return hospital


async def suspend_hospital(db: AsyncSession, *, hospital_id: int, admin: User, reason: str) -> Hospital:
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None:
        raise errors.not_found("Hospital")
    if hospital.status != HospitalStatus.approved:
        raise errors.invalid("Only approved hospitals can be suspended.")
    if not reason.strip():
        raise errors.invalid("A written reason is required to suspend a hospital.")

    hospital.status = HospitalStatus.suspended
    hospital.rejection_reason = reason.strip()
    await log_action(
        db, action="hospital_suspended", actor_user_id=admin.id,
        entity="hospital", entity_id=hospital.id, payload={"reason": reason},
    )
    await db.commit()
    await db.refresh(hospital)
    return hospital


async def reinstate_hospital(db: AsyncSession, *, hospital_id: int, admin: User) -> Hospital:
    hospital = await db.get(Hospital, hospital_id)
    if hospital is None:
        raise errors.not_found("Hospital")
    if hospital.status != HospitalStatus.suspended:
        raise errors.invalid("Only suspended hospitals can be reinstated.")
    hospital.status = HospitalStatus.approved
    hospital.rejection_reason = None
    await log_action(
        db, action="hospital_reinstated", actor_user_id=admin.id,
        entity="hospital", entity_id=hospital.id, payload=None,
    )
    await db.commit()
    await db.refresh(hospital)
    return hospital


# --- Owner: managing an approved hospital ------------------------------------
def ensure_approved(hospital: Hospital) -> None:
    """Owners can only manage content once (and while) the hospital is approved."""
    if hospital.status != HospitalStatus.approved:
        raise errors.forbidden(
            f"Your hospital is '{hospital.status.value}'. "
            "Doctors and schedules can be managed only after approval."
        )


async def hospital_rating(db: AsyncSession, hospital_id: int) -> dict:
    """Computed rating aggregate for a hospital (never stored)."""
    avg, count = (
        await db.execute(
            select(func.avg(Rating.score), func.count(Rating.id)).where(
                Rating.hospital_id == hospital_id
            )
        )
    ).one()
    per_doctor = (
        await db.execute(
            select(
                Doctor.id, Doctor.full_name,
                func.avg(Rating.score), func.count(Rating.id),
            )
            .join(Rating, Rating.doctor_id == Doctor.id)
            .where(Doctor.hospital_id == hospital_id)
            .group_by(Doctor.id, Doctor.full_name)
        )
    ).all()
    return {
        "hospital_id": hospital_id,
        "avg_rating": round(float(avg), 2) if avg is not None else None,
        "ratings_count": count,
        "doctors": [
            {"doctor_id": r[0], "full_name": r[1],
             "avg_rating": round(float(r[2]), 2), "ratings_count": r[3]}
            for r in per_doctor
        ],
    }
