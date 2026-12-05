"""User preference helpers."""

from __future__ import annotations

from typing import Any

DEFAULT_PREFERENCES: dict[str, Any] = {
    "default_activity_id": None,
    "audio_mix": {
        "master": 0.8,
        "focus": 0.7,
        "break": 0.55,
    },
    "studio_theme": "midnight-loft",
    "daily_goal_hours": 4.0,
    "target_session_minutes": 25,
    "timezone": "UTC",
}


def merge_preferences(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Return defaults overlaid with stored values, including future keys."""

    stored = raw if isinstance(raw, dict) else {}
    merged = {**DEFAULT_PREFERENCES, **stored}
    audio = stored.get("audio_mix")
    if isinstance(audio, dict):
        merged["audio_mix"] = {
            **DEFAULT_PREFERENCES["audio_mix"],
            **{str(key): value for key, value in audio.items()},
        }
    return merged


def daily_goal_seconds(preferences: dict[str, Any] | None) -> int:
    merged = merge_preferences(preferences)
    try:
        hours = float(merged.get("daily_goal_hours", 4))
    except (TypeError, ValueError):
        hours = 4.0
    hours = min(16.0, max(1.0, hours))
    return int(hours * 3600)
