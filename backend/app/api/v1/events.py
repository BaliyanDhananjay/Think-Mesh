import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.dependencies import Database
from app.models.accounts import AuthSession
from app.models.research import ProgressEvent, ResearchSession
from app.schemas.jobs import ProgressView
from app.services.auth_service import ActiveSession
from app.services.research_jobs import ACTIVE, get_owned

router = APIRouter(prefix="/research", tags=["progress"])
PAGE_SIZE = 100


def event_batch(
    engine: Engine,
    research_id: UUID,
    owner: UUID,
    access_digest: str,
    cursor: int,
) -> tuple[list[ProgressView], bool]:
    with Session(engine) as db:
        valid = db.scalar(
            select(AuthSession.id).where(
                AuthSession.user_id == owner,
                AuthSession.access_digest == access_digest,
                AuthSession.access_expires_at > datetime.now(UTC),
            )
        )
        status = (
            db.scalar(
                select(ResearchSession.status).where(
                    ResearchSession.id == research_id,
                    ResearchSession.user_id == owner,
                )
            )
            if valid
            else None
        )
        if status is None:
            return [], True
        rows = db.scalars(
            select(ProgressEvent)
            .where(
                ProgressEvent.research_id == research_id,
                ProgressEvent.id > cursor,
            )
            .order_by(ProgressEvent.id)
            .limit(PAGE_SIZE)
        ).all()
        return [ProgressView.model_validate(row) for row in rows], status not in ACTIVE


async def stream_events(
    request: Request,
    research_id: UUID,
    owner: UUID,
    digest: str,
    cursor: int,
) -> AsyncIterator[str]:
    engine = request.app.state.database_engine
    last_output = started = monotonic()
    while monotonic() - started < 900 and not await request.is_disconnected():
        events, finished = await run_in_threadpool(
            event_batch, engine, research_id, owner, digest, cursor
        )
        for event in events:
            cursor = event.id
            yield f"id: {event.id}\nevent: {event.event_type}\ndata: {event.model_dump_json()}\n\n"
        if events:
            last_output = monotonic()
        if len(events) == PAGE_SIZE:
            continue
        if finished:
            return
        if monotonic() - last_output >= 15:
            yield ": keepalive\n\n"
            last_output = monotonic()
        await asyncio.sleep(1)


@router.get(
    "/{research_id}/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
def research_events(
    research_id: UUID,
    request: Request,
    db: Database,
    session: ActiveSession,
    cursor: Annotated[int, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)] = 0,
) -> StreamingResponse:
    get_owned(db, research_id, session.user_id)
    owner, digest = session.user_id, session.access_digest
    db.rollback()
    return StreamingResponse(
        stream_events(request, research_id, owner, digest, cursor),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )
