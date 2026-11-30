from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from app.dependencies import Database
from app.models.research import AgentExecution, Citation, Evidence, Report, ResearchSession, Source
from app.schemas.jobs import AgentExecutionView, EvidenceView, ReportView, SourceDetail, SourceView
from app.services.auth_service import ActiveSession
from app.services.research_jobs import get_owned

router = APIRouter(tags=["research artifacts"])


@router.get("/research/{research_id}/sources", response_model=list[SourceView])
def list_sources(research_id: UUID, db: Database, session: ActiveSession) -> list[Source]:
    job = get_owned(db, research_id, session.user_id)
    return list(
        db.scalars(
            select(Source)
            .where(
                Source.research_id == job.id,
                Source.attempt == job.attempt,
            )
            .order_by(Source.source_key)
        )
    )


def owned_source(db: Database, source_id: UUID, owner: UUID) -> Source:
    row = db.scalar(
        select(Source)
        .join(ResearchSession, Source.research_id == ResearchSession.id)
        .where(Source.id == source_id, ResearchSession.user_id == owner)
    )
    if row is None:
        raise HTTPException(404, "source_not_found")
    return row


@router.get("/sources/{source_id}", response_model=SourceDetail)
def get_source(source_id: UUID, db: Database, session: ActiveSession) -> Source:
    return owned_source(db, source_id, session.user_id)


@router.get("/sources/{source_id}/evidence", response_model=list[EvidenceView])
def list_evidence(source_id: UUID, db: Database, session: ActiveSession) -> list[Evidence]:
    source = owned_source(db, source_id, session.user_id)
    return list(
        db.scalars(
            select(Evidence).where(Evidence.source_id == source.id).order_by(Evidence.evidence_key)
        )
    )


@router.get("/research/{research_id}/agents", response_model=list[AgentExecutionView])
def list_agents(research_id: UUID, db: Database, session: ActiveSession) -> list[AgentExecution]:
    job = get_owned(db, research_id, session.user_id)
    return list(
        db.scalars(
            select(AgentExecution)
            .where(
                AgentExecution.research_id == job.id,
                AgentExecution.attempt == job.attempt,
            )
            .order_by(AgentExecution.sequence)
        )
    )


def owned_report(db: Database, report_id: UUID, owner: UUID) -> Report:
    row = db.scalar(
        select(Report)
        .join(ResearchSession, Report.research_id == ResearchSession.id)
        .where(Report.id == report_id, ResearchSession.user_id == owner)
    )
    if row is None:
        raise HTTPException(404, "report_not_found")
    return row


def report_view(db: Database, row: Report) -> ReportView:
    citations = list(
        db.scalars(
            select(Citation)
            .where(Citation.report_id == row.id)
            .order_by(Citation.citation_key, Citation.id)
        )
    )
    return ReportView.model_validate({**vars(row), "citations": citations})


@router.get("/research/{research_id}/report")
def latest_report(research_id: UUID, db: Database, session: ActiveSession) -> ReportView:
    job = get_owned(db, research_id, session.user_id)
    row = db.scalar(
        select(Report)
        .where(Report.research_id == job.id, Report.attempt == job.attempt)
        .order_by(Report.version.desc())
        .limit(1)
    )
    if row is None:
        raise HTTPException(404, "report_not_found")
    return report_view(db, row)


@router.get("/reports/{report_id}")
def get_report(report_id: UUID, db: Database, session: ActiveSession) -> ReportView:
    return report_view(db, owned_report(db, report_id, session.user_id))


@router.get(
    "/reports/{report_id}/export/markdown",
    response_class=Response,
    responses={200: {"content": {"text/markdown": {}}}},
)
def export_markdown(report_id: UUID, db: Database, session: ActiveSession) -> Response:
    row = owned_report(db, report_id, session.user_id)
    return Response(
        row.content_markdown,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="research-{report_id}.md"',
        },
    )


@router.get(
    "/reports/{report_id}/export/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def export_pdf(report_id: UUID, db: Database, session: ActiveSession) -> Response:
    from app.services.report_export import render_pdf

    row = owned_report(db, report_id, session.user_id)
    return Response(
        render_pdf(row.content_markdown),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="research-{report_id}.pdf"',
        },
    )
