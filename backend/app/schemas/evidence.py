from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

EvidenceType = Literal[
    "fact", "statistic", "definition", "method", "result", "limitation", "opinion"
]


class ExtractedPassage(BaseModel):
    """What the model returns for one chunk; passages are verified against the source."""

    claim: str = Field(min_length=5, max_length=600)
    passage: str = Field(min_length=15, max_length=1500)
    evidence_type: EvidenceType
    section_heading: str | None


class ExtractionOutput(BaseModel):
    items: list[ExtractedPassage] = Field(max_length=20)


class Evidence(BaseModel):
    id: str = Field(pattern=r"^E\d+$")
    source_id: str
    claim_text: str
    supporting_passage: str
    section_heading: str | None = None
    page_number: int | None = None
    char_start: int | None = None
    char_end: int | None = None
    evidence_type: EvidenceType
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
