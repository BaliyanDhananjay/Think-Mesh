from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.research import Query
from app.schemas.sources import CollectionResult


class AnalysisFinding(BaseModel):
    statement: str = Field(min_length=5, max_length=800)
    kind: Literal["source_backed", "interpretation"]
    evidence_ids: list[str]


class Position(BaseModel):
    statement: str = Field(min_length=5, max_length=600)
    evidence_ids: list[str]


class CompetingFinding(BaseModel):
    topic: str = Field(min_length=3, max_length=300)
    positions: list[Position] = Field(min_length=2, max_length=5)


class AnalysisResult(BaseModel):
    main_findings: list[AnalysisFinding] = Field(max_length=25)
    supporting_evidence_ids: list[str]
    competing_findings: list[CompetingFinding] = Field(max_length=10)
    limitations: list[AnalysisFinding] = Field(max_length=15)
    research_gaps: list[str] = Field(max_length=12)
    unanswered_questions: list[str] = Field(max_length=12)


class ClaimStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ClaimJudgement(BaseModel):
    """Model output for one atomic claim; ids are checked against stored evidence."""

    finding_index: int | None
    claim_text: str = Field(min_length=5, max_length=600)
    status: ClaimStatus
    supporting_evidence_ids: list[str]
    contradicting_evidence_ids: list[str]
    explanation: str = Field(min_length=3, max_length=800)


class VerificationOutput(BaseModel):
    judgements: list[ClaimJudgement] = Field(max_length=40)
    suggested_queries: list[Query] = Field(max_length=5)


class VerificationResult(BaseModel):
    claim_id: str
    claim_text: str
    supporting_source_ids: list[str]
    contradicting_source_ids: list[str]
    supporting_evidence_ids: list[str]
    contradicting_evidence_ids: list[str]
    supporting_passages: list[str]
    status: ClaimStatus
    explanation: str
    citation_mismatch: bool = False


class VerificationReport(BaseModel):
    results: list[VerificationResult]
    suggested_queries: list[str]
    unverified_finding_indices: list[int] = Field(default_factory=list)

    @property
    def insufficient_claim_ids(self) -> list[str]:
        return [
            result.claim_id
            for result in self.results
            if result.status == ClaimStatus.INSUFFICIENT_EVIDENCE
        ]

    @property
    def support_ratio(self) -> float:
        if not self.results:
            return 0.0
        supported = {ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED}
        return sum(result.status in supported for result in self.results) / len(self.results)


class ReviewJudgement(BaseModel):
    quality_score: float = Field(ge=0, le=1)
    objectives_addressed: bool
    contradictions_acknowledged: bool
    unsupported_claims: list[str] = Field(max_length=20)
    irrelevant_content: list[str] = Field(max_length=10)
    improvement_suggestions: list[str] = Field(max_length=12)


class ReviewResult(BaseModel):
    approved: bool
    quality_score: float = Field(ge=0, le=1)
    missing_sections: list[str]
    citation_issues: list[str]
    unsupported_claims: list[str]
    improvement_suggestions: list[str]


class ResearchOutput(BaseModel):
    collection: CollectionResult
    source_tasks: dict[str, list[str]]
