from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

SectionName = Literal[
    "Research Objective",
    "Introduction",
    "Background",
    "Research Methodology",
    "Detailed Findings",
    "Comparative Analysis",
    "Applications",
    "Advantages",
    "Limitations",
    "Conflicting Findings",
    "Research Gaps",
    "Future Directions",
    "Conclusion",
]

SECTION_ORDER: tuple[str, ...] = SectionName.__args__
# Sections that make factual claims and therefore need citations.
CLAIM_SECTIONS = frozenset(
    {
        "Detailed Findings",
        "Comparative Analysis",
        "Applications",
        "Advantages",
        "Limitations",
        "Conflicting Findings",
    }
)
# Sections the assembled report must contain, including the two assembled deterministically.
REQUIRED_HEADINGS: tuple[str, ...] = ("Abstract", *SECTION_ORDER, "References")


class ReportSection(BaseModel):
    heading: SectionName
    body_markdown: str = Field(min_length=1, max_length=12000)


class ReportDraft(BaseModel):
    title: str = Field(min_length=5, max_length=200)
    abstract: str = Field(min_length=20, max_length=2500)
    sections: list[ReportSection]

    @model_validator(mode="after")
    def require_every_section_once(self) -> "ReportDraft":
        headings = [section.heading for section in self.sections]
        missing = [name for name in SECTION_ORDER if name not in headings]
        if missing:
            raise ValueError(f"missing sections: {', '.join(missing)}")
        if len(headings) != len(set(headings)):
            raise ValueError("each section must appear exactly once")
        return self


class ReportStatus(StrEnum):
    APPROVED = "approved"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    DRAFT = "draft"


class Report(BaseModel):
    title: str
    abstract: str
    content_markdown: str
    cited_source_keys: list[str]
    version: int = 1
    status: ReportStatus = ReportStatus.DRAFT
    quality_score: float | None = None
