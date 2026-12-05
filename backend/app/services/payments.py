"""Checkout metadata and idempotent payment webhook handling."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator, Mapping
from datetime import date as date_type
from datetime import datetime, time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import _header
from app.models.payment import Payment
from app.models.user import User
from app.schemas.billing import CheckoutRequest, CheckoutResponse
from app.services.entitlements import (
    FREE,
    LIFETIME,
    MONTHLY,
    default_monthly_expiry,
)
from app.utils.time import ensure_aware, parse_timestamp, utcnow

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _walk_mappings(value: Any, depth: int = 0) -> Iterator[dict[str, Any]]:
    if depth > 7:
        return
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            yield from _walk_mappings(nested, depth + 1)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk_mappings(nested, depth + 1)
    elif isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                return
            if isinstance(parsed, dict):
                yield from _walk_mappings(parsed, depth + 1)


def _find_value(payload: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for mapping in _walk_mappings(payload):
        for key in keys:
            if key in mapping and mapping[key] not in (None, ""):
                return mapping[key]
    return None


def extract_event_type(
    payload: dict[str, Any], headers: Mapping[str, str] | None = None
) -> str:
    if headers:
        header_event = _header(headers, "x-event-name") or _header(
            headers, "x-webhook-event"
        )
        if header_event:
            return str(header_event)

    meta = payload.get("meta")
    if isinstance(meta, dict) and meta.get("event_name"):
        return str(meta["event_name"])

    for key in ("type", "event_type", "event_name", "event"):
        value = payload.get(key)
        if value:
            return str(value)
    return "unknown"


def extract_checkout_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": _find_value(
            payload, ("user_id", "userId", "laplygo_user_id", "laplygoUserId")
        ),
        "plan_type": _find_value(
            payload, ("plan_type", "planType", "laplygo_plan_type")
        ),
        "email": _find_value(
            payload,
            (
                "user_email",
                "email",
                "customer_email",
                "buyer_email",
            ),
        ),
    }


def _extract_period_end(payload: dict[str, Any]) -> datetime | None:
    value = _find_value(
        payload,
        (
            "current_period_end",
            "current_period_end_at",
            "next_billing_date",
            "renews_at",
            "renewal_date",
            "expires_at",
            "ends_at",
            "cancel_at",
        ),
    )
    parsed = parse_timestamp(value)
    if parsed is not None:
        return parsed
    if isinstance(value, str) and _DATE_ONLY_RE.match(value.strip()):
        try:
            return ensure_aware(
                datetime.combine(date_type.fromisoformat(value.strip()), time.max)
            )
        except ValueError:
            return None
    return None


def _extract_amount_cents(payload: dict[str, Any]) -> int | None:
    value = _find_value(
        payload,
        (
            "total_amount",
            "amount_total",
            "amount_paid",
            "amount",
            "total",
            "subtotal",
        ),
    )
    if value is None:
        return None
    try:
        if isinstance(value, str):
            cleaned = re.sub(r"[^0-9.\-]", "", value)
            number = float(cleaned)
            # A decimal string such as "5.00" is almost certainly dollars.
            return int(round(number * 100)) if "." in cleaned else int(number)
        number = float(value)
        if isinstance(value, float) and not value.is_integer():
            return int(round(number * 100))
        return int(number)
    except (TypeError, ValueError):
        return None


def _extract_payment_id(payload: dict[str, Any], fallback: str) -> str:
    value = _find_value(
        payload,
        (
            "payment_id",
            "order_id",
            "invoice_id",
            "transaction_id",
            "subscription_id",
        ),
    )
    return str(value)[:255] if value else fallback


def _extract_product_id(payload: dict[str, Any]) -> str | None:
    value = _find_value(
        payload,
        ("product_id", "variant_id", "price_id", "productId", "variantId"),
    )
    return str(value) if value is not None else None


def infer_plan_type(payload: dict[str, Any], event_type: str) -> str:
    settings = get_settings()
    metadata = extract_checkout_metadata(payload)
    raw_plan = str(metadata.get("plan_type") or "").strip().lower()
    if raw_plan in {MONTHLY, LIFETIME}:
        return raw_plan

    product_id = _extract_product_id(payload)
    if product_id:
        if settings.lifetime_product_id and product_id == settings.lifetime_product_id:
            return LIFETIME
        if settings.monthly_product_id and product_id == settings.monthly_product_id:
            return MONTHLY

    normalized = event_type.lower().replace("-", "_").replace(".", "_")
    if "lifetime" in normalized:
        return LIFETIME
    if "subscription" in normalized:
        return MONTHLY
    if any(token in normalized for token in ("payment", "order", "checkout")):
        return LIFETIME
    return MONTHLY


async def resolve_user(db: AsyncSession, payload: dict[str, Any]) -> User | None:
    metadata = extract_checkout_metadata(payload)

    raw_user_id = metadata.get("user_id")
    if raw_user_id:
        try:
            user = await db.get(User, uuid.UUID(str(raw_user_id)))
        except (ValueError, TypeError, AttributeError):
            user = None
        if user is not None:
            return user

    email = metadata.get("email")
    if email:
        return await db.scalar(
            select(User).where(User.email == str(email).strip().lower())
        )

    return None


def _is_termination_event(event_type: str) -> bool:
    normalized = event_type.lower().replace("-", "_").replace(".", "_")
    markers = (
        "cancel",
        "expired",
        "refund",
        "revoked",
        "deactivated",
        "dispute",
        "paused",
    )
    if any(marker in normalized for marker in markers):
        return True
    return normalized in {"subscription_failed", "subscription_on_hold"}


def _is_activation_event(event_type: str) -> bool:
    normalized = event_type.lower().replace("-", "_").replace(".", "_")

    if "subscription" in normalized and any(
        marker in normalized
        for marker in (
            "active",
            "renewed",
            "resumed",
            "created",
            "updated",
            "trialing",
            "payment_success",
            "payment_succeeded",
            "recovered",
        )
    ):
        return True

    return any(
        marker in normalized
        for marker in (
            "payment_succeeded",
            "order_paid",
            "payment_paid",
            "checkout_completed",
        )
    )


def _revoke(user: User) -> None:
    user.is_pro = False
    user.plan_type = FREE
    user.pro_expires_at = None


async def _record_payment(
    db: AsyncSession,
    *,
    user: User,
    payload: dict[str, Any],
    provider: str,
    plan_type: str,
    event_id: str,
    status: str,
) -> Payment:
    provider_payment_id = _extract_payment_id(payload, event_id)

    payment = await db.scalar(
        select(Payment).where(
            Payment.provider == provider,
            Payment.provider_payment_id == provider_payment_id,
        )
    )
    if payment is None:
        payment = Payment(
            provider=provider,
            provider_payment_id=provider_payment_id,
            user_id=user.id,
            event_id=event_id,
            plan_type=plan_type,
            status=status,
            amount_cents=_extract_amount_cents(payload),
            currency=str(
                _find_value(payload, ("currency", "currency_code", "currencyCode"))
                or get_settings().currency
            ).upper()[:8],
            raw_payload=payload,
        )
        db.add(payment)
    else:
        payment.user_id = user.id
        payment.event_id = event_id
        payment.plan_type = plan_type
        payment.status = status
        payment.amount_cents = _extract_amount_cents(payload) or payment.amount_cents
        payment.raw_payload = payload

    await db.flush()
    return payment


async def apply_webhook_event(
    db: AsyncSession,
    *,
    payload: dict[str, Any],
    event_type: str,
    event_id: str,
    provider: str,
) -> dict[str, Any]:
    """Apply one verified provider event. Returns a small response payload."""

    normalized = event_type.lower()

    user = await resolve_user(db, payload)
    if user is None:
        return {
            "handled": False,
            "status": "ignored",
            "user_id": None,
            "message": (
                "Webhook verified, but no LaplyGo user matched the user_id or "
                "email metadata."
            ),
        }

    plan_type = infer_plan_type(payload, event_type)
    period_end = _extract_period_end(payload)
    now = utcnow()

    if _is_termination_event(event_type):
        if user.plan_type == LIFETIME and user.is_pro and not any(
            marker in normalized for marker in ("refund", "dispute", "revoked")
        ):
            return {
                "handled": True,
                "status": "processed",
                "user_id": user.id,
                "message": "Lifetime access is not affected by subscription events.",
            }

        keep_until = period_end
        if (
            "cancel" in normalized
            and keep_until is not None
            and ensure_aware(keep_until) > now
        ):
            user.is_pro = True
            user.plan_type = MONTHLY
            user.pro_expires_at = keep_until
            message = "Subscription cancelled; Pro remains active until the period ends."
        else:
            _revoke(user)
            message = "Subscription ended; the account is now on the Free plan."

        await _record_payment(
            db,
            user=user,
            payload=payload,
            provider=provider,
            plan_type=plan_type,
            event_id=event_id,
            status="cancelled" if "cancel" in normalized else "ended",
        )
        return {
            "handled": True,
            "status": "processed",
            "user_id": user.id,
            "message": message,
        }

    if _is_activation_event(event_type):
        if plan_type == LIFETIME:
            user.is_pro = True
            user.plan_type = LIFETIME
            user.pro_expires_at = None
            message = "Lifetime Pro unlocked."
        else:
            if (
                user.plan_type == LIFETIME
                and user.is_pro
                and plan_type != LIFETIME
            ):
                message = "Lifetime access already active; monthly event ignored."
            else:
                user.is_pro = True
                user.plan_type = MONTHLY
                user.pro_expires_at = period_end or default_monthly_expiry(now)
                message = "Monthly Pro activated or renewed."

        await _record_payment(
            db,
            user=user,
            payload=payload,
            provider=provider,
            plan_type=plan_type,
            event_id=event_id,
            status="succeeded",
        )
        return {
            "handled": True,
            "status": "processed",
            "user_id": user.id,
            "message": message,
        }

    # Payment/refund lifecycle events that do not change entitlement are still
    # recorded for support and reconciliation.
    if any(
        token in normalized
        for token in ("payment", "order", "refund", "dispute", "checkout")
    ):
        await _record_payment(
            db,
            user=user,
            payload=payload,
            provider=provider,
            plan_type=plan_type,
            event_id=event_id,
            status="recorded",
        )
        return {
            "handled": True,
            "status": "processed",
            "user_id": user.id,
            "message": "Payment event recorded without an entitlement change.",
        }

    return {
        "handled": False,
        "status": "ignored",
        "user_id": user.id,
        "message": f"Event type '{event_type}' is not handled by this endpoint.",
    }


def _append_query(url: str, params: dict[str, str]) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({key: value for key, value in params.items() if value})
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def build_checkout(
    user: User, request: CheckoutRequest
) -> CheckoutResponse:
    settings = get_settings()
    provider = (request.provider or settings.payment_provider or "generic").lower()
    success_url = (
        request.success_url
        or settings.checkout_success_url
        or f"{settings.frontend_url}/?checkout=success"
    )
    cancel_url = (
        request.cancel_url
        or settings.checkout_cancel_url
        or f"{settings.frontend_url}/?checkout=cancelled"
    )
    metadata = {
        "user_id": str(user.id),
        "plan_type": request.plan_type,
        "email": user.email,
        "source": "laplygo",
    }

    checkout_url = settings.checkout_url_for(request.plan_type)
    if checkout_url:
        checkout_url = _append_query(
            checkout_url,
            {
                "user_id": str(user.id),
                "plan_type": request.plan_type,
                "email": user.email,
                "success_url": success_url,
                "cancel_url": cancel_url,
            },
        )

    return CheckoutResponse(
        provider=provider,
        plan_type=request.plan_type,
        price_cents=settings.price_for(request.plan_type),
        currency=settings.currency,
        user_id=user.id,
        email=user.email,
        metadata=metadata,
        checkout_url=checkout_url,
        success_url=success_url,
        cancel_url=cancel_url,
    )
