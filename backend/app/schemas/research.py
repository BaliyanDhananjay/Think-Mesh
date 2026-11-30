from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, NamedTuple

from pydantic import BaseModel, Field, StringConstraints, model_validator

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
SourceCategory = Literal["web", "academic", "documentation", "institutional"]


class ResearchDepth(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class DepthLimits(NamedTuple):
    max_subtasks: int
    queries_per_subtask: int
    max_queries: int
    default_sources: int


DEPTH_LIMITS = {
    ResearchDepth.QUICK: DepthLimits(3, 2, 3, 5),
    ResearchDepth.STANDARD: DepthLimits(5, 3, 6, 8),
    ResearchDepth.DEEP: DepthLimits(8, 4, 10, 15),
}


class ResearchOptions(BaseModel):
    depth: ResearchDepth = ResearchDepth.STANDARD
    domain: str | None = Field(default=None, max_length=100)
    date_from: date | None = None
    date_to: date | None = None
    source_preferences: list[Literal["web", "academic"]] = Field(
        default_factory=lambda: ["web", "academic"], min_length=1
    )
    max_sources: int | None = Field(default=None, ge=1, le=50)

    @model_validator(mode="after")
    def validate_date_range(self) -> "ResearchOptions":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        return self

    @property
    def source_budget(self) -> int:
        return self.max_sources or DEPTH_LIMITS[self.depth].default_sources


class SubTask(BaseModel):
    id: str = Field(pattern=r"^T\d+$")
    description: str = Field(min_length=5, max_length=500)
    search_queries: list[Query] = Field(min_length=1, max_length=6)
    priority: int = Field(ge=1, le=5)


class ResearchPlan(BaseModel):
    research_objective: str = Field(min_length=10, max_length=1000)
    main_topic: str = Field(min_length=2, max_length=200)
    research_questions: list[str] = Field(min_length=1, max_length=12)
    research_dimensions: list[str] = Field(max_length=12)
    subtasks: list[SubTask] = Field(min_length=1, max_length=12)
    expected_sources: list[SourceCategory] = Field(min_length=1)
    expected_evidence: list[str] = Field(max_length=12)
    research_depth: ResearchDepth
    completion_criteria: list[str] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_unique_task_ids(self) -> "ResearchPlan":
        ids = [task.id for task in self.subtasks]
        if len(ids) != len(set(ids)):
            raise ValueError("subtask ids must be unique")
        return self

    def prioritized_queries(self, limit: int) -> list[str]:
        """Round-robin across subtasks, highest priority first, so each topic is covered."""
        queues = [list(task.search_queries) for task in sorted(self.subtasks, key=_priority)]
        seen: set[str] = set()
        queries: list[str] = []
        for position in range(max(len(queue) for queue in queues)):
            for queue in queues:
                if position < len(queue) and queue[position].casefold() not in seen:
                    seen.add(queue[position].casefold())
                    queries.append(queue[position])
                    if len(queries) >= limit:
                        return queries
        return queries


def _priority(task: SubTask) -> int:
    return task.priority
