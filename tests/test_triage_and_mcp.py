"""Triage (non-diagnostic mapping + emergency stop) and MCP tool behaviour."""
from __future__ import annotations

from app.mcp_tools import tools
from app.services.triage import analyze, normalize_city, normalize_specialization
from tests.conftest import tomorrow


# --- specialization / city normalization (ru/tj -> canonical English) ---------
def test_normalize_specialization_ru_tj():
    assert normalize_specialization("кардиолог") == "cardiologist"
    assert normalize_specialization("Кардиолога") == "cardiologist"  # declension + case
    assert normalize_specialization("лор") == "otolaryngologist"
    assert normalize_specialization("дандонпизишк") == "dentist"  # tajik
    assert normalize_specialization("cardiologist") == "cardiologist"  # english passthrough
    assert normalize_specialization(None) is None


def test_normalize_city_ru_tj():
    assert normalize_city("Душанбе") == "Dushanbe"
    assert normalize_city("худжанд") == "Khujand"
    assert normalize_city("Курган-Тюбе") == "Bokhtar"
    assert normalize_city("Dushanbe") == "Dushanbe"
    assert normalize_city("Unknownville") == "Unknownville"


async def test_search_matches_russian_specialization_and_city(db_engine, seeded):
    """The AI passing Russian terms still finds the English-stored doctor."""
    r = await tools.find_doctors(
        specialization="кардиолог", city="Душанбе", acting_patient_id=seeded["pat1"].id
    )
    assert len(r["doctors"]) == 1
    assert r["doctors"][0]["full_name"] == "Dr. Test"


# --- triage (pure) ------------------------------------------------------------
def test_keyword_mapping_en_ru_tj():
    assert analyze("my heart hurts").suggested_specialization == "cardiologist"
    assert analyze("у меня болит сердце").suggested_specialization == "cardiologist"
    assert analyze("дарди сар дорам").suggested_specialization == "neurologist"


def test_no_keywords_no_guess():
    """Ambiguous input must not produce a guess (spec: ask, don't guess)."""
    t = analyze("I feel unwell somehow")
    assert t.suggested_specialization is None
    assert not t.is_emergency


def test_emergency_stops_flow():
    t = analyze("сильное кровотечение, помогите")
    assert t.is_emergency
    assert t.suggested_specialization is None
    assert "103" in t.emergency_message


# --- MCP tools (service-layer integration) ------------------------------------
async def test_mcp_identity_is_server_side(db_engine, seeded):
    """A patient id passed by the *server* scopes every action; tools acting for
    patient 2 cannot touch patient 1's appointment."""
    r = await tools.book_appointment(
        acting_patient_id=seeded["pat1"].id, doctor_id=seeded["doctor"].id,
        date=tomorrow(), time="09:00",
    )
    appt_id = r["appointment_id"]

    r = await tools.cancel_appointment(
        acting_patient_id=seeded["pat2"].id, appointment_id=appt_id
    )
    assert r["error"]["code"] == "forbidden"

    r = await tools.cancel_appointment(
        acting_patient_id=seeded["pat1"].id, appointment_id=appt_id
    )
    assert r["status"] == "cancelled"


async def test_mcp_structured_errors(db_engine, seeded):
    r = await tools.book_appointment(
        acting_patient_id=seeded["pat1"].id, doctor_id=seeded["doctor"].id,
        date="not-a-date", time="09:00",
    )
    assert r["error"]["code"] == "invalid_request"

    r = await tools.get_available_time(doctor_id=99999, acting_patient_id=seeded["pat1"].id)
    assert r["error"]["code"] == "not_found"


async def test_mcp_emergency_payload(db_engine, seeded):
    r = await tools.suggest_specialization(
        text="chest pain, can't breathe", acting_patient_id=seeded["pat1"].id
    )
    assert r["emergency"] is True
    assert r["stop_booking_flow"] is True
    assert "103" in r["message"]


async def test_mcp_calls_are_audited(db_engine, db, seeded):
    from sqlalchemy import select

    from app.models import AuditLog

    await tools.find_doctors(specialization="cardio", acting_patient_id=seeded["pat1"].id)
    actions = (await db.scalars(select(AuditLog.action))).all()
    assert "ai_tool:find_doctors" in actions
