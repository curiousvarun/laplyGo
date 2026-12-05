"""User, auth and preference schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=80)
    timezone: str = Field(default="UTC", max_length=64)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    display_name: str
    timezone: str
    is_pro: bool
    plan_type: str
    pro_expires_at: datetime | None
    lap_sparks: int
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserPublic


def _clean_audio_mix(value: dict[str, float]) -> dict[str, float]:
    if len(value) > 20:
        raise ValueError("audio_mix supports at most 20 channels.")
    cleaned: dict[str, float] = {}
    for key, raw in value.items():
        name = str(key).strip()[:40]
        if not name:
            raise ValueError("audio_mix channel names cannot be empty.")
        try:
            number = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"audio_mix.{name} must be a number between 0 and 1.") from exc
        if not 0 <= number <= 1:
            raise ValueError(f"audio_mix.{name} must be between 0 and 1.")
        cleaned[name] = round(number, 3)
    return cleaned


class UserPreferences(BaseModel):
    """Preferences stored as JSON on the user.

    ``extra="allow"`` keeps this forward compatible: newer frontend preference
    keys can be persisted without breaking older mobile clients.
    """

    model_config = ConfigDict(extra="allow")

    default_activity_id: str | None = Field(default=None, max_length=80)
    audio_mix: dict[str, float] = Field(default_factory=dict)
    studio_theme: str = Field(default="midnight-loft", max_length=40)
    daily_goal_hours: float = Field(default=4.0, ge=1, le=16)
    target_session_minutes: int = Field(default=25, ge=5, le=180)
    timezone: str = Field(default="UTC", max_length=64)

    @field_validator("audio_mix")
    @classmethod
    def validate_audio_mix(cls, value: dict[str, float]) -> dict[str, float]:
        return _clean_audio_mix(value)


class PreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    default_activity_id: str | None = Field(default=None, max_length=80)
    audio_mix: dict[str, float] | None = None
    studio_theme: str | None = Field(default=None, max_length=40)
    daily_goal_hours: float | None = Field(default=None, ge=1, le=16)
    target_session_minutes: int | None = Field(default=None, ge=5, le=180)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("audio_mix")
    @classmethod
    def validate_audio_mix(
        cls, value: dict[str, float] | None
    ) -> dict[str, float] | None:
        if value is None:
            return None
        return _clean_audio_mix(value)


class UserSummary(BaseModel):
    current_streak: int
    best_streak: int
    total_focus_seconds: int
    total_break_seconds: int
    total_sessions: int
    total_active_days: int
    today_focus_seconds: int
    today_sessions: int
    today_sparks: int


class UserFeatures(BaseModel):
    cloud_sync: bool
    unlimited_history: bool
    history_limit_days: int | None
    full_analytics: bool
    ai_insights: bool
    all_studio_themes: bool
    studio_themes: list[str]
    priority_sync: bool


class UserProfileResponse(UserPublic):
    preferences: UserPreferences
    summary: UserSummary
    features: UserFeatures
    plan: dict[str, Any]
