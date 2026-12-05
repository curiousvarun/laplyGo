"""Permanent archive response schemas."""

from __future__ import annotations

from datetime import date as date_type

from pydantic import BaseModel, Field

from app.schemas.session import SessionOut
from app.schemas.studio import StudioStageProgress


class ArchiveDay(BaseModel):
    date: date_type
    focused_seconds: int
    break_seconds: int
    sparks_earned: int
    focus_sessions: int
    break_sessions: int
    stage: StudioStageProgress
    sessions: list[SessionOut] = Field(default_factory=list)


class ArchiveResponse(BaseModel):
    days: list[ArchiveDay]
    total_days: int
    returned_days: int
    limit: int
    offset: int
    has_more: bool
    history_limited: bool
    history_limit_days: int | None
    locked_days: int
    oldest_available_date: date_type | None
    message: str
