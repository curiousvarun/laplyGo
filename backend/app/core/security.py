"""Password hashing, JWT tokens and webhook signature verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings
from app.utils.time import utcnow

_password_hasher = PasswordHasher()


class TokenError(Exception):
    """Raised when an access token cannot be trusted."""


class WebhookSignatureError(Exception):
    """Raised when a payment webhook signature is missing or invalid."""


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(
    subject: str,
    *,
    expires_delta: timedelta | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, int]:
    """Create a signed access token and return ``(token, expires_in_seconds)``."""

    settings = get_settings()
    lifetime = expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    issued_at = utcnow()
    expires_at = issued_at + lifetime

    payload: dict[str, Any] = {
        "sub": subject,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": settings.jwt_issuer,
        "type": "access",
    }
    if extra_claims:
        payload.update(extra_claims)

    token = jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid or expired access token.") from exc

    if payload.get("type") != "access":
        raise TokenError("Invalid token type.")
    return payload


def _header(headers: Mapping[str, str], name: str) -> str | None:
    """Case-insensitive header lookup for both Starlette Headers and dicts."""

    direct = headers.get(name)
    if direct is not None:
        return direct
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def _compare(candidate: str, expected: str) -> bool:
    return hmac.compare_digest(candidate.strip(), expected)


def _standard_webhook_signatures(
    raw_body: bytes,
    message_id: str,
    timestamp: str,
    secret: str,
) -> set[str]:
    """Compute signatures for the Standard Webhooks scheme used by Dodo."""

    signed_payload = f"{message_id}.{timestamp}.".encode() + raw_body

    secret_candidates: list[bytes] = []
    if secret.startswith("whsec_"):
        encoded = secret[len("whsec_") :]
        secret_candidates.append(encoded.encode("utf-8"))
        try:
            secret_candidates.append(base64.b64decode(encoded))
        except (ValueError, TypeError):
            pass
    else:
        secret_candidates.append(secret.encode("utf-8"))
        try:
            secret_candidates.append(base64.b64decode(secret))
        except (ValueError, TypeError):
            pass

    signatures: set[str] = set()
    for secret_bytes in secret_candidates:
        digest = hmac.new(secret_bytes, signed_payload, hashlib.sha256).digest()
        signatures.add(base64.b64encode(digest).decode("ascii"))
    return signatures


def _generic_signatures(raw_body: bytes, secret: str) -> set[str]:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    return {
        digest.hex(),
        base64.b64encode(digest).decode("ascii"),
    }


def _clean_signature_value(value: str) -> list[str]:
    """Accept ``sha256=``, ``v1,`` and space-separated signature formats."""

    candidates: list[str] = []
    for part in value.replace(",", " ").split():
        cleaned = part.strip()
        if not cleaned:
            continue
        if cleaned.startswith("sha256="):
            cleaned = cleaned[len("sha256=") :]
        elif cleaned.startswith("v1="):
            cleaned = cleaned[len("v1=") :]
        elif cleaned == "v1":
            continue
        candidates.append(cleaned)
    if not candidates and value.strip():
        candidates.append(value.strip())
    return candidates


def verify_webhook_signature(
    raw_body: bytes,
    headers: Mapping[str, str],
    provider: str | None = None,
) -> None:
    """Verify a payment provider webhook signature.

    Supported schemes:

    * Standard Webhooks / Dodo Payments: ``webhook-id``, ``webhook-timestamp``
      and a ``v1,<base64>`` value in ``webhook-signature``.
    * Lemon Squeezy: hex HMAC-SHA256 in ``X-Signature``.
    * Generic: hex or base64 HMAC-SHA256 in ``X-Webhook-Signature``.
    """

    settings = get_settings()
    provider_key = (provider or settings.payment_provider or "generic").lower()
    secret = settings.webhook_secret_for(provider_key)

    if not secret:
        if settings.allow_unsigned_webhooks and not settings.is_production:
            return
        raise WebhookSignatureError("Payment webhook secret is not configured.")

    message_id = _header(headers, "webhook-id")
    timestamp = _header(headers, "webhook-timestamp")
    standard_signature = _header(headers, "webhook-signature")

    if message_id and timestamp and standard_signature:
        try:
            timestamp_value = int(timestamp)
        except (TypeError, ValueError) as exc:
            raise WebhookSignatureError("Invalid webhook timestamp.") from exc

        tolerance = settings.webhook_tolerance_seconds
        if tolerance and abs(int(time.time()) - timestamp_value) > tolerance:
            raise WebhookSignatureError("Webhook timestamp is outside the tolerance.")

        expected = _standard_webhook_signatures(
            raw_body,
            message_id,
            timestamp,
            secret,
        )
        provided = _clean_signature_value(standard_signature)
        if not any(_compare(value, exp) for value in provided for exp in expected):
            raise WebhookSignatureError("Invalid webhook signature.")
        return

    lemon_signature = _header(headers, "x-signature")
    if lemon_signature:
        expected = _generic_signatures(raw_body, secret)
        provided = _clean_signature_value(lemon_signature)
        if not any(_compare(value, exp) for value in provided for exp in expected):
            raise WebhookSignatureError("Invalid webhook signature.")
        return

    generic_signature = _header(headers, "x-webhook-signature") or _header(
        headers, "x-hub-signature-256"
    )
    if generic_signature:
        expected = _generic_signatures(raw_body, secret)
        provided = _clean_signature_value(generic_signature)
        if not any(_compare(value, exp) for value in provided for exp in expected):
            raise WebhookSignatureError("Invalid webhook signature.")
        return

    raise WebhookSignatureError("Missing webhook signature header.")


def extract_webhook_event_id(
    payload: dict[str, Any],
    headers: Mapping[str, str],
    raw_body: bytes,
) -> str:
    """Best-effort stable event id across providers."""

    header_id = _header(headers, "webhook-id")
    if header_id:
        return header_id[:255]

    meta = payload.get("meta")
    if isinstance(meta, dict):
        for key in ("event_id", "webhook_id", "id"):
            value = meta.get(key)
            if value:
                return str(value)[:255]

    for key in ("event_id", "webhook_id", "eventId", "id"):
        value = payload.get(key)
        if value:
            return str(value)[:255]

    digest = hashlib.sha256(raw_body).hexdigest()
    return f"sha256:{digest}"[:255]
