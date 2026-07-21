"""Test fixtures.

Uses a dedicated PostgreSQL database (settings.test_database_url): created
fresh per test function (schema from the models), dropped afterwards.
The app's session factory is pointed at the test engine so services, API
routes, and MCP tools all hit the same test database.
"""
from __future__ import annotations

import datetime as dt

import httpx
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.db.session as db_session
from app.core.config import settings
from app.core.security import hash_password
from app.db.base import Base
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

ADMIN_URL = settings.test_database_url.rsplit("/", 1)[0] + "/postgres"
TEST_DB = settings.test_database_url.rsplit("/", 1)[1]


@pytest_asyncio.fixture(autouse=True)
async def _reset_rate_limits():
    """The in-memory rate limiter is module-global; reset it between tests."""
    from app.core.ratelimit import auth_rate_limit, booking_rate_limit

    auth_rate_limit._hits.clear()
    booking_rate_limit._hits.clear()
    yield


async def _recreate_database() -> None:
    """Drop & create the test database via the maintenance DB."""
    import asyncpg

    dsn = ADMIN_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{TEST_DB}' AND pid <> pg_backend_pid()"
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}"')
        await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


@pytest_asyncio.fixture()
async def db_engine():
    await _recreate_database()
    engine = create_async_engine(settings.test_database_url, poolclass=None)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Point the app's global session factory at the test engine so services,
    # routes and MCP tools all use the test DB.
    original_factory = db_session.AsyncSessionLocal
    test_factory = async_sessionmaker(engine, expire_on_commit=False)
    db_session.AsyncSessionLocal = test_factory
    # tools.py imported the name directly — patch it there too.
    import app.mcp_tools.tools as mcp_tools_mod

    mcp_tools_mod.AsyncSessionLocal = test_factory

    yield engine

    db_session.AsyncSessionLocal = original_factory
    mcp_tools_mod.AsyncSessionLocal = original_factory
    await engine.dispose()


@pytest_asyncio.fixture()
async def db(db_engine):
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture()
async def seeded(db):
    """Minimal world: admin, approved hospital (+owner), pending hospital
    (+owner), cardiologist with Mon-Sun 09:00-11:00/20min schedule, 2 patients."""
    admin = User(email="admin@t.tj", password_hash=hash_password("pw123456"),
                 role=Role.admin, full_name="Admin")
    owner1 = User(email="owner1@t.tj", password_hash=hash_password("pw123456"),
                  role=Role.hospital_owner, full_name="Owner One")
    owner2 = User(email="owner2@t.tj", password_hash=hash_password("pw123456"),
                  role=Role.hospital_owner, full_name="Owner Two")
    pat1_u = User(email="pat1@t.tj", password_hash=hash_password("pw123456"),
                  role=Role.patient, full_name="Patient One")
    pat2_u = User(email="pat2@t.tj", password_hash=hash_password("pw123456"),
                  role=Role.patient, full_name="Patient Two")
    db.add_all([admin, owner1, owner2, pat1_u, pat2_u])
    await db.flush()

    approved = Hospital(
        owner_user_id=owner1.id, name="Approved Clinic", inn="111", license_number="L1",
        address="Rudaki 1", city="Dushanbe", latitude=38.56, longitude=68.79,
        status=HospitalStatus.approved,
    )
    pending = Hospital(
        owner_user_id=owner2.id, name="Pending Clinic", inn="222", license_number="L2",
        address="Lenin 2", city="Khujand", latitude=40.28, longitude=69.63,
        status=HospitalStatus.pending,
    )
    db.add_all([approved, pending])
    await db.flush()

    dept = Department(hospital_id=approved.id, name="Cardiology")
    db.add(dept)
    await db.flush()

    doc_user = User(email="doc@t.tj", password_hash=hash_password("pw123456"),
                    role=Role.doctor, full_name="Dr. Test")
    db.add(doc_user)
    await db.flush()
    doctor = Doctor(hospital_id=approved.id, department_id=dept.id, user_id=doc_user.id,
                    full_name="Dr. Test", specialization="cardiologist", room="101")
    db.add(doctor)
    await db.flush()
    for weekday in range(7):  # every day, so tests never depend on the calendar
        db.add(Schedule(doctor_id=doctor.id, weekday=weekday,
                        start_time=dt.time(9, 0), end_time=dt.time(11, 0), slot_duration=20))

    pat1 = Patient(user_id=pat1_u.id, phone="+992900000001")
    pat2 = Patient(user_id=pat2_u.id, phone="+992900000002")
    db.add_all([pat1, pat2])
    await db.commit()

    return {
        "admin": admin, "owner1": owner1, "owner2": owner2,
        "approved": approved, "pending": pending,
        "doctor": doctor, "doc_user": doc_user,
        "pat1": pat1, "pat2": pat2, "pat1_u": pat1_u, "pat2_u": pat2_u,
    }


@pytest_asyncio.fixture()
async def client(db_engine):
    """ASGI client against the real app (which now uses the test DB)."""
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def login(client: httpx.AsyncClient, email: str, password: str = "pw123456") -> dict:
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def tomorrow() -> str:
    return (dt.date.today() + dt.timedelta(days=1)).isoformat()
