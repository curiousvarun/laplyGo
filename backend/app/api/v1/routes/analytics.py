"""Analytics summary endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.analytics import AnalyticsSummaryResponse
from app.services.analytics import get_analytics_summary

router = APIRouter()


@router.get("/summary", response_model=AnalyticsSummaryResponse)
async def analytics_summary(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AnalyticsSummaryResponse:
    data = await get_analytics_summary(db, user)
    return AnalyticsSummaryResponse.model_validate(data)
