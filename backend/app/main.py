"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import app.models  # noqa: F401 - register all SQLAlchemy models
from app.api.v1.router import router as api_v1_router
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import engine, get_db
from app.schemas.common import HealthResponse

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Migrations remain the production path. The flag below is a convenience
    # for quick local experiments and integration tests.
    if settings.auto_create_tables:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        logger.info("Database tables ensured via AUTO_CREATE_TABLES")

    yield

    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "LaplyGo cloud sync, daily studio archive, Lap Sparks, analytics and "
        "Pro entitlement backend."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

app.include_router(api_v1_router, prefix=settings.api_v1_prefix)


@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "health": "/health",
        "api": settings.api_v1_prefix,
    }


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def root_health(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> HealthResponse:
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - operational failure path
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        ) from exc

    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        database=True,
    )
