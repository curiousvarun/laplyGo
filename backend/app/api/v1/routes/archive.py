"""Permanent daily archive endpoint with Free/Pro history limits."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.archive import ArchiveResponse
from app.services.analytics import get_archive

router = APIRouter()


@router.get("", response_model=ArchiveResponse)
@router.get("/", response_model=ArchiveResponse, include_in_schema=False)
async def archive(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ArchiveResponse:
    data = await get_archive(db, user=user, limit=limit, offset=offset)
    return ArchiveResponse.model_validate(data)
