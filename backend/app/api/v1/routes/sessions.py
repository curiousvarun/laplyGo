"""Focus session create, list and idempotent batch sync endpoints."""

from __future__ import annotations

from datetime import date as date_type
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.common import Message
from app.schemas.session import (
    SessionCreate,
    SessionCreateResult,
    SessionListResponse,
    SessionOut,
    SessionSyncItemResult,
    SessionSyncRequest,
    SessionSyncResponse,
)
from app.services.sessions import (
    clear_sessions,
    delete_session,
    list_sessions,
    record_session,
    record_sync_batch,
)

router = APIRouter()


@router.post("", response_model=SessionCreateResult, status_code=201)
@router.post("/", response_model=SessionCreateResult, status_code=201, include_in_schema=False)
async def create_session(
    payload: SessionCreate,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SessionCreateResult:
    record = await record_session(db, user=user, payload=payload)

    return SessionCreateResult(
        created=record.created,
        duplicate=record.duplicate,
        session=SessionOut.model_validate(record.session),
        sparks_awarded=record.sparks_awarded,
        lap_sparks_balance=record.lap_sparks_balance,
        message="Session saved." if record.created else "Session already synced.",
    )


@router.get("", response_model=SessionListResponse)
@router.get("/", response_model=SessionListResponse, include_in_schema=False)
async def get_sessions(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    activity: str | None = Query(default=None, max_length=80),
    session_type: str | None = Query(default=None, pattern="^(focus|break)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> SessionListResponse:
    data = await list_sessions(
        db,
        user=user,
        date_from=date_from,
        date_to=date_to,
        activity=activity,
        session_type=session_type,
        limit=limit,
        offset=offset,
    )
    return SessionListResponse.model_validate(data)


@router.post("/sync", response_model=SessionSyncResponse)
async def sync_sessions(
    payload: SessionSyncRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SessionSyncResponse:
    raw_results = await record_sync_batch(
        db,
        user=user,
        raw_sessions=payload.sessions,
    )

    results = [SessionSyncItemResult.model_validate(item) for item in raw_results]
    created = sum(1 for item in results if item.status == "created")
    duplicates = sum(1 for item in results if item.status == "duplicate")
    errors = sum(1 for item in results if item.status == "error")

    return SessionSyncResponse(
        created=created,
        duplicates=duplicates,
        errors=errors,
        results=results,
        lap_sparks_balance=int(user.lap_sparks or 0),
    )


@router.delete("", response_model=Message)
@router.delete("/", response_model=Message, include_in_schema=False)
async def delete_all_sessions(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Message:
    """Clear synced session history while keeping the Sparks balance."""

    deleted = await clear_sessions(db, user=user)
    return Message(message=f"Cleared {deleted} synced session(s).")


@router.delete("/{session_uuid}", response_model=Message)
async def delete_one_session(
    session_uuid: str,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Message:
    deleted = await delete_session(db, user=user, session_uuid=session_uuid)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    return Message(message="Session deleted.")
