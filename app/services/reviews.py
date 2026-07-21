"""Reviews: filtered listing of ratings left after completed appointments."""
from __future__ import annotations

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Patient, Rating, User


def mask_name(full_name: str) -> str:
    """Privacy-preserving reviewer name: 'Aziz Rahmonov' -> 'Aziz R.'."""
    parts = full_name.split()
    if not parts:
        return "Anonymous"
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[1][0]}."


_SORTS = {
    "recent": Rating.created_at.desc(),
    "oldest": Rating.created_at.asc(),
    "score_desc": Rating.score.desc(),
    "score_asc": Rating.score.asc(),
}


async def list_reviews(
    db: AsyncSession,
    *,
    doctor_id: int | None = None,
    hospital_id: int | None = None,
    min_score: int | None = None,
    has_comment: bool = False,
    sort: str = "recent",
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[dict], int]:
    """Return (reviews, total) for a doctor or hospital, with filters."""
    stmt = (
        select(Rating, User.full_name, Patient.id)
        .join(Patient, Rating.patient_id == Patient.id)
        .join(User, Patient.user_id == User.id)
    )
    if doctor_id is not None:
        stmt = stmt.where(Rating.doctor_id == doctor_id)
    if hospital_id is not None:
        stmt = stmt.where(Rating.hospital_id == hospital_id)
    if min_score is not None:
        stmt = stmt.where(Rating.score >= min_score)
    if has_comment:
        stmt = stmt.where(
            and_(Rating.comment.is_not(None), func.length(func.trim(Rating.comment)) > 0)
        )

    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    order = _SORTS.get(sort, Rating.created_at.desc())
    rows = (await db.execute(stmt.order_by(order).offset(offset).limit(limit))).all()

    reviews = [
        {
            "id": r.id,
            "doctor_id": r.doctor_id,
            "hospital_id": r.hospital_id,
            "score": r.score,
            "comment": r.comment,
            "reviewer": mask_name(full_name),
            "created_at": r.created_at,
        }
        for r, full_name, _pid in rows
    ]
    return reviews, total
