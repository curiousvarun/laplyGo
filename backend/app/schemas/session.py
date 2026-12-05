"""Session input/output schemas, including the offline sync shape."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date as date_type
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    model_validator,
)

from app.utils.time import ensure_aware, parse_timestamp, utcnow

MAX_SESSION_SECONDS = 24 * 60 * 60


class SessionCreate(BaseModel):
    """A completed focus or break record.

    The aliases intentionally accept the Shape already used by the LaplyGo
    frontend (``id``, ``type``, ``presetLabel``, ``durationMs``, ``startTime``)
    while keeping a clean canonical API.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        str_strip_whitespace=True,
    )

    session_uuid: str = Field(
        min_length=1,
        max_length=128,
        validation_alias=AliasChoices("session_uuid", "id"),
    )
    run_id: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("run_id", "sessionId"),
    )
    session_type: Literal["focus", "break"] = Field(
        default="focus",
        validation_alias=AliasChoices("session_type", "type"),
    )
    mode: str = Field(default="stopwatch", max_length=32)

    activity_name: str = Field(
        default="Focus",
        max_length=80,
        validation_alias=AliasChoices("activity_name", "presetLabel", "subject"),
    )
    activity_id: str | None = Field(
        default=None,
        max_length=80,
        validation_alias=AliasChoices("activity_id", "presetId"),
    )
    activity_emoji: str | None = Field(
        default=None,
        max_length=16,
        validation_alias=AliasChoices("activity_emoji", "presetEmoji"),
    )
    activity_color: str | None = Field(
        default=None,
        max_length=16,
        validation_alias=AliasChoices("activity_color", "presetColor"),
    )

    intention_note: str | None = Field(default=None, max_length=2000)
    summary_note: str | None = Field(default=None, max_length=4000)

    focused_seconds: int | None = Field(
        default=None, ge=0, le=MAX_SESSION_SECONDS
    )
    break_seconds: int | None = Field(default=None, ge=0, le=MAX_SESSION_SECONDS)
    duration_ms: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("duration_ms", "durationMs"),
    )

    session_date: date_type | None = Field(
        default=None,
        validation_alias=AliasChoices("session_date", "date"),
    )
    started_at: datetime | None = Field(
        default=None,
        validation_alias=AliasChoices("started_at", "startTime"),
    )
    completed_at: datetime | None = Field(
        default=None,
        validation_alias=AliasChoices("completed_at", "endTime"),
    )

    laps: list[dict[str, Any]] = Field(default_factory=list, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def normalise_frontend_shape(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data

        raw = dict(data)
        raw.setdefault("session_uuid", raw.get("id"))
        raw.setdefault("run_id", raw.get("sessionId"))
        raw.setdefault("session_type", raw.get("type", "focus"))

        if "presetLabel" in raw and "activity_name" not in raw:
            raw["activity_name"] = raw["presetLabel"]
        if "presetId" in raw and "activity_id" not in raw:
            raw["activity_id"] = raw["presetId"]
        if "presetEmoji" in raw and "activity_emoji" not in raw:
            raw["activity_emoji"] = raw["presetEmoji"]
        if "presetColor" in raw and "activity_color" not in raw:
            raw["activity_color"] = raw["presetColor"]
        if "durationMs" in raw and "duration_ms" not in raw:
            raw["duration_ms"] = raw["durationMs"]
        if "date" in raw and "session_date" not in raw:
            raw["session_date"] = raw["date"]

        for canonical, aliases in (
            ("started_at", ("startTime", "started_at")),
            ("completed_at", ("endTime", "completed_at")),
        ):
            for key in aliases:
                if key not in raw:
                    continue
                value = raw[key]
                parsed = parse_timestamp(value)
                if parsed is None and value not in (None, ""):
                    raise ValueError(f"{canonical} must be an ISO timestamp or epoch value.")
                raw[canonical] = parsed
                break

        return raw

    @model_validator(mode="after")
    def validate_durations(self) -> "SessionCreate":
        focused = self.focused_seconds
        breaks = self.break_seconds

        if focused is None and breaks is None and self.duration_ms is not None:
            seconds = max(0, int(round(self.duration_ms / 1000)))
            if self.session_type == "break":
                breaks = seconds
            else:
                focused = seconds

        focused = focused or 0
        breaks = breaks or 0

        if focused == 0 and breaks == 0:
            raise ValueError("A session must include focused_seconds or break_seconds.")
        if self.session_type == "break" and focused > 0:
            raise ValueError("Break sessions cannot award focused_seconds.")
        if self.session_type == "focus" and focused == 0:
            raise ValueError("Focus sessions require focused_seconds greater than zero.")

        self.focused_seconds = focused
        self.break_seconds = breaks

        if not self.activity_name:
            self.activity_name = "Focus" if self.session_type == "focus" else "Break"

        total_seconds = focused + breaks
        if self.completed_at is None and self.started_at is not None:
            self.completed_at = self.started_at
        if self.completed_at is None:
            self.completed_at = utcnow()
        self.completed_at = ensure_aware(self.completed_at)

        if self.started_at is None:
            self.started_at = self.completed_at - timedelta(seconds=total_seconds)
        else:
            self.started_at = ensure_aware(self.started_at)

        if self.completed_at < self.started_at:
            raise ValueError("completed_at cannot be earlier than started_at.")

        return self


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_uuid: str
    run_id: str | None
    session_type: str
    mode: str
    activity_name: str
    activity_id: str | None
    activity_emoji: str | None
    activity_color: str | None
    intention_note: str | None
    summary_note: str | None
    focused_seconds: int
    break_seconds: int
    session_date: date_type
    started_at: datetime | None
    completed_at: datetime
    sparks_awarded: int
    laps: list[dict[str, Any]]
    created_at: datetime

    @field_serializer("started_at", "completed_at", "created_at")
    def serialise_datetimes(self, value: datetime | None) -> datetime | None:
        return ensure_aware(value) if value is not None else None


class SessionCreateResult(BaseModel):
    created: bool
    duplicate: bool
    session: SessionOut
    sparks_awarded: int
    lap_sparks_balance: int
    message: str


class SessionSyncRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    sessions: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=500,
        validation_alias=AliasChoices("sessions", "items"),
    )


class SessionSyncItemResult(BaseModel):
    index: int
    session_uuid: str | None = None
    status: Literal["created", "duplicate", "error"]
    session: SessionOut | None = None
    sparks_awarded: int = 0
    lap_sparks_balance: int
    error: str | None = None


class SessionSyncResponse(BaseModel):
    created: int
    duplicates: int
    errors: int
    results: list[SessionSyncItemResult]
    lap_sparks_balance: int


class SessionListResponse(BaseModel):
    items: list[SessionOut]
    total: int
    limit: int
    offset: int
    history_limited: bool
    history_limit_days: int | None
