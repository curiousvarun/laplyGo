"""Timezone and timestamp helpers shared by services and routes."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_EPOCH_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def utcnow() -> datetime:
    """Return the current time as an aware UTC datetime."""

    return datetime.now(UTC)


def ensure_aware(value: datetime) -> datetime:
    """Normalise a datetime to aware UTC.

    SQLite does not preserve timezone information, so values read from the
    database can be naive even when the column is ``DateTime(timezone=True)``.
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def resolve_timezone(name: str | None) -> ZoneInfo:
    """Resolve an IANA timezone name, falling back to UTC."""

    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo("UTC")


def is_valid_timezone(name: str | None) -> bool:
    if not name:
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return False
    return True


def local_today(timezone_name: str | None) -> date:
    """Today's date in the user's timezone."""

    return datetime.now(resolve_timezone(timezone_name)).date()


def local_date_for(value: datetime, timezone_name: str | None) -> date:
    """The local calendar day a timestamp belongs to."""

    aware = ensure_aware(value)
    return aware.astimezone(resolve_timezone(timezone_name)).date()


def start_of_local_day(day: date, timezone_name: str | None) -> datetime:
    """UTC instant for 00:00 on a user's local date."""

    tz = resolve_timezone(timezone_name)
    local_start = datetime.combine(day, time.min, tzinfo=tz)
    return local_start.astimezone(UTC)


def parse_timestamp(value: Any) -> datetime | None:
    """Parse epoch seconds/milliseconds or an ISO timestamp into aware UTC."""

    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        return ensure_aware(value)

    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        number = float(value)
        # Anything past ~2286 in seconds is almost certainly milliseconds.
        if abs(number) > 10_000_000_000:
            number = number / 1000
        try:
            return datetime.fromtimestamp(number, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None

    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if _EPOCH_RE.match(raw):
            try:
                return parse_timestamp(float(raw))
            except ValueError:
                return None

        iso = raw.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(iso)
        except ValueError:
            # Try a date-only value.
            try:
                parsed_date = date.fromisoformat(raw)
            except ValueError:
                return None
            return datetime.combine(parsed_date, time.min, tzinfo=UTC)
        return ensure_aware(parsed)

    return None


def days_between(start: date, end: date) -> int:
    return (end - start).days


def subtract_days(value: date, days: int) -> date:
    return value - timedelta(days=days)
