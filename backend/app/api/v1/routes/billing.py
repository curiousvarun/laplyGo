"""Checkout helper endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.schemas.billing import CheckoutRequest, CheckoutResponse
from app.services.payments import build_checkout

router = APIRouter()


@router.post("/checkout", response_model=CheckoutResponse)
async def create_checkout(
    payload: CheckoutRequest,
    user: CurrentUser,
) -> CheckoutResponse:
    """Return provider metadata for monthly or lifetime checkout.

    The frontend can either use the optional ``checkout_url`` or pass
    ``metadata`` into the provider's hosted checkout/SDK. The webhook is the
    only place entitlement changes are applied.
    """

    return build_checkout(user, payload)
