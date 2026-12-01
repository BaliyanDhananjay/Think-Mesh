import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.accounts import User
from app.models.research import ProgressEvent, ResearchSession
from app.schemas.jobs import ResearchCreate

logger = logging.getLogger(__name__)
ACTIVE = {"queued", "running"}
RETRIABLE = {"failed", "incomplete", "cancelled", "needs_human_review"}
MAX_ATTEMPTS = 3


def workflow_id(research_id: UUID, attempt: int) -> UUID:
    return uuid5(research_id, f"thinkmesh:attempt:{attempt}")


def get_owned(
    db: Session, research_id: UUID, owner: UUID, *, lock: bool = False
) -> ResearchSession:
    statement = select(ResearchSession).where(
        ResearchSession.id == research_id,
        ResearchSession.user_id == owner,
    )
    job = db.scalar(statement.with_for_update() if lock else statement)
    if job is None:
        raise HTTPException(404, "research_not_found")
    return job


def add_event(db: Session, job: ResearchSession, key: str, kind: str, **summary) -> None:
    db.execute(
        insert(ProgressEvent)
        .values(
            research_id=job.id,
            attempt=job.attempt,
            event_key=key,
            event_type=kind,
            summary=summary,
        )
        .on_conflict_do_nothing(index_elements=["research_id", "attempt", "event_key"])
    )


def ensure_capacity(db: Session, owner: UUID, max_active: int) -> None:
    # Locking the account row serialises one user's submissions, so the count stays exact.
    db.execute(select(User.id).where(User.id == owner).with_for_update())
    active = db.scalar(
        select(func.count())
        .select_from(ResearchSession)
        .where(ResearchSession.user_id == owner, ResearchSession.status.in_(ACTIVE))
    )
    if active >= max_active:
        raise HTTPException(429, "research_limit_reached")


def create_job(
    db: Session,
    owner: UUID,
    payload: ResearchCreate,
    key: str,
    max_active: int,
) -> ResearchSession:
    identifier = uuid4()
    title = payload.title or payload.query[:200]
    options = payload.options.model_dump(mode="json")
    replay = db.scalar(
        select(ResearchSession.id).where(
            ResearchSession.user_id == owner,
            ResearchSession.idempotency_key == key,
        )
    )
    if replay is None:
        ensure_capacity(db, owner, max_active)
    inserted = db.scalar(
        insert(ResearchSession)
        .values(
            id=identifier,
            user_id=owner,
            title=title,
            research_query=payload.query,
            research_options=options,
            workflow_id=workflow_id(identifier, 1),
            idempotency_key=key,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
        .returning(ResearchSession.id)
    )
    job = db.scalar(
        select(ResearchSession).where(
            ResearchSession.user_id == owner,
            ResearchSession.idempotency_key == key,
        )
    )
    if job is None:
        raise HTTPException(503, "research_storage_unavailable")
    if (job.title, job.research_query, job.research_options) != (title, payload.query, options):
        raise HTTPException(409, "idempotency_key_conflict")
    if inserted:
        add_event(db, job, "queued", "research.queued", status="queued")
    db.commit()
    return job


def cancel_job(db: Session, job: ResearchSession) -> None:
    if job.status in ACTIVE:
        job.cancel_requested = True
        if job.status == "queued":
            job.status = "cancelled"
            job.completed_at = datetime.now(UTC)
            add_event(db, job, "finished", "research.cancelled", status="cancelled")
        else:
            add_event(db, job, "cancel_requested", "research.cancel_requested", status="running")
    db.commit()


def retry_job(db: Session, job: ResearchSession, max_active: int) -> None:
    if job.status == "queued" and job.attempt > 1:
        db.commit()
        return
    if job.status not in RETRIABLE or job.attempt >= MAX_ATTEMPTS:
        raise HTTPException(409, "research_not_retriable")
    ensure_capacity(db, job.user_id, max_active)
    job.attempt += 1
    job.workflow_id = workflow_id(job.id, job.attempt)
    job.status, job.cancel_requested, job.completed_at, job.error_code = "queued", False, None, None
    job.source_count, job.evidence_count, job.token_usage = 0, 0, {}
    add_event(db, job, "queued", "research.queued", status="queued")
    db.commit()


def publish_job(research_id: UUID, attempt: int) -> None:
    from celery.exceptions import CeleryError
    from kombu.exceptions import OperationalError

    try:
        from app.tasks.celery_app import celery_app

        celery_app.send_task(
            "thinkmesh.execute_research", args=[str(research_id), attempt], retry=False
        )
    except (CeleryError, OperationalError, RuntimeError, OSError):
        logger.warning("research.publish_deferred", extra={"research_id": str(research_id)})
