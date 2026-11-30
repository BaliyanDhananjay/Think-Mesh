from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.research import ResearchOptions

JobStatus = Literal[
    "queued",
    "running",
    "completed",
    "incomplete",
    "needs_human_review",
    "failed",
    "cancelled",
]


class ResearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]
    title: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None
    options: ResearchOptions = Field(default_factory=ResearchOptions)


class ORMView(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ResearchView(ORMView):
    id: UUID
    title: str
    research_query: str
    research_options: ResearchOptions
    status: JobStatus
    attempt: int
    cancel_requested: bool
    error_code: str | None
    source_count: int
    evidence_count: int
    token_usage: dict[str, int]
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class SourceView(ORMView):
    id: UUID
    source_key: str
    title: str | None
    url: str
    author: str | None
    publication_date: str | None
    retrieved_at: datetime | None
    publisher: str | None
    source_type: str
    content_hash: str | None
    retrieval_status: str


class SourceDetail(SourceView):
    extracted_content: str | None
    provenance: dict


class EvidenceView(ORMView):
    id: UUID
    source_id: UUID
    evidence_key: str
    claim_text: str
    supporting_passage: str
    section_heading: str | None
    page_number: int | None
    extraction_metadata: dict


class AgentExecutionView(ORMView):
    id: UUID
    attempt: int
    sequence: int
    agent_name: str
    execution_status: str
    token_usage: dict[str, int]
    duration_ms: int
    error_message: str | None
    started_at: datetime
    completed_at: datetime


class CitationView(ORMView):
    source_id: UUID
    evidence_id: UUID | None
    claim_id: str | None
    citation_key: str


class ReportView(ORMView):
    id: UUID
    research_id: UUID
    version: int
    title: str
    abstract: str
    content_markdown: str
    status: str
    quality_score: float | None
    created_at: datetime
    citations: list[CitationView]


class ProgressView(ORMView):
    id: int
    attempt: int
    event_type: str
    summary: dict
    created_at: datetime
