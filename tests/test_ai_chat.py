"""AI chat: emergency pre-check, tool loop (mocked LLM), key failover, auth."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

from app.core.errors import AppError
from app.services import ai_chat
from tests.conftest import login, tomorrow


def _llm_tool_call(name: str, args: dict) -> dict:
    return {"choices": [{"message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "call_1", "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)}}],
    }}]}


def _llm_text(text: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


async def test_emergency_precheck_skips_llm(db_engine, seeded):
    """Emergency keywords must short-circuit BEFORE any LLM call."""
    with patch.object(ai_chat, "_groq_request", new=AsyncMock()) as llm:
        result = await ai_chat.chat(
            patient_id=seeded["pat1"].id, message="боль в груди, не могу дышать"
        )
    assert result["emergency"] is True
    assert "103" in result["reply"]
    llm.assert_not_called()


async def test_tool_loop_executes_and_answers(db_engine, seeded):
    """LLM asks for find_doctors, gets real data, then answers."""
    responses = [
        _llm_tool_call("find_doctors", {"specialization": "cardiologist"}),
        _llm_text("Нашёл кардиолога: Dr. Test в Approved Clinic."),
    ]
    with patch.object(ai_chat, "_groq_request", new=AsyncMock(side_effect=responses)) as llm:
        result = await ai_chat.chat(patient_id=seeded["pat1"].id, message="нужен кардиолог")
    assert result["emergency"] is False
    assert result["tool_calls"] == [{"tool": "find_doctors",
                                     "args": {"specialization": "cardiologist"}}]
    assert "кардиолог" in result["reply"]
    # the tool result actually reached the LLM on the second call
    second_call_messages = llm.call_args_list[1].args[0]
    tool_msg = [m for m in second_call_messages if m.get("role") == "tool"][0]
    assert "Dr. Test" in tool_msg["content"]


async def test_llm_booking_uses_session_patient(db_engine, seeded):
    """Even if the model invents arguments, the booking lands on the session's patient."""
    responses = [
        _llm_tool_call("book_appointment",
                       {"doctor_id": seeded["doctor"].id, "date": tomorrow(),
                        "time": "09:00", "patient_id": 999}),  # model tries to inject id
        _llm_text("Записал вас на 09:00."),
    ]
    with patch.object(ai_chat, "_groq_request", new=AsyncMock(side_effect=responses)):
        result = await ai_chat.chat(patient_id=seeded["pat1"].id, message="запиши меня")
    # invented patient_id is rejected as an invalid argument, not obeyed
    assert result["tool_calls"][0]["tool"] == "book_appointment"

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models import Appointment

    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as db:
        appts = (await db.scalars(select(Appointment))).all()
        # either no booking (arg rejected) or booked for pat1 — never for "999"
        assert all(a.patient_id == seeded["pat1"].id for a in appts)


async def test_key_failover(db_engine, seeded, monkeypatch):
    """First key 429s -> second key answers."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "groq_api_keys", "key_one,key_two")
    calls = []

    class FakeResponse:
        def __init__(self, status, body=None):
            self.status_code = status
            self._body = body or {}
        def json(self):
            return self._body

    class FakeClient:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, headers=None, json=None):
            calls.append(headers["Authorization"])
            if "key_one" in headers["Authorization"]:
                return FakeResponse(429)
            return FakeResponse(200, _llm_text("ok"))

    monkeypatch.setattr(ai_chat.httpx, "AsyncClient", FakeClient)
    result = await ai_chat.chat(patient_id=seeded["pat1"].id, message="привет")
    assert result["reply"] == "ok"
    assert calls == ["Bearer key_one", "Bearer key_two"]


async def test_no_keys_configured(db_engine, seeded, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "groq_api_keys", "")
    import pytest

    with pytest.raises(AppError) as exc:
        await ai_chat.chat(patient_id=seeded["pat1"].id, message="привет")
    assert exc.value.code == "ai_not_configured"


async def test_chat_endpoint_requires_patient(client, seeded):
    r = await client.post("/api/v1/ai/chat", json={"message": "hi"})
    assert r.status_code == 401
    adm = await login(client, "admin@t.tj")
    r = await client.post("/api/v1/ai/chat", json={"message": "hi"}, headers=adm)
    assert r.status_code == 403  # patient-only


async def test_chat_endpoint_emergency(client, seeded):
    pat = await login(client, "pat1@t.tj")
    r = await client.post("/api/v1/ai/chat", headers=pat,
                          json={"message": "сильное кровотечение"})
    assert r.status_code == 200
    body = r.json()
    assert body["emergency"] is True
    assert "103" in body["reply"]
