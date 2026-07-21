"""Seed demo data. Usage:  python seed.py

Creates 1 admin, 3 approved hospitals (Dushanbe / Khujand / Bokhtar with real
coordinates), a department + doctors with weekly schedules for each, and 2
patients. Idempotent: it does nothing if an admin already exists.
"""
from __future__ import annotations

import asyncio
import datetime as dt

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models import (
    Department,
    Doctor,
    Hospital,
    HospitalStatus,
    Patient,
    Role,
    Schedule,
    User,
)

DEMO_PASSWORD = "password123"

# (name, city, address, lat, lon, inn, license, year, owner_email)
HOSPITALS = [
    ("Dushanbe Central Clinic", "Dushanbe", "Rudaki Ave 45, Dushanbe",
     38.5598, 68.7870, "010000001", "LIC-DSH-001", 2005, "owner.dushanbe@clinic.tj"),
    ("Khujand Medical Center", "Khujand", "Lenin St 12, Khujand",
     40.2833, 69.6333, "010000002", "LIC-KHJ-002", 2011, "owner.khujand@clinic.tj"),
    ("Bokhtar City Hospital", "Bokhtar", "Ayni St 8, Bokhtar",
     37.8364, 68.7803, "010000003", "LIC-BKH-003", 1998, "owner.bokhtar@clinic.tj"),
]

# (full_name, specialization, hospital_index, department, room, login_email|None)
DOCTORS = [
    ("Dr. Anvar Sharipov", "cardiologist", 0, "Cardiology", "201", "sharipov@clinic.tj"),
    ("Dr. Zarina Karimova", "neurologist", 0, "Neurology", "305", None),
    ("Dr. Firuz Rahimov", "general practitioner", 0, "General", "101", None),
    ("Dr. Nodira Yusupova", "dermatologist", 0, "Dermatology", "210", None),
    ("Dr. Bahrom Nazarov", "pediatrician", 1, "Pediatrics", "150", "nazarov@clinic.tj"),
    ("Dr. Sitora Aliyeva", "otolaryngologist", 1, "ENT", "220", None),
    ("Dr. Jamshed Kholov", "orthopedist", 1, "Orthopedics", "330", None),
    ("Dr. Malika Sattorova", "ophthalmologist", 2, "Ophthalmology", "115", "sattorova@clinic.tj"),
    ("Dr. Rustam Davlatov", "gastroenterologist", 2, "Gastroenterology", "240", None),
    ("Dr. Gulnora Ismoilova", "dentist", 2, "Dentistry", "180", None),
]


async def seed() -> None:
    async with AsyncSessionLocal() as db:
        existing = await db.scalar(select(User).where(User.role == Role.admin))
        if existing:
            print("Admin already present — seed skipped.")
            return

        # --- Admin ---
        db.add(User(
            email="admin@medcenter.tj", password_hash=hash_password(DEMO_PASSWORD),
            role=Role.admin, full_name="Platform Admin",
        ))

        departments: dict[tuple[int, str], Department] = {}

        for idx, (name, city, address, lat, lon, inn, lic, year, owner_email) in enumerate(HOSPITALS):
            owner = User(
                email=owner_email, password_hash=hash_password(DEMO_PASSWORD),
                role=Role.hospital_owner, full_name=f"Owner of {name}",
            )
            db.add(owner)
            await db.flush()

            hospital = Hospital(
                owner_user_id=owner.id, name=name, inn=inn, license_number=lic,
                address=address, city=city, latitude=lat, longitude=lon,
                year_founded=year, description=f"{name} — verified partner clinic.",
                status=HospitalStatus.approved,
            )
            db.add(hospital)
            await db.flush()

            for (full_name, spec, h_idx, dept_name, room, login) in DOCTORS:
                if h_idx != idx:
                    continue
                key = (hospital.id, dept_name)
                if key not in departments:
                    dept = Department(hospital_id=hospital.id, name=dept_name)
                    db.add(dept)
                    await db.flush()
                    departments[key] = dept

                doctor_user_id = None
                if login:
                    doc_user = User(
                        email=login, password_hash=hash_password(DEMO_PASSWORD),
                        role=Role.doctor, full_name=full_name,
                    )
                    db.add(doc_user)
                    await db.flush()
                    doctor_user_id = doc_user.id

                doctor = Doctor(
                    hospital_id=hospital.id, department_id=departments[key].id,
                    user_id=doctor_user_id, full_name=full_name,
                    specialization=spec, room=room,
                )
                db.add(doctor)
                await db.flush()

                # Mon–Fri, 09:00–13:00, 20-minute slots
                for weekday in range(0, 5):
                    db.add(Schedule(
                        doctor_id=doctor.id, weekday=weekday,
                        start_time=dt.time(9, 0), end_time=dt.time(13, 0), slot_duration=20,
                    ))

        # --- Patients ---
        for i, (email, full_name, phone, dob) in enumerate([
            ("patient1@mail.tj", "Aziz Rahmonov", "+992900000001", dt.date(1992, 3, 14)),
            ("patient2@mail.tj", "Dilnoza Karimova", "+992900000002", dt.date(1988, 11, 2)),
        ]):
            pu = User(email=email, password_hash=hash_password(DEMO_PASSWORD),
                      role=Role.patient, full_name=full_name)
            db.add(pu)
            await db.flush()
            db.add(Patient(user_id=pu.id, phone=phone, date_of_birth=dob))

        await db.commit()

    print("Seed complete. Demo accounts (password:", DEMO_PASSWORD + "):")
    print("  admin           admin@medcenter.tj")
    print("  hospital owner  owner.dushanbe@clinic.tj")
    print("  doctor          sharipov@clinic.tj")
    print("  patient         patient1@mail.tj")


if __name__ == "__main__":
    asyncio.run(seed())
