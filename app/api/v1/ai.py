"""AI chat endpoint — the natural-language booking interface.

Patient-only: the authenticated patient's id scopes every tool the model
calls. Unauthenticated users get 401 (register/login to book)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.deps import get_current_patient
from app.core.ratelimit import booking_rate_limit
from app.models import Patient
from app.services.ai_chat import chat

router = APIRouter(prefix="/ai", tags=["ai assistant"])


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)


class ToolCallOut(BaseModel):
    tool: str
    args: dict


class ChatResponse(BaseModel):
    reply: str
    emergency: bool
    tool_calls: list[ToolCallOut]


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(booking_rate_limit)])
async def ai_chat(
    payload: ChatRequest,
    patient: Patient = Depends(get_current_patient),
) -> ChatResponse:
    result = await chat(
        patient_id=patient.id,
        message=payload.message,
        history=[m.model_dump() for m in payload.history],
    )
    return ChatResponse(**result)
