"""Daily Studio rollups, stages and progression."""

from __future__ import annotations

import math
import uuid
from datetime import date as date_type
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_build import DailyBuild
from app.models.focus_session import FocusSession

STUDIO_STAGES: tuple[dict[str, Any], ...] = (
    {
        "id": "quiet-foundation",
        "number": 1,
        "name": "Quiet Foundation",
        "min_minutes": 0,
        "range": "0-15m",
        "description": (
            "A blueprint, a bare desk, and a window full of stars. "
            "Every studio starts here."
        ),
    },
    {
        "id": "desk-ignited",
        "number": 2,
        "name": "Desk Ignited",
        "min_minutes": 15,
        "range": "15-45m",
        "description": (
            "The lamp warms the desk and the monitor wakes with your first "
            "lines of work."
        ),
    },
    {
        "id": "in-the-zone",
        "number": 3,
        "name": "In The Zone",
        "min_minutes": 45,
        "range": "45m-2h",
        "description": (
            "Coffee steam, a real keyboard, and ambient light pooling across "
            "the wall."
        ),
    },
    {
        "id": "midnight-sanctuary",
        "number": 4,
        "name": "Midnight Sanctuary",
        "min_minutes": 120,
        "range": "2-5h",
        "description": (
            "Books fill the shelf, a monstera leans into the window, and the "
            "horizon begins to glow."
        ),
    },
    {
        "id": "skyline-loft",
        "number": 5,
        "name": "The Skyline Loft",
        "min_minutes": 300,
        "range": "5h+",
        "description": (
            "The full loft opens: dual screens, string lights, a record player, "
            "and a sleeping companion."
        ),
    },
)


def get_stage_progress(focused_seconds: int) -> dict[str, Any]:
    seconds = max(0, int(focused_seconds))
    total_minutes = seconds / 60

    stage_index = 0
    for index, stage in enumerate(STUDIO_STAGES):
        if total_minutes >= stage["min_minutes"]:
            stage_index = index

    stage = STUDIO_STAGES[stage_index]
    next_stage = (
        STUDIO_STAGES[stage_index + 1]
        if stage_index + 1 < len(STUDIO_STAGES)
        else None
    )

    stage_start_seconds = stage["min_minutes"] * 60
    if next_stage is None:
        progress = 1.0
        minutes_to_next = 0
    else:
        stage_end_seconds = next_stage["min_minutes"] * 60
        span = max(1, stage_end_seconds - stage_start_seconds)
        progress = min(1.0, max(0.0, (seconds - stage_start_seconds) / span))
        minutes_to_next = max(
            0, math.ceil((stage_end_seconds - seconds) / 60)
        )

    return {
        "stage": dict(stage),
        "stage_index": stage_index,
        "next_stage": dict(next_stage) if next_stage else None,
        "progress": round(progress, 4),
        "minutes_to_next": minutes_to_next,
        "is_max_stage": next_stage is None,
        "total_focus_seconds": seconds,
    }


def _dialect_name(db: AsyncSession) -> str:
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else "postgresql"


async def record_session_in_daily_build(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session: FocusSession,
) -> DailyBuild | None:
    """Atomically add a just-saved session to its day's permanent rollup."""

    focus_increment = session.focused_seconds if session.session_type == "focus" else 0
    break_increment = session.break_seconds if session.session_type == "break" else 0
    focus_count = 1 if session.session_type == "focus" else 0
    break_count = 1 if session.session_type == "break" else 0

    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user_id": user_id,
        "build_date": session.session_date,
        "focused_seconds": focus_increment,
        "break_seconds": break_increment,
        "focus_session_count": focus_count,
        "break_session_count": break_count,
        "sparks_earned": session.sparks_awarded,
        "stage_id": get_stage_progress(focus_increment)["stage"]["id"],
    }

    dialect = _dialect_name(db)
    if dialect == "postgresql":
        statement = pg_insert(DailyBuild).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["user_id", "build_date"],
            set_={
                "focused_seconds": DailyBuild.focused_seconds
                + values["focused_seconds"],
                "break_seconds": DailyBuild.break_seconds + values["break_seconds"],
                "focus_session_count": DailyBuild.focus_session_count
                + values["focus_session_count"],
                "break_session_count": DailyBuild.break_session_count
                + values["break_session_count"],
                "sparks_earned": DailyBuild.sparks_earned + values["sparks_earned"],
                "updated_at": func.now(),
            },
        )
        await db.execute(statement)
    elif dialect == "sqlite":
        statement = sqlite_insert(DailyBuild).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=["user_id", "build_date"],
            set_={
                "focused_seconds": DailyBuild.focused_seconds
                + values["focused_seconds"],
                "break_seconds": DailyBuild.break_seconds + values["break_seconds"],
                "focus_session_count": DailyBuild.focus_session_count
                + values["focus_session_count"],
                "break_session_count": DailyBuild.break_session_count
                + values["break_session_count"],
                "sparks_earned": DailyBuild.sparks_earned + values["sparks_earned"],
                "updated_at": func.now(),
            },
        )
        await db.execute(statement)
    else:  # pragma: no cover - fallback for other SQL dialects
        build = await db.scalar(
            select(DailyBuild).where(
                DailyBuild.user_id == user_id,
                DailyBuild.build_date == session.session_date,
            )
        )
        if build is None:
            build = DailyBuild(**values)
            db.add(build)
        else:
            build.focused_seconds += focus_increment
            build.break_seconds += break_increment
            build.focus_session_count += focus_count
            build.break_session_count += break_count
            build.sparks_earned += session.sparks_awarded
        await db.flush()

    build = await db.scalar(
        select(DailyBuild)
        .where(
            DailyBuild.user_id == user_id,
            DailyBuild.build_date == session.session_date,
        )
        .execution_options(populate_existing=True)
    )
    if build is not None:
        build.stage_id = get_stage_progress(build.focused_seconds)["stage"]["id"]
        await db.flush()
    return build


async def rebuild_daily_build(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    build_date: date_type,
) -> DailyBuild:
    """Recompute a day's rollup from its session rows (repair/admin helper)."""

    row = (
        await db.execute(
            select(
                func.coalesce(func.sum(FocusSession.focused_seconds), 0),
                func.coalesce(func.sum(FocusSession.break_seconds), 0),
                func.coalesce(
                    func.sum(case((FocusSession.session_type == "focus", 1), else_=0)),
                    0,
                ),
                func.coalesce(
                    func.sum(case((FocusSession.session_type == "break", 1), else_=0)),
                    0,
                ),
                func.coalesce(func.sum(FocusSession.sparks_awarded), 0),
            ).where(
                FocusSession.user_id == user_id,
                FocusSession.session_date == build_date,
            )
        )
    ).one()

    focused_seconds, break_seconds, focus_count, break_count, sparks = (
        int(row[0] or 0),
        int(row[1] or 0),
        int(row[2] or 0),
        int(row[3] or 0),
        int(row[4] or 0),
    )

    build = await db.scalar(
        select(DailyBuild)
        .where(
            DailyBuild.user_id == user_id,
            DailyBuild.build_date == build_date,
        )
        .execution_options(populate_existing=True)
    )
    if build is None:
        build = DailyBuild(user_id=user_id, build_date=build_date)
        db.add(build)

    build.focused_seconds = focused_seconds
    build.break_seconds = break_seconds
    build.focus_session_count = focus_count
    build.break_session_count = break_count
    build.sparks_earned = sparks
    build.stage_id = get_stage_progress(focused_seconds)["stage"]["id"]
    await db.flush()
    return build


async def get_daily_build(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    build_date: date_type,
) -> DailyBuild | None:
    return await db.scalar(
        select(DailyBuild).where(
            DailyBuild.user_id == user_id,
            DailyBuild.build_date == build_date,
        )
    )


async def ensure_daily_build(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    build_date: date_type,
) -> DailyBuild:
    build = await get_daily_build(db, user_id=user_id, build_date=build_date)
    if build is not None:
        return build

    session_count = await db.scalar(
        select(func.count())
        .select_from(FocusSession)
        .where(
            FocusSession.user_id == user_id,
            FocusSession.session_date == build_date,
        )
    )
    if session_count:
        return await rebuild_daily_build(db, user_id=user_id, build_date=build_date)

    # Return a transient zeroed build; callers only read its values.
    return DailyBuild(
        user_id=user_id,
        build_date=build_date,
        focused_seconds=0,
        break_seconds=0,
        focus_session_count=0,
        break_session_count=0,
        sparks_earned=0,
        stage_id=STUDIO_STAGES[0]["id"],
    )
