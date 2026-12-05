"""Analytics, streaks, Today's Studio and the permanent archive."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date as date_type
from datetime import timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.daily_build import DailyBuild
from app.models.focus_session import FocusSession
from app.models.user import User
from app.services import entitlements
from app.services.daily import (
    ensure_daily_build,
    get_stage_progress,
)
from app.services.preferences import daily_goal_seconds, merge_preferences
from app.services.sessions import get_sessions_for_dates
from app.utils.time import local_today


def _compute_streaks(day_keys: Iterable[date_type], today: date_type) -> tuple[int, int]:
    days = set(day_keys)
    if not days:
        return 0, 0

    cursor = today
    if cursor not in days:
        cursor -= timedelta(days=1)

    current = 0
    while cursor in days:
        current += 1
        cursor -= timedelta(days=1)

    best = 0
    run = 0
    previous: date_type | None = None
    for key in sorted(days):
        if previous is not None and key == previous + timedelta(days=1):
            run += 1
        else:
            run = 1
        best = max(best, run)
        previous = key

    return current, best


async def get_streaks(db: AsyncSession, user: User) -> tuple[int, int]:
    rows = await db.scalars(
        select(DailyBuild.build_date)
        .where(
            DailyBuild.user_id == user.id,
            DailyBuild.focused_seconds > 0,
        )
        .order_by(DailyBuild.build_date.asc())
    )
    return _compute_streaks(list(rows.all()), local_today(user.timezone))


async def get_user_summary(db: AsyncSession, user: User) -> dict[str, Any]:
    today = local_today(user.timezone)
    today_build = await ensure_daily_build(
        db, user_id=user.id, build_date=today
    )

    totals = (
        await db.execute(
            select(
                func.coalesce(func.sum(DailyBuild.focused_seconds), 0),
                func.coalesce(func.sum(DailyBuild.break_seconds), 0),
                func.coalesce(func.sum(DailyBuild.focus_session_count), 0),
                func.coalesce(
                    func.sum(
                        case((DailyBuild.focused_seconds > 0, 1), else_=0)
                    ),
                    0,
                ),
            ).where(DailyBuild.user_id == user.id)
        )
    ).one()

    current, best = await get_streaks(db, user)

    return {
        "current_streak": current,
        "best_streak": best,
        "total_focus_seconds": int(totals[0] or 0),
        "total_break_seconds": int(totals[1] or 0),
        "total_sessions": int(totals[2] or 0),
        "total_active_days": int(totals[3] or 0),
        "today_focus_seconds": int(today_build.focused_seconds or 0),
        "today_sessions": int(today_build.focus_session_count or 0),
        "today_sparks": int(today_build.sparks_earned or 0),
    }


async def get_studio_today(db: AsyncSession, user: User) -> dict[str, Any]:
    today = local_today(user.timezone)
    build = await ensure_daily_build(db, user_id=user.id, build_date=today)

    sessions = list(
        (
            await db.scalars(
                select(FocusSession)
                .where(
                    FocusSession.user_id == user.id,
                    FocusSession.session_date == today,
                )
                .order_by(
                    FocusSession.completed_at.desc(),
                    FocusSession.created_at.desc(),
                )
            )
        ).all()
    )

    prefs = merge_preferences(user.preferences)
    goal = daily_goal_seconds(prefs)
    focused = int(build.focused_seconds or 0)
    current_streak, _ = await get_streaks(db, user)

    return {
        "date": today,
        "focused_seconds": focused,
        "break_seconds": int(build.break_seconds or 0),
        "focus_sessions": int(build.focus_session_count or 0),
        "break_sessions": int(build.break_session_count or 0),
        "sparks_earned_today": int(build.sparks_earned or 0),
        "lap_sparks_balance": int(user.lap_sparks or 0),
        "goal_seconds": goal,
        "goal_progress": (focused / goal) if goal > 0 else 0.0,
        "goal_met": goal > 0 and focused >= goal,
        "stage": get_stage_progress(focused),
        "current_streak": current_streak,
        "sessions": sessions,
    }


async def get_archive(
    db: AsyncSession,
    *,
    user: User,
    limit: int = 30,
    offset: int = 0,
) -> dict[str, Any]:
    pro = entitlements.is_pro_active(user)
    limit_days = entitlements.FREE_HISTORY_DAYS if not pro else None

    total_days = int(
        await db.scalar(
            select(func.count())
            .select_from(DailyBuild)
            .where(DailyBuild.user_id == user.id)
        )
        or 0
    )

    safe_limit = max(1, min(int(limit), 100))
    safe_offset = max(0, int(offset))

    if not pro:
        safe_limit = min(safe_limit, entitlements.FREE_HISTORY_DAYS)
        safe_offset = min(safe_offset, entitlements.FREE_HISTORY_DAYS - 1)

    builds = list(
        (
            await db.scalars(
                select(DailyBuild)
                .where(DailyBuild.user_id == user.id)
                .order_by(DailyBuild.build_date.desc())
                .limit(safe_limit)
                .offset(safe_offset)
            )
        ).all()
    )

    dates = [build.build_date for build in builds]
    sessions = await get_sessions_for_dates(db, user_id=user.id, dates=dates)
    sessions_by_date: dict[date_type, list[FocusSession]] = {day: [] for day in dates}
    for session in sessions:
        sessions_by_date.setdefault(session.session_date, []).append(session)

    days: list[dict[str, Any]] = []
    for build in builds:
        days.append(
            {
                "date": build.build_date,
                "focused_seconds": int(build.focused_seconds or 0),
                "break_seconds": int(build.break_seconds or 0),
                "sparks_earned": int(build.sparks_earned or 0),
                "focus_sessions": int(build.focus_session_count or 0),
                "break_sessions": int(build.break_session_count or 0),
                "stage": get_stage_progress(int(build.focused_seconds or 0)),
                "sessions": sessions_by_date.get(build.build_date, []),
            }
        )

    available_total = (
        min(total_days, entitlements.FREE_HISTORY_DAYS) if not pro else total_days
    )
    locked_days = max(0, total_days - entitlements.FREE_HISTORY_DAYS) if not pro else 0
    has_more = (
        safe_offset + len(builds) < total_days
        if pro
        else safe_offset + len(builds) < available_total
    )
    oldest = builds[-1].build_date if builds else None

    if not pro and locked_days > 0:
        message = (
            f"Showing your last {entitlements.FREE_HISTORY_DAYS} days. "
            f"{locked_days} older day(s) are locked behind LaplyGo Pro."
        )
    elif has_more:
        message = "Older archive days are available with pagination."
    else:
        message = "Your full archive is up to date."

    return {
        "days": days,
        "total_days": total_days,
        "returned_days": len(days),
        "limit": safe_limit,
        "offset": safe_offset,
        "has_more": has_more,
        "history_limited": not pro,
        "history_limit_days": limit_days,
        "locked_days": locked_days,
        "oldest_available_date": oldest,
        "message": message,
    }


async def get_analytics_summary(db: AsyncSession, user: User) -> dict[str, Any]:
    pro = entitlements.is_pro_active(user)
    today = local_today(user.timezone)
    window_start = None if pro else today - timedelta(
        days=entitlements.FREE_HISTORY_DAYS - 1
    )

    build_conditions = [DailyBuild.user_id == user.id]
    if window_start is not None:
        build_conditions.append(DailyBuild.build_date >= window_start)

    totals = (
        await db.execute(
            select(
                func.coalesce(func.sum(DailyBuild.focused_seconds), 0),
                func.coalesce(func.sum(DailyBuild.break_seconds), 0),
                func.coalesce(func.sum(DailyBuild.focus_session_count), 0),
                func.count(DailyBuild.id),
            ).where(*build_conditions)
        )
    ).one()

    total_focus = int(totals[0] or 0)
    total_break = int(totals[1] or 0)
    total_sessions = int(totals[2] or 0)
    active_days = int(totals[3] or 0)

    session_conditions = [FocusSession.user_id == user.id]
    if window_start is not None:
        session_conditions.append(FocusSession.session_date >= window_start)

    run_expr = func.coalesce(FocusSession.run_id, FocusSession.session_uuid)
    run_summary = (
        await db.execute(
            select(
                func.count(func.distinct(run_expr)),
                func.coalesce(func.max(FocusSession.focused_seconds), 0),
            ).where(
                *session_conditions,
                FocusSession.session_type == "focus",
            )
        )
    ).one()
    total_runs = int(run_summary[0] or 0)
    longest_session = int(run_summary[1] or 0)

    activity_rows = (
        await db.execute(
            select(
                FocusSession.activity_id,
                FocusSession.activity_name,
                FocusSession.activity_emoji,
                FocusSession.activity_color,
                func.coalesce(func.sum(FocusSession.focused_seconds), 0),
                func.count(FocusSession.id),
            )
            .where(
                *session_conditions,
                FocusSession.session_type == "focus",
            )
            .group_by(
                FocusSession.activity_id,
                FocusSession.activity_name,
                FocusSession.activity_emoji,
                FocusSession.activity_color,
            )
            .order_by(func.sum(FocusSession.focused_seconds).desc())
            .limit(5)
        )
    ).all()

    top_activities = [
        {
            "activity_id": row[0],
            "label": row[1],
            "emoji": row[2],
            "color": row[3],
            "focused_seconds": int(row[4] or 0),
            "session_count": int(row[5] or 0),
            "share": round(int(row[4] or 0) / total_focus, 4) if total_focus else 0,
        }
        for row in activity_rows
    ]

    trend_days = entitlements.FREE_HISTORY_DAYS if not pro else 30
    trend_start = today - timedelta(days=trend_days - 1)
    trend_builds = {
        build.build_date: build
        for build in (
            await db.scalars(
                select(DailyBuild).where(
                    DailyBuild.user_id == user.id,
                    DailyBuild.build_date >= trend_start,
                )
            )
        ).all()
    }
    daily = []
    for index in range(trend_days):
        day = trend_start + timedelta(days=index)
        build = trend_builds.get(day)
        daily.append(
            {
                "date": day,
                "focused_seconds": int(build.focused_seconds or 0) if build else 0,
                "break_seconds": int(build.break_seconds or 0) if build else 0,
                "session_count": int(build.focus_session_count or 0) if build else 0,
            }
        )

    weekly_focus = sum(
        int(build.focused_seconds or 0)
        for build in (
            await db.scalars(
                select(DailyBuild).where(
                    DailyBuild.user_id == user.id,
                    DailyBuild.build_date >= today - timedelta(days=6),
                )
            )
        ).all()
    )

    current_streak, best_streak = await get_streaks(db, user)

    if total_break > 0:
        ratio = round(total_focus / total_break, 2)
        ratio_label = f"{ratio:.2f}:1"
    else:
        ratio = None
        ratio_label = "No breaks logged"

    return {
        "scope": "all_time" if pro else "last_7_days",
        "window_days": None if pro else entitlements.FREE_HISTORY_DAYS,
        "history_limited": not pro,
        "total_focus_seconds": total_focus,
        "total_break_seconds": total_break,
        "total_sessions": total_sessions,
        "total_runs": total_runs,
        "active_days": active_days,
        "current_streak": current_streak,
        "best_streak": best_streak,
        "average_run_seconds": (
            int(total_focus / total_runs) if total_runs else 0
        ),
        "longest_session_seconds": longest_session,
        "focus_to_break_ratio": ratio,
        "focus_to_break_label": ratio_label,
        "weekly_focus_seconds": weekly_focus,
        "top_activities": top_activities,
        "daily": daily,
    }
