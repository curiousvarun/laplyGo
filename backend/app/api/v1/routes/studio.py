"""Today's Studio endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.studio import StudioTodayResponse
from app.services.analytics import get_studio_today

router = APIRouter()


@router.get("/today", response_model=StudioTodayResponse)
async def studio_today(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> StudioTodayResponse:
    data = await get_studio_today(db, user)
    return StudioTodayResponse.model_validate(data)
