"""AI chat orchestration: Groq LLM (OpenAI-compatible) + the platform tools.

Design:
  * The LLM never touches data — it only chooses tools; execution goes through
    ``app.mcp_tools.tools`` (service layer, RBAC, audit) exactly like MCP.
  * The acting patient comes from the authenticated request, never the model.
  * EMERGENCY PRE-CHECK: the user's message is scanned lexically BEFORE any
    LLM call; on emergency keywords the fixed 103 message is returned and no
    booking flow happens. We do not rely on the model for this guarantee.
  * Multiple API keys can be configured; on 429/401 the client fails over to
    the next key.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.config import settings
from app.core.errors import AppError
from app.mcp_tools import tools
from app.services.triage import analyze

MAX_TOOL_ROUNDS = 5
MAX_HISTORY_MESSAGES = 20

SYSTEM_PROMPT = """You are the booking assistant of a medical appointment platform in Tajikistan.
Your ONLY job: help the user find a doctor/hospital and book, view, cancel or reschedule appointments.

STRICT SAFETY RULES — never break them:
1. You are NOT a doctor. NEVER diagnose, NEVER interpret symptoms, NEVER give medical advice,
   NEVER recommend treatments or medicines, NEVER estimate how serious a condition is.
2. If any tool returns emergency=true, or the user seems to be in danger: tell them to call 103
   (ambulance) immediately and STOP — do not continue booking.
3. Only book/cancel/reschedule for the current authenticated patient. Never ask for or accept
   another person's identity or a patient id.

HOW TO CHOOSE TOOLS (be efficient — call the fewest tools needed):
- The user already named a specialization (e.g. "cardiologist", "кардиолог") → call find_doctors
  directly with that specialization. Do NOT call suggest_specialization in this case.
- The user only describes symptoms/complaints and NO specialization → call suggest_specialization
  once to map it, then find_doctors with the result. Present the mapping as a technical keyword
  match, e.g. "For heart complaints patients usually see a cardiologist — this is a keyword match,
  not medical advice."
- Only call find_nearest_hospitals when the user explicitly wants the nearest/closest option AND
  you have their coordinates. Do not call it for a normal "find a doctor in <city>" request — use
  find_doctors with the city instead.
- Do not repeat a tool call with the same arguments.

HOW TO ANSWER:
- After find_doctors, present the results as a short numbered list: doctor name — specialization —
  hospital (city), and rating if available. If the list is empty, say so and suggest another city
  or specialization.
- Before booking, confirm doctor + date + time with the user. After a successful booking, repeat
  the confirmed details (doctor, hospital, date, time).
- If a tool returns an error object, explain it simply and suggest what to try next.
- Answer in the user's language (Russian, Tajik or English). Keep answers short and practical."""

# --- Tool schemas (OpenAI function-calling format) ---------------------------
TOOL_SCHEMAS: list[dict] = [
    {"type": "function", "function": {
        "name": "find_doctors",
        "description": "Find doctors at approved hospitals, sorted by rating. "
                       "Filter by specialization, city, hospital_id, min_rating.",
        "parameters": {"type": "object", "properties": {
            "specialization": {"type": "string"},
            "city": {"type": "string"},
            "hospital_id": {"type": "integer"},
            "min_rating": {"type": "number"},
        }}}},
    {"type": "function", "function": {
        "name": "get_available_time",
        "description": "Free slots for a doctor. date=YYYY-MM-DD; omit date for "
                       "the nearest 3 days with availability.",
        "parameters": {"type": "object", "properties": {
            "doctor_id": {"type": "integer"},
            "date": {"type": "string"},
        }, "required": ["doctor_id"]}}},
    {"type": "function", "function": {
        "name": "book_appointment",
        "description": "Book an appointment for the current patient. Confirm with the "
                       "user first. date=YYYY-MM-DD, time=HH:MM.",
        "parameters": {"type": "object", "properties": {
            "doctor_id": {"type": "integer"},
            "date": {"type": "string"},
            "time": {"type": "string"},
            "reason": {"type": "string"},
        }, "required": ["doctor_id", "date", "time"]}}},
    {"type": "function", "function": {
        "name": "cancel_appointment",
        "description": "Cancel one of the current patient's booked appointments.",
        "parameters": {"type": "object", "properties": {
            "appointment_id": {"type": "integer"},
        }, "required": ["appointment_id"]}}},
    {"type": "function", "function": {
        "name": "reschedule_appointment",
        "description": "Move the current patient's appointment to a new free slot.",
        "parameters": {"type": "object", "properties": {
            "appointment_id": {"type": "integer"},
            "new_date": {"type": "string"},
            "new_time": {"type": "string"},
        }, "required": ["appointment_id", "new_date", "new_time"]}}},
    {"type": "function", "function": {
        "name": "get_my_appointments",
        "description": "List the current patient's upcoming and past appointments.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "suggest_specialization",
        "description": "Map a symptom/complaint text to a doctor specialization "
                       "(technical ru/tj/en keyword match, NOT medical advice).",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"},
        }, "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "find_nearest_hospitals",
        "description": "Approved hospitals nearest to coordinates (Tajikistan only), "
                       "sorted by distance in km.",
        "parameters": {"type": "object", "properties": {
            "latitude": {"type": "number"},
            "longitude": {"type": "number"},
            "specialization": {"type": "string"},
        }, "required": ["latitude", "longitude"]}}},
]


async def _execute_tool(name: str, args: dict, patient_id: int) -> dict:
    """Dispatch a tool call — the patient id ALWAYS comes from the session."""
    try:
        if name == "find_doctors":
            return await tools.find_doctors(**args, acting_patient_id=patient_id)
        if name == "get_available_time":
            return await tools.get_available_time(**args, acting_patient_id=patient_id)
        if name == "book_appointment":
            return await tools.book_appointment(**args, acting_patient_id=patient_id)
        if name == "cancel_appointment":
            return await tools.cancel_appointment(**args, acting_patient_id=patient_id)
        if name == "reschedule_appointment":
            return await tools.reschedule_appointment(**args, acting_patient_id=patient_id)
        if name == "get_my_appointments":
            return await tools.get_my_appointments(acting_patient_id=patient_id)
        if name == "suggest_specialization":
            return await tools.suggest_specialization(**args, acting_patient_id=patient_id)
        if name == "find_nearest_hospitals":
            return await tools.find_nearest_hospitals(**args, acting_patient_id=patient_id)
        return {"error": {"code": "unknown_tool", "message": f"No such tool: {name}"}}
    except TypeError as exc:
        return {"error": {"code": "invalid_arguments", "message": str(exc)}}
    except AppError as exc:
        return exc.as_dict()


async def _groq_request(messages: list[dict]) -> dict:
    """One chat-completion call with key failover on quota/auth errors."""
    keys = settings.groq_key_list
    if not keys:
        raise AppError("ai_not_configured",
                       "No LLM API key configured. Set GROQ_API_KEYS in .env.", 503)

    last_error = "unknown"
    async with httpx.AsyncClient(timeout=60) as client:
        for key in keys:
            resp = await client.post(
                f"{settings.groq_base_url}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": settings.groq_model,
                    "messages": messages,
                    "tools": TOOL_SCHEMAS,
                    "tool_choice": "auto",
                    "temperature": 0.2,
                },
            )
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (401, 403, 429):  # bad key or rate-limited -> next key
                last_error = f"HTTP {resp.status_code}"
                continue
            detail = resp.text[:300]
            raise AppError("ai_upstream_error",
                           f"LLM provider error: HTTP {resp.status_code}. {detail}", 502)
    raise AppError("ai_unavailable",
                   f"All configured LLM keys are exhausted or invalid ({last_error}). "
                   "Try again in a minute.", 503)


async def chat(*, patient_id: int, message: str, history: list[dict] | None = None) -> dict:
    """Run one user turn: emergency pre-check, then the LLM tool loop."""
    # HARD emergency stop before any LLM involvement.
    triage = analyze(message)
    if triage.is_emergency:
        return {"reply": triage.emergency_message, "emergency": True, "tool_calls": []}

    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for m in (history or [])[-MAX_HISTORY_MESSAGES:]:
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": message})

    used_tools: list[dict] = []
    for _ in range(MAX_TOOL_ROUNDS):
        data = await _groq_request(messages)
        msg = data["choices"][0]["message"]
        tool_calls = msg.get("tool_calls")

        if not tool_calls:
            return {"reply": msg.get("content") or "", "emergency": False,
                    "tool_calls": used_tools}

        # Echo back a sanitized assistant message: some providers reject a
        # replayed assistant turn whose content is null, so coerce it to "".
        messages.append({
            "role": "assistant",
            "content": msg.get("content") or "",
            "tool_calls": tool_calls,
        })
        for call in tool_calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            result = await _execute_tool(name, args, patient_id)
            used_tools.append({"tool": name, "args": args})
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": json.dumps(result, ensure_ascii=False),
            })
            # A tool signalled an emergency -> stop the flow with the fixed message.
            if isinstance(result, dict) and result.get("emergency"):
                return {"reply": result["message"], "emergency": True,
                        "tool_calls": used_tools}

    return {
        "reply": "I couldn't finish that request — please try rephrasing it.",
        "emergency": False,
        "tool_calls": used_tools,
    }
