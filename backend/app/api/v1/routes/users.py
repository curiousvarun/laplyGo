"""Current user profile and preference endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import (
    PreferencesUpdate,
    UserFeatures,
    UserPreferences,
    UserProfileResponse,
    UserSummary,
)
from app.services import entitlements
from app.services.analytics import get_user_summary
from app.services.preferences import merge_preferences
from app.utils.time import is_valid_timezone

router = APIRouter()


async def build_profile(db: AsyncSession, user: User) -> UserProfileResponse:
    pro = entitlements.is_pro_active(user)
    plan_type = user.plan_type if pro else entitlements.FREE
    preferences = merge_preferences(user.preferences)
    preferences["timezone"] = user.timezone

    summary = await get_user_summary(db, user)
    features = entitlements.feature_flags(user)

    return UserProfileResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        timezone=user.timezone,
        is_pro=pro,
        plan_type=plan_type,
        pro_expires_at=user.pro_expires_at if pro else None,
        lap_sparks=int(user.lap_sparks or 0),
        created_at=user.created_at,
        preferences=UserPreferences.model_validate(preferences),
        summary=UserSummary.model_validate(summary),
        features=UserFeatures.model_validate(features),
        plan=entitlements.plan_snapshot(user),
    )


@router.get("/me", response_model=UserProfileResponse)
async def get_me(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserProfileResponse:
    return await build_profile(db, user)


@router.patch("/me/preferences", response_model=UserProfileResponse)
async def update_preferences(
    payload: PreferencesUpdate,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserProfileResponse:
    updates: dict[str, Any] = payload.model_dump(exclude_unset=True)

    # Optional preference fields cannot be nulled accidentally.
    for key in (
        "studio_theme",
        "timezone",
        "daily_goal_hours",
        "target_session_minutes",
        "audio_mix",
    ):
        if key in updates and updates[key] is None:
            updates.pop(key)

    if "timezone" in updates:
        requested_timezone = str(updates["timezone"])
        if not is_valid_timezone(requested_timezone):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid IANA timezone.",
            )
        user.timezone = requested_timezone
        updates["timezone"] = requested_timezone

    if "studio_theme" in updates:
        theme = str(updates["studio_theme"])
        if theme not in entitlements.ALL_THEMES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unknown studio theme.",
            )
        if not entitlements.can_use_theme(user, theme):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "pro_required",
                    "message": "That studio theme is part of LaplyGo Pro.",
                    "feature": "studio_themes",
                },
            )

    merged = merge_preferences(user.preferences)
    merged.update(updates)
    merged["timezone"] = user.timezone
    user.preferences = merged
    await db.flush()

    return await build_profile(db, user)
