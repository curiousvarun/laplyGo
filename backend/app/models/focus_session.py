"""Individual focus/break session records."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.utils.time import utcnow

if TYPE_CHECKING:
    from app.models.user import User


class FocusSession(Base):
    __tablename__ = "focus_sessions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "session_uuid",
            name="uq_focus_sessions_user_session_uuid",
        ),
        Index("ix_focus_sessions_user_date", "user_id", "session_date"),
        CheckConstraint("session_type IN ('focus', 'break')", name="session_type_valid"),
        CheckConstraint("focused_seconds >= 0", name="focused_seconds_non_negative"),
        CheckConstraint("break_seconds >= 0", name="break_seconds_non_negative"),
        CheckConstraint("sparks_awarded >= 0", name="sparks_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    # Client-generated identifier used for idempotent offline sync.
    session_uuid: Mapped[str] = mapped_column(String(128), nullable=False)
    # Groups focus intervals and breaks that belonged to one timer run.
    run_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    session_type: Mapped[str] = mapped_column(
        String(16), default="focus", server_default="focus", nullable=False
    )
    mode: Mapped[str] = mapped_column(
        String(32), default="stopwatch", server_default="stopwatch", nullable=False
    )

    activity_name: Mapped[str] = mapped_column(
        String(80), default="Focus", server_default="Focus", nullable=False
    )
    activity_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    activity_emoji: Mapped[str | None] = mapped_column(String(16), nullable=True)
    activity_color: Mapped[str | None] = mapped_column(String(16), nullable=True)

    intention_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    focused_seconds: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    break_seconds: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )

    laps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, server_default=text("'[]'"), nullable=False
    )

    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    sparks_awarded: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )

    user: Mapped["User"] = relationship(back_populates="sessions")
