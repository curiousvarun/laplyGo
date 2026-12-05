"""Checkout and webhook response schemas."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_type: Literal["monthly", "lifetime"]
    provider: str | None = Field(default=None, max_length=50)
    success_url: str | None = Field(default=None, max_length=2048)
    cancel_url: str | None = Field(default=None, max_length=2048)


class CheckoutResponse(BaseModel):
    provider: str
    plan_type: str
    price_cents: int
    currency: str
    user_id: uuid.UUID
    email: str
    metadata: dict[str, Any]
    checkout_url: str | None
    success_url: str
    cancel_url: str


class WebhookResponse(BaseModel):
    status: Literal["processed", "duplicate", "ignored"]
    event_id: str
    event_type: str | None = None
    handled: bool = False
    user_id: uuid.UUID | None = None
    message: str
