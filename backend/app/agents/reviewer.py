import re
from time import perf_counter

from app.agents.base import AgentResult, BaseAgent
from app.agents.prompting import untrusted_block
from app.schemas.agents import ClaimStatus, ReviewJudgement, ReviewResult, VerificationReport
from app.schemas.reports import CLAIM_SECTIONS, REQUIRED_HEADINGS, Report
from app.schemas.research import ResearchPlan
from app.tools.evidence.citation_manager import CitationManager

SYSTEM = (
    "You are the Reviewer of a research team. Review the report for quality. Judge: whether all "
    "research objectives and questions were addressed; whether the structure is logical and "
    "complete; whether any factual claim in the report is not backed by the verified claims you "
    "are given (list those claims); whether contradictory findings are acknowledged rather than "
    "hidden; and whether any content is irrelevant to the objective. Score overall quality from "
    "0 to 1. Be strict: do not approve work you cannot justify. Give concrete improvement "
    "suggestions."
)
_HEADING = re.compile(r"(?m)^##\s+(.+?)\s*$")
# Paragraphs, and each list item separately, so one cited bullet cannot hide an uncited one.
_UNIT_SPLIT = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*+]|\d+[.)])\s)")
_EXEMPT_PREFIXES = ("interpretation", "unverified", "note:")


def structural_checks(markdown: str, manager: CitationManager) -> tuple[list[str], list[str]]:
    """Deterministic checks the model cannot overrule: sections, citations, and URLs."""
    parts = _HEADING.split(markdown)
    sections = dict(zip(parts[1::2], parts[2::2], strict=False))
    missing = [heading for heading in REQUIRED_HEADINGS if heading not in sections]
    missing += [
        f"{heading} (empty)"
        for heading in REQUIRED_HEADINGS
        if heading in sections and heading != "References" and len(sections[heading].strip()) < 20
    ]
    issues = [f"Unknown citation key [{key}]" for key in manager.unknown_keys(markdown)]
    issues += [f"URL is not a stored source: {url}" for url in manager.unknown_urls(markdown)]
    for heading in CLAIM_SECTIONS:
        for unit in _UNIT_SPLIT.split(sections.get(heading, "").strip()):
            text = unit.strip()
            if len(text) < 40 or text.startswith(("#", "|", ">")):
                continue
            if text.lstrip("*_- ").lower().startswith(_EXEMPT_PREFIXES) or manager.cited_keys(text):
                continue
            issues.append(f"Uncited paragraph in '{heading}': {text[:60]}...")
    return missing, issues


class ReviewerAgent(BaseAgent):
    name = "reviewer"

    async def run(
        self,
        report: Report,
        plan: ResearchPlan,
        verification: VerificationReport,
        manager: CitationManager,
    ) -> AgentResult[ReviewResult]:
        started = perf_counter()
        missing, issues = structural_checks(report.content_markdown, manager)
        claims = "\n".join(f"[{r.status.value}] {r.claim_text}" for r in verification.results)
        user = "\n".join(
            [
                f"Research objective: {plan.research_objective}",
                "Research questions: " + "; ".join(plan.research_questions),
                "Completion criteria: " + "; ".join(plan.completion_criteria),
                "Verified claims and their statuses (derived from untrusted sources):",
                untrusted_block("verified_claims", claims),
                "Report to review (derived from untrusted sources):",
                untrusted_block("report", report.content_markdown),
            ]
        )
        structured = await self._generate(SYSTEM, user, ReviewJudgement)
        review = self._combine(structured.parsed, missing, issues, verification)
        return self._result(review, structured.usage, started)

    def _combine(
        self,
        judgement: ReviewJudgement,
        missing: list[str],
        issues: list[str],
        verification: VerificationReport,
    ) -> ReviewResult:
        score = min(judgement.quality_score, 0.5) if missing or issues else judgement.quality_score
        contradicted = any(r.status == ClaimStatus.CONTRADICTED for r in verification.results)
        acknowledged = judgement.contradictions_acknowledged or not contradicted
        suggestions = list(judgement.improvement_suggestions)
        suggestions += [f"Add or complete section: {name}" for name in missing]
        suggestions += [f"Fix citation problem: {issue}" for issue in issues]
        if not judgement.objectives_addressed:
            suggestions.append("Address all research objectives and questions.")
        if not acknowledged:
            suggestions.append("Acknowledge the contradictory findings explicitly.")
        suggestions += [
            f"Remove irrelevant content: {item}" for item in judgement.irrelevant_content
        ]
        approved = (
            score >= self.settings.review_quality_threshold
            and judgement.objectives_addressed
            and acknowledged
            and not missing
            and not issues
            and not judgement.unsupported_claims
        )
        return ReviewResult(
            approved=approved,
            quality_score=score,
            missing_sections=missing,
            citation_issues=issues,
            unsupported_claims=list(judgement.unsupported_claims),
            improvement_suggestions=suggestions,
        )
