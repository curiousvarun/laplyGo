"""Lap Sparks award rules.

Rules (server authoritative, deliberately simple and explainable):

* Focus records shorter than 5 minutes earn 0 Sparks.
* Starting at 5 minutes, every started 15-minute block earns 1 Spark,
  with a minimum of 1 Spark for a completed focus record.
* A deep-work bonus of +3 Sparks is added for a single focus record of
  90 minutes or more.
* A single record is capped at 30 Sparks.

Break records never earn Sparks. The rules live only on the server so a
tampered client cannot mint currency.
"""

from __future__ import annotations

SPARKS_MIN_FOCUS_SECONDS = 5 * 60
SPARKS_BLOCK_SECONDS = 15 * 60
DEEP_WORK_SECONDS = 90 * 60
DEEP_WORK_BONUS = 3
MAX_SPARKS_PER_RECORD = 30


def calculate_sparks(focused_seconds: int) -> int:
    seconds = max(0, int(focused_seconds))
    if seconds < SPARKS_MIN_FOCUS_SECONDS:
        return 0

    blocks = seconds // SPARKS_BLOCK_SECONDS
    base = max(1, blocks)
    bonus = DEEP_WORK_BONUS if seconds >= DEEP_WORK_SECONDS else 0
    return min(MAX_SPARKS_PER_RECORD, base + bonus)


def spark_rule_description(focused_seconds: int) -> str:
    if focused_seconds < SPARKS_MIN_FOCUS_SECONDS:
        return "Focus records under 5 minutes do not earn Sparks."
    if focused_seconds >= DEEP_WORK_SECONDS:
        return (
            "1 Spark per 15 focused minutes plus a +3 deep-work bonus for "
            "90+ minutes (max 30 per record)."
        )
    return "1 Spark per 15 focused minutes, with a minimum of 1 for 5+ minutes."
