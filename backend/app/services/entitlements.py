"""Plan definitions and entitlement checks."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.models.user import User
from app.utils.time import ensure_aware, utcnow

FREE = "free"
MONTHLY = "monthly"
LIFETIME = "lifetime"

FREE_HISTORY_DAYS = 7
PRO_HISTORY_DAYS: None = None

FREE_THEMES = ("midnight-loft",)
ALL_THEMES = ("midnight-loft", "tokyo-rain", "himalayan-cabin")


def is_pro_active(user: User, now: datetime | None = None) -> bool:
    """Return whether the user's paid entitlement is active right now."""

    current = now or utcnow()

    if user.plan_type == LIFETIME:
        return bool(user.is_pro)

    if not user.is_pro or user.plan_type != MONTHLY:
        return False

    if user.pro_expires_at is None:
        # Monthly plans should always have an expiry, but a missing one is
        # treated as active so a webhook race can never lock out a payer.
        return True

    return ensure_aware(user.pro_expires_at) > ensure_aware(current)


def refresh_expired_entitlement(user: User, now: datetime | None = None) -> bool:
    """Downgrade an expired monthly plan in-place.

    Returns ``True`` when the user was changed. The auth dependency flushes the
    change once, so reads never expose stale Pro access.
    """

    current = now or utcnow()
    if (
        user.plan_type == MONTHLY
        and user.pro_expires_at is not None
        and ensure_aware(user.pro_expires_at) <= ensure_aware(current)
    ):
        user.is_pro = False
        user.plan_type = FREE
        user.pro_expires_at = None
        return True
    return False


def history_limit_days(user: User) -> int | None:
    return PRO_HISTORY_DAYS if is_pro_active(user) else FREE_HISTORY_DAYS


def can_use_theme(user: User, theme_id: str) -> bool:
    if is_pro_active(user):
        return theme_id in ALL_THEMES
    return theme_id in FREE_THEMES


def unlocked_themes(user: User) -> list[str]:
    return list(ALL_THEMES if is_pro_active(user) else FREE_THEMES)


def feature_flags(user: User) -> dict[str, Any]:
    pro = is_pro_active(user)
    return {
        "cloud_sync": True,
        "unlimited_history": pro,
        "history_limit_days": None if pro else FREE_HISTORY_DAYS,
        "full_analytics": pro,
        "ai_insights": pro,
        # Reserved for the upcoming weekly AI summary endpoint.
        "priority_sync": pro,
        "all_studio_themes": pro,
        "studio_themes": unlocked_themes(user),
    }


def plan_snapshot(user: User) -> dict[str, Any]:
    pro = is_pro_active(user)
    return {
        "plan_type": user.plan_type if pro else FREE,
        "is_pro": pro,
        "pro_expires_at": user.pro_expires_at if pro else None,
        "history_limit_days": None if pro else FREE_HISTORY_DAYS,
        "lifetime": pro and user.plan_type == LIFETIME,
    }


def default_monthly_expiry(now: datetime | None = None) -> datetime:
    return ensure_aware(now or utcnow()) + timedelta(days=31)
