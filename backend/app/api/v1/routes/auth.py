"""Registration, login and JWT token endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import LoginRequest, RegisterRequest, TokenResponse, UserPublic
from app.services.entitlements import refresh_expired_entitlement
from app.services.preferences import merge_preferences
from app.utils.time import is_valid_timezone

router = APIRouter()


def _token_response(user: User) -> TokenResponse:
    token, expires_in = create_access_token(str(user.id))
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


async def _find_by_email(db: AsyncSession, email: str) -> User | None:
    return await db.scalar(select(User).where(User.email == email.strip().lower()))


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    email = str(payload.email).strip().lower()
    if await _find_by_email(db, email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists.",
        )

    timezone = payload.timezone if is_valid_timezone(payload.timezone) else "UTC"
    display_name = (payload.display_name or email.split("@")[0]).strip()[:80]
    preferences = merge_preferences(
        {
            "timezone": timezone,
        }
    )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        display_name=display_name or email.split("@")[0],
        timezone=timezone,
        preferences=preferences,
        is_pro=False,
        plan_type="free",
        lap_sparks=0,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists.",
        ) from exc

    return _token_response(user)


async def _login(
    db: AsyncSession, email: str, password: str
) -> TokenResponse:
    user = await _find_by_email(db, email)
    if user is None or not verify_password(user.password_hash, password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if refresh_expired_entitlement(user):
        await db.flush()

    return _token_response(user)


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    return await _login(db, str(payload.email), payload.password)


@router.post("/token", response_model=TokenResponse)
async def login_form(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """OAuth2 password flow used by Swagger's Authorize button."""

    return await _login(db, form.username, form.password)
