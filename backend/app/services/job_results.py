from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.graph.state import ResearchState
from app.models.research import (
    AgentExecution,
    Citation,
    Evidence,
    Report,
    ResearchSession,
    ResearchTask,
    Source,
)
from app.schemas.evidence import Evidence as ExtractedEvidence
from app.schemas.reports import Report as GraphReport
from app.schemas.research import ResearchPlan
from app.schemas.sources import CollectedSource
from app.services.research_jobs import ACTIVE, add_event
from app.tools.evidence.citation_manager import CitationManager


class ArtifactError(Exception):
    """Final state that cannot be stored consistently; `code` is safe to show users."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


STAGE_EVENTS = {
    "create_research_plan": "planner.completed",
    "execute_research": "search.completed",
    "additional_research": "search.completed",
    "extract_evidence": "evidence.extracted",
    "analyze_evidence": "analysis.completed",
    "verify_claims": "verification.completed",
    "generate_report": "writer.completed",
    "review_report": "reviewer.completed",
}


def record_progress(db: Session, job: ResearchSession, state: ResearchState) -> None:
    existing = db.scalars(
        select(AgentExecution.sequence).where(
            AgentExecution.research_id == job.id,
            AgentExecution.attempt == job.attempt,
        )
    ).all()
    last = max(existing, default=0)
    job.source_count = len(state.get("sources", []))
    job.evidence_count = len(state.get("evidence", []))
    job.token_usage = state["token_usage"]
    for sequence, metric in enumerate(state["execution_metrics"], 1):
        if sequence <= last:
            continue
        stage = metric["stage"]
        finished = datetime.fromisoformat(metric["timestamp"])
        error_code = next(
            (error["code"] for error in reversed(state["errors"]) if error["stage"] == stage), None
        )
        db.add(
            AgentExecution(
                research_id=job.id,
                attempt=job.attempt,
                sequence=sequence,
                agent_name=stage,
                execution_status=metric["status"],
                input_metadata={},
                output_metadata={},
                token_usage={"total_tokens": metric["token_delta"]},
                duration_ms=metric["duration_ms"],
                error_message=error_code,
                started_at=finished - timedelta(milliseconds=metric["duration_ms"]),
                completed_at=finished,
            )
        )
        kind = STAGE_EVENTS.get(stage, "research.stage_completed")
        if metric["status"] != "ok":
            kind = "research.stage_stopped"
        add_event(
            db,
            job,
            f"stage:{sequence}",
            kind,
            stage=stage,
            status=metric["status"],
            source_count=job.source_count,
            evidence_count=job.evidence_count,
        )


def attempt_row(db: Session, research_id: UUID, attempt: int) -> ResearchSession | None:
    return db.scalar(
        select(ResearchSession)
        .where(
            ResearchSession.id == research_id,
            ResearchSession.attempt == attempt,
            ResearchSession.status.in_(ACTIVE),
        )
        .with_for_update()
    )


def finish_job(db: Session, job: ResearchSession, state: ResearchState) -> None:
    record_progress(db, job, state)
    status = "cancelled" if job.cancel_requested else state["workflow_status"]
    if status in {"completed", "incomplete", "needs_human_review"}:
        persist_artifacts(db, job, state)
    job.status = status
    job.error_code = (
        state["errors"][-1]["code"] if state["errors"] and status != "cancelled" else None
    )
    job.completed_at = datetime.now(UTC)
    add_event(db, job, "finished", f"research.{status}", status=status, error_code=job.error_code)


def persist_artifacts(db: Session, job: ResearchSession, state: ResearchState) -> None:
    collected = [CollectedSource.model_validate(raw) for raw in state.get("sources", [])]
    passages = [ExtractedEvidence.model_validate(raw) for raw in state.get("evidence", [])]
    sources = {}
    for item in collected:
        row = Source(
            research_id=job.id,
            attempt=job.attempt,
            source_key=item.id,
            title=item.title,
            url=item.resolved_url or item.url,
            author=item.author,
            publication_date=item.publication_date,
            retrieved_at=item.retrieved_at,
            publisher=item.publisher,
            source_type=item.source_type,
            extracted_content=item.extracted_content,
            content_hash=item.content_hash,
            retrieval_status=item.retrieval_status,
            provenance={
                "original_url": item.url,
                "providers": item.discovered_by,
                "queries": item.queries,
                "tasks": state.get("source_tasks", {}).get(item.id, []),
                "error_code": item.error_code,
            },
        )
        db.add(row)
        sources[item.id] = row
    db.flush()
    evidence = {}
    for item in passages:
        row = Evidence(
            research_id=job.id,
            attempt=job.attempt,
            source_id=sources[item.source_id].id,
            evidence_key=item.id,
            claim_text=item.claim_text,
            supporting_passage=item.supporting_passage,
            section_heading=item.section_heading,
            page_number=item.page_number,
            extraction_metadata=item.model_dump(
                mode="json",
                include={
                    "char_start",
                    "char_end",
                    "extracted_at",
                    "evidence_type",
                },
            ),
        )
        db.add(row)
        evidence[item.id] = row
    db.flush()
    by_evidence: dict[str, set[str]] = {}
    assessments: dict[str, list[dict]] = {}
    for claim in state.get("claims", []):
        supporting = set(claim["supporting_evidence_ids"]) & evidence.keys()
        contradicting = set(claim["contradicting_evidence_ids"]) & evidence.keys()
        for key in supporting | contradicting:
            is_contradicting = key in contradicting
            by_evidence.setdefault(key, set()).add(claim["claim_id"])
            assessments.setdefault(key, []).append(
                {
                    "claim_id": claim["claim_id"],
                    "claim_text": claim["claim_text"],
                    "status": claim["status"],
                    "explanation": claim["explanation"],
                    "citation_mismatch": claim.get("citation_mismatch", False),
                    "relationship": "contradicts" if is_contradicting else "supports",
                    "opposing_evidence": [
                        {
                            "source_id": str(evidence[other].source_id),
                            "evidence_id": str(evidence[other].id),
                        }
                        for other in sorted(supporting if is_contradicting else contradicting)
                        if other != key
                    ],
                }
            )
    for key, items in assessments.items():
        row = evidence[key]
        row.extraction_metadata = {**row.extraction_metadata, "assessments": items}
    if raw_plan := state.get("research_plan"):
        planned = ResearchPlan.model_validate(raw_plan)
        tried = {query.casefold() for query in state.get("research_queries_tried", [])}
        for task in planned.subtasks:
            for query in dict.fromkeys(task.search_queries):
                searched = query.casefold() in tried
                db.add(
                    ResearchTask(
                        research_id=job.id,
                        attempt=job.attempt,
                        task_key=task.id,
                        task_description=task.description,
                        search_query=query,
                        priority=task.priority,
                        status="searched" if searched else "not_run",
                        completed_at=datetime.now(UTC) if searched else None,
                    )
                )
    if not (raw_report := state.get("report")):
        return
    report = GraphReport.model_validate(raw_report)
    row = Report(
        research_id=job.id,
        attempt=job.attempt,
        version=report.version,
        title=report.title,
        abstract=report.abstract,
        content_markdown=report.content_markdown,
        status=report.status.value,
        quality_score=report.quality_score,
    )
    db.add(row)
    db.flush()
    manager = CitationManager(collected, passages)
    for key in report.cited_source_keys:
        source_id = manager.source_id_for(key)
        if source_id is None:
            raise ArtifactError("unresolvable_report_citation")
        for passage in manager.evidence_for(key):
            for claim_id in by_evidence.get(passage.id, {None}):
                db.add(
                    Citation(
                        report_id=row.id,
                        source_id=sources[source_id].id,
                        evidence_id=evidence[passage.id].id,
                        claim_id=claim_id,
                        citation_key=key,
                    )
                )
