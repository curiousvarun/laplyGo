"""Verified, idempotent payment provider webhooks."""

from __future__ import annotations

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import (
    WebhookSignatureError,
    extract_webhook_event_id,
    verify_webhook_signature,
)
from app.db.session import get_db
from app.models.webhook_event import WebhookEvent
from app.schemas.billing import WebhookResponse
from app.services.payments import (
    apply_webhook_event,
    extract_event_type,
)
from app.utils.time import utcnow

logger = logging.getLogger(__name__)
router = APIRouter()


def _provider_for_request(request: Request) -> str:
    settings = get_settings()
    explicit = request.headers.get("x-payment-provider")
    if explicit:
        return explicit.lower()
    # Lemon Squeezy uses X-Signature and does not send Standard Webhooks headers.
    if request.headers.get("x-signature") and not request.headers.get("webhook-id"):
        return "lemonsqueezy"
    return (settings.payment_provider or "generic").lower()


@router.post("/payments", response_model=WebhookResponse)
async def payments_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> WebhookResponse:
    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook body is empty.",
        )

    provider = _provider_for_request(request)

    try:
        verify_webhook_signature(raw_body, request.headers, provider)
    except WebhookSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook body must be valid JSON.",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a JSON object.",
        )

    event_type = extract_event_type(payload, request.headers)
    event_id = extract_webhook_event_id(payload, request.headers, raw_body)

    existing = await db.scalar(
        select(WebhookEvent).where(WebhookEvent.event_id == event_id)
    )
    if existing is not None:
        return WebhookResponse(
            status="duplicate",
            event_id=event_id,
            event_type=existing.event_type,
            handled=False,
            message="This webhook event was already processed.",
        )

    event = WebhookEvent(
        event_id=event_id,
        provider=provider,
        event_type=event_type,
        payload=payload,
    )
    db.add(event)

    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError:
        # Concurrent retry won the unique event_id race.
        await db.rollback()
        existing = await db.scalar(
            select(WebhookEvent).where(WebhookEvent.event_id == event_id)
        )
        return WebhookResponse(
            status="duplicate",
            event_id=event_id,
            event_type=existing.event_type if existing else event_type,
            handled=False,
            message="This webhook event was already processed.",
        )

    try:
        result = await apply_webhook_event(
            db,
            payload=payload,
            event_type=event_type,
            event_id=event_id,
            provider=provider,
        )
    except Exception as exc:  # noqa: BLE001 - rollback so the provider retries
        logger.exception("Payment webhook %s failed", event_id)
        event.error = str(exc)[:1000]
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook processing failed; the provider should retry.",
        ) from exc

    event.processed_at = utcnow()
    event.error = None
    await db.flush()

    handled = bool(result.get("handled"))
    return WebhookResponse(
        status="processed" if handled else "ignored",
        event_id=event_id,
        event_type=event_type,
        handled=handled,
        user_id=result.get("user_id"),
        message=str(result.get("message") or "Webhook accepted."),
    )
