"""Session persistence, Spark awarding and idempotent offline sync."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date as date_type
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_build import DailyBuild
from app.models.focus_session import FocusSession
from app.models.user import User
from app.schemas.session import SessionCreate
from app.services import entitlements
from app.services.daily import rebuild_daily_build, record_session_in_daily_build
from app.services.sparks import calculate_sparks
from app.utils.time import local_date_for, local_today

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RecordResult:
    session: FocusSession
    created: bool
    duplicate: bool
    sparks_awarded: int
    lap_sparks_balance: int


def _build_session(user: User, payload: SessionCreate) -> FocusSession:
    completed_at = payload.completed_at
    session_date = payload.session_date or local_date_for(
        completed_at, user.timezone
    )
    sparks = (
        calculate_sparks(payload.focused_seconds)
        if payload.session_type == "focus"
        else 0
    )

    return FocusSession(
        user_id=user.id,
        session_uuid=payload.session_uuid,
        run_id=payload.run_id,
        session_type=payload.session_type,
        mode=payload.mode,
        activity_name=payload.activity_name,
        activity_id=payload.activity_id,
        activity_emoji=payload.activity_emoji,
        activity_color=payload.activity_color,
        intention_note=payload.intention_note,
        summary_note=payload.summary_note,
        focused_seconds=payload.focused_seconds or 0,
        break_seconds=payload.break_seconds or 0,
        laps=payload.laps or [],
        session_date=session_date,
        started_at=payload.started_at,
        completed_at=completed_at,
        sparks_awarded=sparks,
    )


async def _award_sparks(db: AsyncSession, user: User, amount: int) -> int:
    if amount <= 0:
        return int(user.lap_sparks or 0)

    result = await db.execute(
        update(User)
        .where(User.id == user.id)
        .values(lap_sparks=User.lap_sparks + amount)
        .returning(User.lap_sparks)
    )
    balance = int(result.scalar_one())
    await db.refresh(user, attribute_names=["lap_sparks"])
    return balance


async def record_session(
    db: AsyncSession,
    *,
    user: User,
    payload: SessionCreate,
) -> RecordResult:
    """Persist one session exactly once and award Sparks server-side."""

    existing = await db.scalar(
        select(FocusSession).where(
            FocusSession.user_id == user.id,
            FocusSession.session_uuid == payload.session_uuid,
        )
    )
    if existing is not None:
        return RecordResult(
            session=existing,
            created=False,
            duplicate=True,
            sparks_awarded=0,
            lap_sparks_balance=int(user.lap_sparks or 0),
        )

    session = _build_session(user, payload)

    try:
        async with db.begin_nested():
            db.add(session)
            await db.flush()
    except IntegrityError:
        # Another request inserted the same client UUID between our SELECT and
        # INSERT. The unique constraint is the source of truth for idempotency.
        existing = await db.scalar(
            select(FocusSession).where(
                FocusSession.user_id == user.id,
                FocusSession.session_uuid == payload.session_uuid,
            )
        )
        if existing is None:
            raise
        return RecordResult(
            session=existing,
            created=False,
            duplicate=True,
            sparks_awarded=0,
            lap_sparks_balance=int(user.lap_sparks or 0),
        )

    balance = await _award_sparks(db, user, session.sparks_awarded)
    await record_session_in_daily_build(db, user_id=user.id, session=session)
    await db.flush()

    return RecordResult(
        session=session,
        created=True,
        duplicate=False,
        sparks_awarded=session.sparks_awarded,
        lap_sparks_balance=balance,
    )


def _validation_message(exc: ValidationError) -> str:
    messages: list[str] = []
    for error in exc.errors()[:3]:
        location = ".".join(str(part) for part in error.get("loc", ()))
        message = error.get("msg", "Invalid value")
        messages.append(f"{location}: {message}" if location else message)
    return "; ".join(messages) or "Invalid session payload."


async def record_sync_batch(
    db: AsyncSession,
    *,
    user: User,
    raw_sessions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Synchronise a batch, keeping per-item success/duplicate/error results."""

    results: list[dict[str, Any]] = []

    for index, raw in enumerate(raw_sessions):
        try:
            payload = SessionCreate.model_validate(raw)
        except ValidationError as exc:
            results.append(
                {
                    "index": index,
                    "session_uuid": (
                        str(raw.get("session_uuid") or raw.get("id") or "")
                        or None
                    ),
                    "status": "error",
                    "session": None,
                    "sparks_awarded": 0,
                    "lap_sparks_balance": int(user.lap_sparks or 0),
                    "error": _validation_message(exc),
                }
            )
            continue

        try:
            async with db.begin_nested():
                record = await record_session(db, user=user, payload=payload)
        except Exception:  # noqa: BLE001 - one bad item must not kill a batch
            logger.exception("Failed to sync session %s", payload.session_uuid)
            try:
                await db.refresh(user, attribute_names=["lap_sparks"])
            except Exception:  # pragma: no cover - best effort state repair
                pass
            results.append(
                {
                    "index": index,
                    "session_uuid": payload.session_uuid,
                    "status": "error",
                    "session": None,
                    "sparks_awarded": 0,
                    "lap_sparks_balance": int(user.lap_sparks or 0),
                    "error": "Could not save this session. Please retry it.",
                }
            )
            continue

        results.append(
            {
                "index": index,
                "session_uuid": payload.session_uuid,
                "status": "created" if record.created else "duplicate",
                "session": record.session,
                "sparks_awarded": record.sparks_awarded,
                "lap_sparks_balance": record.lap_sparks_balance,
                "error": None,
            }
        )

    return results


async def list_sessions(
    db: AsyncSession,
    *,
    user: User,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    activity: str | None = None,
    session_type: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List sessions while enforcing the Free 7-day history window."""

    pro = entitlements.is_pro_active(user)
    history_limited = not pro
    if not pro:
        free_start = local_today(user.timezone) - timedelta(
            days=entitlements.FREE_HISTORY_DAYS - 1
        )
        date_from = (
            max(date_from, free_start) if date_from is not None else free_start
        )

    conditions = [FocusSession.user_id == user.id]
    if date_from is not None:
        conditions.append(FocusSession.session_date >= date_from)
    if date_to is not None:
        conditions.append(FocusSession.session_date <= date_to)
    if activity:
        conditions.append(FocusSession.activity_name.ilike(f"%{activity.strip()}%"))
    if session_type in {"focus", "break"}:
        conditions.append(FocusSession.session_type == session_type)

    total = int(
        await db.scalar(
            select(func.count()).select_from(FocusSession).where(*conditions)
        )
        or 0
    )

    safe_limit = max(1, min(int(limit), 500))
    safe_offset = max(0, int(offset))

    rows = (
        await db.scalars(
            select(FocusSession)
            .where(*conditions)
            .order_by(FocusSession.completed_at.desc(), FocusSession.created_at.desc())
            .limit(safe_limit)
            .offset(safe_offset)
        )
    ).all()

    return {
        "items": list(rows),
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
        "history_limited": history_limited,
        "history_limit_days": (
            entitlements.FREE_HISTORY_DAYS if history_limited else None
        ),
    }


async def get_sessions_for_dates(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    dates: list[date_type],
) -> list[FocusSession]:
    if not dates:
        return []
    return list(
        (
            await db.scalars(
                select(FocusSession)
                .where(
                    FocusSession.user_id == user_id,
                    FocusSession.session_date.in_(dates),
                )
                .order_by(FocusSession.completed_at.asc())
            )
        ).all()
    )


async def delete_session(
    db: AsyncSession,
    *,
    user: User,
    session_uuid: str,
) -> bool:
    """Delete one synced record and repair its daily rollup.

    Spark balances are intentionally not clawed back: Sparks are already-earned
    progress, and deleting a log should never produce a negative balance.
    """

    session = await db.scalar(
        select(FocusSession).where(
            FocusSession.user_id == user.id,
            FocusSession.session_uuid == session_uuid,
        )
    )
    if session is None:
        return False

    build_date = session.session_date
    await db.delete(session)
    await db.flush()

    build = await rebuild_daily_build(
        db, user_id=user.id, build_date=build_date
    )
    if (
        build.focused_seconds == 0
        and build.break_seconds == 0
        and build.focus_session_count == 0
        and build.break_session_count == 0
    ):
        await db.delete(build)
        await db.flush()
    return True


async def clear_sessions(db: AsyncSession, *, user: User) -> int:
    """Delete all synced sessions and daily rollups for one user."""

    total = int(
        await db.scalar(
            select(func.count())
            .select_from(FocusSession)
            .where(FocusSession.user_id == user.id)
        )
        or 0
    )
    await db.execute(delete(FocusSession).where(FocusSession.user_id == user.id))
    await db.execute(delete(DailyBuild).where(DailyBuild.user_id == user.id))
    await db.flush()
    return total

