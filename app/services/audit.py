"""Audit logging service — records AI tool calls and admin decisions."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


async def log_action(
    db: AsyncSession,
    *,
    action: str,
    actor_user_id: int | None = None,
    entity: str | None = None,
    entity_id: int | None = None,
    payload: dict | None = None,
) -> AuditLog:
    """Add an audit entry to the session (caller commits with its transaction)."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        entity=entity,
        entity_id=entity_id,
        payload_json=payload,
    )
    db.add(entry)
    return entry
