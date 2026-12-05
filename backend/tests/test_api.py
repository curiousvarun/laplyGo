"""End-to-end API tests for auth, sessions, archive, sparks and webhooks."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from tests.conftest import auth_headers, register


def _sign(body: bytes, secret: str = "test-webhook-secret") -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def _post_webhook(
    client: httpx.AsyncClient,
    payload: dict,
    *,
    event_id: str | None = None,
    secret: str = "test-webhook-secret",
) -> httpx.Response:
    body = json.dumps(payload, separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Signature": _sign(body, secret),
    }
    if event_id:
        headers["X-Webhook-Id"] = event_id
    return await client.post(
        "/api/v1/webhooks/payments",
        content=body,
        headers=headers,
    )


def _session_payload(
    session_uuid: str,
    *,
    focused_seconds: int = 600,
    session_date: date | None = None,
    activity_name: str = "Coding",
    activity_id: str = "coding",
    run_id: str | None = None,
) -> dict:
    day = session_date or datetime.now(UTC).date()
    completed = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(
        hours=12
    )
    return {
        "session_uuid": session_uuid,
        "run_id": run_id or session_uuid,
        "session_type": "focus",
        "mode": "stopwatch",
        "activity_name": activity_name,
        "activity_id": activity_id,
        "activity_emoji": "code",
        "activity_color": "#0ea5e9",
        "focused_seconds": focused_seconds,
        "break_seconds": 0,
        "session_date": day.isoformat(),
        "completed_at": completed.isoformat(),
        "laps": [],
    }


@pytest.mark.asyncio
async def test_health(client: httpx.AsyncClient):
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["database"] is True


@pytest.mark.asyncio
async def test_register_login_and_me(client: httpx.AsyncClient):
    registered = await register(client)
    token = registered["access_token"]

    assert registered["user"]["is_pro"] is False
    assert registered["user"]["plan_type"] == "free"
    assert registered["user"]["lap_sparks"] == 0

    me = await client.get("/api/v1/me", headers=auth_headers(token))
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "focus@example.com"
    assert body["features"]["history_limit_days"] == 7
    assert body["features"]["unlimited_history"] is False
    assert body["features"]["studio_themes"] == ["midnight-loft"]
    assert body["summary"]["current_streak"] == 0

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "focus@example.com", "password": "secret123"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "focus@example.com", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401


@pytest.mark.asyncio
async def test_create_session_awards_sparks_and_is_idempotent(
    client: httpx.AsyncClient,
):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])
    payload = _session_payload("session-1", focused_seconds=1800)

    first = await client.post("/api/v1/sessions", json=payload, headers=headers)
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert first_body["created"] is True
    assert first_body["sparks_awarded"] == 2
    assert first_body["lap_sparks_balance"] == 2

    duplicate = await client.post("/api/v1/sessions", json=payload, headers=headers)
    assert duplicate.status_code == 201
    duplicate_body = duplicate.json()
    assert duplicate_body["created"] is False
    assert duplicate_body["duplicate"] is True
    assert duplicate_body["sparks_awarded"] == 0
    assert duplicate_body["lap_sparks_balance"] == 2

    me = await client.get("/api/v1/me", headers=headers)
    assert me.json()["lap_sparks"] == 2
    assert me.json()["summary"]["total_focus_seconds"] == 1800
    assert me.json()["summary"]["total_sessions"] == 1


@pytest.mark.asyncio
async def test_batch_sync_accepts_frontend_shape_and_reports_per_item_results(
    client: httpx.AsyncClient,
):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])
    today = datetime.now(UTC).date().isoformat()
    start_ms = int(
        datetime.combine(
            datetime.now(UTC).date(), datetime.min.time(), tzinfo=UTC
        ).timestamp()
        * 1000
    )

    frontend_session = {
        "id": "frontend-record-1",
        "sessionId": "run-1",
        "type": "focus",
        "mode": "stopwatch",
        "subject": "Coding",
        "presetId": "coding",
        "presetLabel": "Coding",
        "presetEmoji": "code",
        "presetColor": "#0ea5e9",
        "startTime": start_ms,
        "endTime": start_ms + 900_000,
        "durationMs": 900_000,
        "date": today,
        "laps": [],
    }

    response = await client.post(
        "/api/v1/sessions/sync",
        headers=headers,
        json={
            "sessions": [
                frontend_session,
                frontend_session,
                {"id": "invalid-record", "type": "focus", "durationMs": 0},
            ]
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    assert body["duplicates"] == 1
    assert body["errors"] == 1
    assert body["results"][0]["status"] == "created"
    assert body["results"][1]["status"] == "duplicate"
    assert body["results"][2]["status"] == "error"

    listed = await client.get("/api/v1/sessions?limit=10", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


@pytest.mark.asyncio
async def test_delete_one_and_clear_sessions_keep_sparks_balance(
    client: httpx.AsyncClient,
):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])
    for session_uuid in ("delete-me", "keep-me"):
        response = await client.post(
            "/api/v1/sessions",
            json=_session_payload(
                session_uuid,
                focused_seconds=1800,
                session_date=datetime.now(UTC).date(),
            ),
            headers=headers,
        )
        assert response.status_code == 201, response.text

    deleted = await client.delete("/api/v1/sessions/delete-me", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["message"] == "Session deleted."

    missing = await client.delete("/api/v1/sessions/delete-me", headers=headers)
    assert missing.status_code == 404

    listed = await client.get("/api/v1/sessions?limit=10", headers=headers)
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["session_uuid"] == "keep-me"

    me = await client.get("/api/v1/me", headers=headers)
    assert me.json()["lap_sparks"] == 4

    cleared = await client.delete("/api/v1/sessions", headers=headers)
    assert cleared.status_code == 200, cleared.text

    empty = await client.get("/api/v1/sessions?limit=10", headers=headers)
    assert empty.json()["total"] == 0

    studio = await client.get("/api/v1/studio/today", headers=headers)
    assert studio.status_code == 200
    assert studio.json()["focused_seconds"] == 0
    assert studio.json()["sessions"] == []

    after_clear = await client.get("/api/v1/me", headers=headers)
    assert after_clear.json()["lap_sparks"] == 4


@pytest.mark.asyncio
async def test_studio_today_and_analytics(client: httpx.AsyncClient):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])

    await client.post(
        "/api/v1/sessions",
        json=_session_payload(
            "focus-coding", focused_seconds=1800, activity_name="Coding"
        ),
        headers=headers,
    )
    await client.post(
        "/api/v1/sessions",
        json=_session_payload(
            "focus-reading",
            focused_seconds=900,
            activity_name="Reading",
            activity_id="reading",
        ),
        headers=headers,
    )

    break_payload = {
        "session_uuid": "break-1",
        "session_type": "break",
        "activity_name": "Break",
        "break_seconds": 300,
        "focused_seconds": 0,
        "session_date": datetime.now(UTC).date().isoformat(),
        "completed_at": datetime.now(UTC).isoformat(),
    }
    break_response = await client.post(
        "/api/v1/sessions", json=break_payload, headers=headers
    )
    assert break_response.status_code == 201, break_response.text

    studio = await client.get("/api/v1/studio/today", headers=headers)
    assert studio.status_code == 200, studio.text
    studio_body = studio.json()
    assert studio_body["focused_seconds"] == 2700
    assert studio_body["break_seconds"] == 300
    assert studio_body["stage"]["stage"]["id"] == "in-the-zone"
    assert studio_body["goal_seconds"] == 14400
    assert len(studio_body["sessions"]) == 3

    analytics = await client.get("/api/v1/analytics/summary", headers=headers)
    assert analytics.status_code == 200, analytics.text
    summary = analytics.json()
    assert summary["total_focus_seconds"] == 2700
    assert summary["total_break_seconds"] == 300
    assert summary["total_sessions"] == 2
    assert summary["focus_to_break_ratio"] == 9.0
    assert summary["top_activities"][0]["label"] == "Coding"
    assert summary["top_activities"][0]["focused_seconds"] == 1800
    assert summary["history_limited"] is True
    assert len(summary["daily"]) == 7


@pytest.mark.asyncio
async def test_archive_free_limit_then_lifetime_webhook_unlocks_full_history(
    client: httpx.AsyncClient,
):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])
    today = datetime.now(UTC).date()

    for index in range(10):
        response = await client.post(
            "/api/v1/sessions",
            json=_session_payload(
                f"archive-{index}",
                focused_seconds=600,
                session_date=today - timedelta(days=index),
            ),
            headers=headers,
        )
        assert response.status_code == 201, response.text

    free_archive = await client.get("/api/v1/archive?limit=100", headers=headers)
    assert free_archive.status_code == 200, free_archive.text
    free_body = free_archive.json()
    assert free_body["returned_days"] == 7
    assert free_body["locked_days"] == 3
    assert free_body["history_limited"] is True
    assert free_body["days"][0]["date"] == today.isoformat()

    webhook_payload = {
        "id": "evt_lifetime_1",
        "type": "payment.succeeded",
        "data": {
            "metadata": {
                "user_id": registered["user"]["id"],
                "plan_type": "lifetime",
            },
            "payment_id": "pay_lifetime_1",
            "total_amount": 4900,
            "currency": "USD",
        },
    }
    webhook = await _post_webhook(client, webhook_payload)
    assert webhook.status_code == 200, webhook.text
    assert webhook.json()["status"] == "processed"
    assert webhook.json()["handled"] is True

    me = await client.get("/api/v1/me", headers=headers)
    assert me.json()["is_pro"] is True
    assert me.json()["plan_type"] == "lifetime"
    assert me.json()["features"]["unlimited_history"] is True

    pro_archive = await client.get("/api/v1/archive?limit=100", headers=headers)
    assert pro_archive.status_code == 200
    pro_body = pro_archive.json()
    assert pro_body["returned_days"] == 10
    assert pro_body["locked_days"] == 0
    assert pro_body["history_limited"] is False

    duplicate = await _post_webhook(client, webhook_payload)
    assert duplicate.status_code == 200
    assert duplicate.json()["status"] == "duplicate"


@pytest.mark.asyncio
async def test_preferences_theme_gate_and_audio_mix(client: httpx.AsyncClient):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])

    locked = await client.patch(
        "/api/v1/me/preferences",
        headers=headers,
        json={"studio_theme": "tokyo-rain"},
    )
    assert locked.status_code == 403, locked.text
    assert locked.json()["detail"]["code"] == "pro_required"

    updated = await client.patch(
        "/api/v1/me/preferences",
        headers=headers,
        json={
            "studio_theme": "midnight-loft",
            "default_activity_id": "coding",
            "audio_mix": {"master": 0.6, "break": 0.3},
            "daily_goal_hours": 6,
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["preferences"]["default_activity_id"] == "coding"
    assert body["preferences"]["audio_mix"]["master"] == 0.6
    assert body["preferences"]["daily_goal_hours"] == 6.0

    webhook_payload = {
        "id": "evt_lifetime_2",
        "type": "payment.succeeded",
        "data": {
            "metadata": {
                "user_id": registered["user"]["id"],
                "plan_type": "lifetime",
            },
            "payment_id": "pay_lifetime_2",
        },
    }
    webhook = await _post_webhook(client, webhook_payload)
    assert webhook.status_code == 200

    unlocked = await client.patch(
        "/api/v1/me/preferences",
        headers=headers,
        json={"studio_theme": "tokyo-rain"},
    )
    assert unlocked.status_code == 200, unlocked.text
    assert unlocked.json()["preferences"]["studio_theme"] == "tokyo-rain"


@pytest.mark.asyncio
async def test_standard_webhooks_signature_and_monthly_activation(
    client: httpx.AsyncClient,
):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])

    payload = {
        "type": "subscription.active",
        "data": {
            "metadata": {
                "user_id": registered["user"]["id"],
                "plan_type": "monthly",
            },
            "subscription_id": "sub_1",
            "current_period_end": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        },
    }
    body = json.dumps(payload, separators=(",", ":")).encode()
    message_id = "evt_standard_1"
    timestamp = str(int(time.time()))
    signed = f"{message_id}.{timestamp}.".encode() + body
    signature = base64.b64encode(
        hmac.new(b"test-webhook-secret", signed, hashlib.sha256).digest()
    ).decode()

    response = await client.post(
        "/api/v1/webhooks/payments",
        content=body,
        headers={
            "Content-Type": "application/json",
            "webhook-id": message_id,
            "webhook-timestamp": timestamp,
            "webhook-signature": f"v1,{signature}",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "processed"

    me = await client.get("/api/v1/me", headers=headers)
    assert me.json()["is_pro"] is True
    assert me.json()["plan_type"] == "monthly"
    assert me.json()["pro_expires_at"] is not None


@pytest.mark.asyncio
async def test_invalid_webhook_signature_is_rejected(client: httpx.AsyncClient):
    registered = await register(client)
    headers = auth_headers(registered["access_token"])
    payload = {
        "id": "evt_bad_sig",
        "type": "payment.succeeded",
        "data": {
            "metadata": {
                "user_id": registered["user"]["id"],
                "plan_type": "lifetime",
            },
            "payment_id": "pay_bad",
        },
    }
    body = json.dumps(payload).encode()

    response = await client.post(
        "/api/v1/webhooks/payments",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": "deadbeef",
        },
    )
    assert response.status_code == 401

    me = await client.get("/api/v1/me", headers=headers)
    assert me.json()["is_pro"] is False
