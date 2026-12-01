from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, Response
from sqlalchemy import select

from app.dependencies import Database
from app.models.research import ResearchSession
from app.schemas.jobs import ResearchCreate, ResearchView
from app.services.auth_service import ActiveSession
from app.services.research_jobs import (
    ACTIVE,
    cancel_job,
    create_job,
    get_owned,
    publish_job,
    retry_job,
)

router = APIRouter(prefix="/research", tags=["research"])


@router.post("", response_model=ResearchView, status_code=202)
def submit_research(
    payload: ResearchCreate,
    request: Request,
    db: Database,
    session: ActiveSession,
    tasks: BackgroundTasks,
    key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)
    ] = None,
) -> ResearchSession:
    limit = request.app.state.settings.research_max_active_per_user
    job = create_job(db, session.user_id, payload, key or str(uuid4()), limit)
    if job.status == "queued":
        tasks.add_task(publish_job, job.id, job.attempt)
    return job


@router.get("", response_model=list[ResearchView])
def list_research(
    db: Database,
    session: ActiveSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[ResearchSession]:
    return list(
        db.scalars(
            select(ResearchSession)
            .where(
                ResearchSession.user_id == session.user_id,
            )
            .order_by(ResearchSession.created_at.desc(), ResearchSession.id)
            .offset(offset)
            .limit(limit)
        )
    )


@router.get("/{research_id}", response_model=ResearchView)
def get_research(research_id: UUID, db: Database, session: ActiveSession) -> ResearchSession:
    return get_owned(db, research_id, session.user_id)


@router.post("/{research_id}/cancel", response_model=ResearchView)
def cancel_research(research_id: UUID, db: Database, session: ActiveSession) -> ResearchSession:
    job = get_owned(db, research_id, session.user_id, lock=True)
    cancel_job(db, job)
    return job


@router.post("/{research_id}/retry", response_model=ResearchView, status_code=202)
def retry_research(
    research_id: UUID,
    request: Request,
    db: Database,
    session: ActiveSession,
    tasks: BackgroundTasks,
) -> ResearchSession:
    job = get_owned(db, research_id, session.user_id, lock=True)
    retry_job(db, job, request.app.state.settings.research_max_active_per_user)
    tasks.add_task(publish_job, job.id, job.attempt)
    return job


@router.delete("/{research_id}", status_code=204)
def delete_research(
    research_id: UUID,
    request: Request,
    db: Database,
    session: ActiveSession,
) -> Response:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg import Error as PostgresError
    from sqlalchemy.engine import make_url

    from app.services.research_jobs import workflow_id

    job = get_owned(db, research_id, session.user_id, lock=True)
    if job.status in ACTIVE:
        raise HTTPException(409, "research_active")
    url = make_url(request.app.state.settings.database_url).set(drivername="postgresql")
    try:
        with PostgresSaver.from_conn_string(url.render_as_string(hide_password=False)) as saver:
            for attempt in range(1, job.attempt + 1):
                saver.delete_thread(str(workflow_id(job.id, attempt)))
    except PostgresError:
        raise HTTPException(503, "checkpoint_storage_unavailable") from None
    db.delete(job)
    db.commit()
    return Response(status_code=204)
