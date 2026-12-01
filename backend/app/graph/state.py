from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, NotRequired, TypedDict
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.research import ResearchOptions

type Payload = dict[str, Any]


class WorkflowStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    INCOMPLETE = "incomplete"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_research_iterations: int = Field(default=2, ge=1, le=5)
    max_report_revisions: int = Field(default=2, ge=0, le=2)
    min_support_ratio: float = Field(default=0.6, ge=0, le=1)
    max_tokens: int = Field(default=160_000, ge=1024, le=4_000_000)
    stage_timeout_seconds: float = Field(default=300, gt=0, le=3600)
    run_timeout_seconds: float = Field(default=1200, gt=0, le=14_400)


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research_id: UUID = Field(default_factory=uuid4)
    user_id: UUID
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]
    options: ResearchOptions = Field(default_factory=ResearchOptions)


class ExecutionMetric(TypedDict):
    stage: str
    status: str
    duration_ms: int
    token_delta: int
    timestamp: str


class WorkflowError(TypedDict):
    stage: str
    code: str


class ResearchState(TypedDict):
    research_id: str
    user_id: str
    query: str
    research_options: Payload
    policy: Payload
    execution_config: NotRequired[Payload]
    deadline: str
    workflow_status: str
    retry_count: int
    revision_count: int
    token_usage: dict[str, int]
    tokens_charged: int
    execution_metrics: list[ExecutionMetric]
    errors: list[WorkflowError]
    research_plan: NotRequired[Payload]
    search_tasks: NotRequired[list[str]]
    sources: NotRequired[list[Payload]]
    source_tasks: NotRequired[dict[str, list[str]]]
    evidence: NotRequired[list[Payload]]
    extracted_source_ids: NotRequired[list[str]]
    analysis: NotRequired[Payload | None]
    claims: NotRequired[list[Payload]]
    verification_results: NotRequired[Payload]
    report: NotRequired[Payload]
    review_result: NotRequired[Payload]
    report_status: NotRequired[str]
    evidence_sufficient: NotRequired[bool]
    research_queries_tried: NotRequired[list[str]]
    additional_queries: NotRequired[list[str]]
    warnings: NotRequired[list[str]]


def initial_state(request: ResearchRequest, policy: RunPolicy, deadline: datetime) -> ResearchState:
    return ResearchState(
        research_id=str(request.research_id),
        user_id=str(request.user_id),
        query=request.query,
        research_options=request.options.model_dump(mode="json"),
        policy=policy.model_dump(mode="json"),
        deadline=deadline.isoformat(),
        workflow_status=WorkflowStatus.RUNNING.value,
        retry_count=0,
        revision_count=0,
        token_usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        tokens_charged=0,
        execution_metrics=[],
        errors=[],
    )
