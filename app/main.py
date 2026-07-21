"""FastAPI application entry point for the AI Medical Assistant platform."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import register_error_handlers

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Backend for an AI-first medical booking platform (Tajikistan). Patients "
        "find doctors and book via natural language through MCP tools. The AI performs "
        "NO diagnosis and gives NO medical advice. Verified hospital marketplace with "
        "role-based access control."
    ),
    openapi_url=f"{settings.api_v1_prefix}/openapi.json",
)

register_error_handlers(app)


@app.get("/", tags=["health"])
async def health() -> dict:
    return {"status": "ok", "service": settings.app_name, "version": "1.0.0"}


app.include_router(api_router, prefix=settings.api_v1_prefix)
