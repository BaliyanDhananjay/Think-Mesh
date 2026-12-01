import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from celery.exceptions import SoftTimeLimitExceeded
from psycopg import OperationalError as PostgresOperationalError
from sqlalchemy import Engine, delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import create_database_engine
from app.graph.checkpointer import WorkflowBusy, postgres_store
from app.graph.cli import configured_runner
from app.graph.state import ResearchRequest, ResearchState, RunPolicy
from app.graph.workflow import thread_config
from app.llm.base import LLMError
from app.models.accounts import AuthSession
from app.models.research import ResearchSession
from app.schemas.research import ResearchOptions
from app.services.job_results import (
    STAGE_EVENTS,
    ArtifactError,
    attempt_row,
    finish_job,
    record_progress,
)
from app.services.research_jobs import ACTIVE, add_event, publish_job
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobInput:
    workflow_id: UUID
    owner: UUID
    query: str
    options: ResearchOptions


def begin(engine: Engine, research_id: UUID, attempt: int) -> JobInput | None:
    with Session(engine) as db, db.begin():
        job = attempt_row(db, research_id, attempt)
        if job is None:
            return None
        if job.cancel_requested:
            job.status = "cancelled"
            job.completed_at = datetime.now(UTC)
            add_event(db, job, "finished", "research.cancelled", status="cancelled")
            return None
        if job.status == "queued":
            job.status = "running"
            add_event(db, job, "started", "research.started", status="running")
        return JobInput(
            job.workflow_id,
            job.user_id,
            job.research_query,
            ResearchOptions.model_validate(job.research_options),
        )


def commit_snapshot(
    engine: Engine,
    research_id: UUID,
    attempt: int,
    state: ResearchState,
    *,
    final: bool = False,
) -> None:
    with Session(engine) as db, db.begin():
        job = attempt_row(db, research_id, attempt)
        if job is None:
            return
        if final:
            finish_job(db, job, state)
        elif state.get("execution_metrics"):
            record_progress(db, job, state)


def cancel_flag(engine: Engine, research_id: UUID, attempt: int) -> bool:
    with Session(engine) as db:
        job = db.get(ResearchSession, research_id)
        return not job or job.attempt != attempt or job.cancel_requested


def fail_job(engine: Engine, research_id: UUID, attempt: int, code: str) -> None:
    with Session(engine) as db, db.begin():
        job = attempt_row(db, research_id, attempt)
        if job is None:
            return
        job.status = "cancelled" if job.cancel_requested else "failed"
        job.error_code = None if job.cancel_requested else code
        job.completed_at = datetime.now(UTC)
        add_event(
            db,
            job,
            "finished",
            f"research.{job.status}",
            status=job.status,
            error_code=job.error_code,
        )


async def execute_job(engine: Engine, research_id: UUID, attempt: int) -> None:
    settings = get_settings()

    async def progress(state: ResearchState) -> None:
        await asyncio.to_thread(commit_snapshot, engine, research_id, attempt, state)

    def stage_event(stage: str, sequence: int) -> None:
        with Session(engine) as db, db.begin():
            job = attempt_row(db, research_id, attempt)
            if job is not None:
                kind = STAGE_EVENTS.get(stage, "research").partition(".")[0] + ".started"
                if kind == "research.started":
                    kind = "research.stage_started"
                add_event(db, job, f"stage-start:{sequence}", kind, stage=stage, status="running")

    async def stage_started(stage: str, state: ResearchState) -> None:
        await asyncio.to_thread(stage_event, stage, len(state["execution_metrics"]) + 1)

    async def cancelled(identifier: str) -> bool:
        return await asyncio.to_thread(cancel_flag, engine, research_id, attempt)

    try:
        async with postgres_store(settings.database_url) as store, store.exclusive(research_id):
            job = await asyncio.to_thread(begin, engine, research_id, attempt)
            if job is None:
                return
            try:
                config = thread_config(job.workflow_id)
                checkpoint = await store.saver.aget(config)
                prior = checkpoint["channel_values"] if checkpoint else {}
                if prior.get("workflow_status") not in (None, "running"):
                    state = prior
                else:
                    async with configured_runner(
                        store,
                        cancelled=cancelled,
                        on_progress=progress,
                        on_stage_start=stage_started,
                    ) as runner:
                        if prior.get("user_id"):
                            state = await runner.resume(job.workflow_id, job.owner)
                        else:
                            request = ResearchRequest(
                                research_id=job.workflow_id,
                                user_id=job.owner,
                                query=job.query,
                                options=job.options,
                            )
                            state = await runner.start(
                                request,
                                RunPolicy(
                                    max_tokens=settings.research_max_tokens,
                                    stage_timeout_seconds=settings.research_stage_timeout_seconds,
                                    run_timeout_seconds=settings.research_run_timeout_seconds,
                                ),
                            )
                await asyncio.to_thread(
                    commit_snapshot, engine, research_id, attempt, state, final=True
                )
            except (LLMError, ArtifactError) as error:
                await asyncio.to_thread(fail_job, engine, research_id, attempt, error.code)
            except ValueError:
                await asyncio.to_thread(
                    fail_job, engine, research_id, attempt, "workflow_configuration_changed"
                )
            except SoftTimeLimitExceeded:
                await asyncio.to_thread(
                    fail_job, engine, research_id, attempt, "workflow_deadline_exceeded"
                )
            except (OperationalError, PostgresOperationalError):
                raise
            except Exception:
                # Left running, the reconciler would redeliver the same crash every minute.
                logger.exception("research.crashed", extra={"research_id": str(research_id)})
                await asyncio.to_thread(
                    fail_job, engine, research_id, attempt, "workflow_internal_error"
                )
    except WorkflowBusy:
        return


@celery_app.task(
    name="thinkmesh.execute_research",
    ignore_result=True,
    autoretry_for=(OperationalError, PostgresOperationalError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 5},
    soft_time_limit=3060,
    time_limit=3120,
)
def execute_research(research_id: str, attempt: int) -> None:
    engine = create_database_engine(get_settings().database_url)
    if engine is None:
        raise RuntimeError("DATABASE_URL required by the worker")
    try:
        asyncio.run(execute_job(engine, UUID(research_id), attempt))
    finally:
        engine.dispose()


@celery_app.task(
    name="thinkmesh.reconcile_research", ignore_result=True, soft_time_limit=45, time_limit=60
)
def reconcile_research() -> None:
    engine = create_database_engine(get_settings().database_url)
    if engine is None:
        return
    try:
        with Session(engine) as db:
            stale = datetime.now(UTC) - timedelta(minutes=2)
            jobs = list(
                db.execute(
                    select(ResearchSession.id, ResearchSession.attempt)
                    .where(ResearchSession.status.in_(ACTIVE), ResearchSession.updated_at < stale)
                    .order_by(ResearchSession.updated_at)
                    .limit(100)
                )
            )
        for research_id, attempt in jobs:
            publish_job(research_id, attempt)
    finally:
        engine.dispose()


@celery_app.task(
    name="thinkmesh.purge_auth_sessions", ignore_result=True, soft_time_limit=45, time_limit=60
)
def purge_auth_sessions() -> None:
    engine = create_database_engine(get_settings().database_url)
    if engine is None:
        return
    try:
        with Session(engine) as db, db.begin():
            expired = AuthSession.refresh_expires_at <= datetime.now(UTC)
            db.execute(delete(AuthSession).where(expired))
    finally:
        engine.dispose()
