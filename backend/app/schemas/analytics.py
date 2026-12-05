"""Analytics summary schemas."""

from __future__ import annotations

from datetime import date as date_type
from typing import Literal

from pydantic import BaseModel, Field


class ActivityBreakdownItem(BaseModel):
    activity_id: str | None
    label: str
    color: str | None
    emoji: str | None
    focused_seconds: int
    session_count: int
    share: float = Field(ge=0, le=1)


class DailyFocusPoint(BaseModel):
    date: date_type
    focused_seconds: int
    break_seconds: int
    session_count: int


class AnalyticsSummaryResponse(BaseModel):
    scope: Literal["last_7_days", "all_time"]
    window_days: int | None
    history_limited: bool
    total_focus_seconds: int
    total_break_seconds: int
    total_sessions: int
    total_runs: int
    active_days: int
    current_streak: int
    best_streak: int
    average_run_seconds: int
    longest_session_seconds: int
    focus_to_break_ratio: float | None
    focus_to_break_label: str
    weekly_focus_seconds: int
    top_activities: list[ActivityBreakdownItem]
    daily: list[DailyFocusPoint]
