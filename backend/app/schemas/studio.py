"""Today's Studio response schemas."""

from __future__ import annotations

from datetime import date as date_type

from pydantic import BaseModel, Field

from app.schemas.session import SessionOut


class StudioStage(BaseModel):
    id: str
    number: int
    name: str
    min_minutes: int
    range: str
    description: str


class StudioStageProgress(BaseModel):
    stage: StudioStage
    stage_index: int
    next_stage: StudioStage | None
    progress: float = Field(ge=0, le=1)
    minutes_to_next: int
    is_max_stage: bool
    total_focus_seconds: int


class StudioTodayResponse(BaseModel):
    date: date_type
    focused_seconds: int
    break_seconds: int
    focus_sessions: int
    break_sessions: int
    sparks_earned_today: int
    lap_sparks_balance: int
    goal_seconds: int
    goal_progress: float = Field(ge=0)
    goal_met: bool
    stage: StudioStageProgress
    current_streak: int
    sessions: list[SessionOut]
