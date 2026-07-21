"""Review (public rating) schema."""
from __future__ import annotations

import datetime as dt

from pydantic import BaseModel


class ReviewOut(BaseModel):
    id: int
    doctor_id: int
    hospital_id: int
    score: int
    comment: str | None = None
    reviewer: str
    created_at: dt.datetime
