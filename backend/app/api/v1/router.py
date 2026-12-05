"""Version 1 router registration and health check."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.routes import (
    analytics,
    archive,
    auth,
    billing,
    sessions,
    studio,
    users,
    webhooks,
)
from app.core.config import get_settings
from app.db.session import get_db
from app.schemas.common import HealthResponse

router = APIRouter()

router.include_router(auth.router, prefix="/auth", tags=["auth"])
router.include_router(users.router, tags=["users"])
router.include_router(sessions.router, prefix="/sessions", tags=["sessions"])
router.include_router(studio.router, prefix="/studio", tags=["studio"])
router.include_router(archive.router, prefix="/archive", tags=["archive"])
router.include_router(analytics.router, prefix="/analytics", tags=["analytics"])
router.include_router(billing.router, prefix="/billing", tags=["billing"])
router.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])


@router.get("/health", response_model=HealthResponse, tags=["health"])
async def health(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> HealthResponse:
    settings = get_settings()
    try:
        await db.execute(text("SELECT 1"))
        database_ok = True
    except Exception:  # pragma: no cover - operational failure path
        database_ok = False

    if not database_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        )

    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        database=True,
    )
