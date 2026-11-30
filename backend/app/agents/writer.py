import re
from time import perf_counter

from app.agents.base import AgentError, AgentOutputError, AgentResult, BaseAgent
from app.agents.prompting import untrusted_block
from app.llm.base import ChatMessage, TokenUsage
from app.schemas.agents import AnalysisResult, ReviewResult, VerificationReport
from app.schemas.reports import SECTION_ORDER, Report, ReportDraft
from app.schemas.research import ResearchPlan
from app.tools.evidence.citation_manager import CitationManager

SYSTEM = (
    "You are the Writer of a research team. Write a professional, well-structured research report "
    "using ONLY the verified findings provided. Cite sources inline with their keys, for example "
    "[S1] or [S1, S2], placed next to the claim they support. Use only the allowed citation keys "
    "and never write URLs, references, authors, or dates yourself: the reference list is added "
    "automatically. Claim status rules: SUPPORTED claims may be stated plainly with citations; "
    "PARTIALLY_SUPPORTED claims must be hedged and say what is and is not supported; "
    "INSUFFICIENT_EVIDENCE claims must not be stated as established (mention them only as "
    "unverified, or under Research Gaps); CONTRADICTED claims belong under Conflicting Findings, "
    "presenting each side with its citations. Begin any statement that is your own inference "
    "with 'Interpretation:' and keep it separate from sourced findings. Preserve disagreements "
    "between sources. Do not add facts that are not in the provided material. Write each section "
    "body as Markdown without its own top-level headings."
)
MAX_ATTEMPTS = 2


class WriterAgent(BaseAgent):
    name = "writer"

    async def run(
        self,
        plan: ResearchPlan,
        analysis: AnalysisResult,
        verification: VerificationReport,
        manager: CitationManager,
        *,
        feedback: ReviewResult | None = None,
        version: int = 1,
    ) -> AgentResult[Report]:
        if not manager.keys:
            raise AgentError("no_citable_sources")
        started = perf_counter()
        user = self._brief(plan, analysis, verification, manager, feedback)
        usage = TokenUsage()
        followup: list[ChatMessage] = []
        for _attempt in range(MAX_ATTEMPTS):
            structured = await self._generate(SYSTEM, user, ReportDraft, feedback=followup)
            usage = usage + structured.usage
            problems = self._problems(structured.parsed, manager)
            if not problems:
                report = assemble_report(structured.parsed, manager, version)
                return self._result(report, usage, started)
            followup = [
                ChatMessage(role="assistant", content=structured.parsed.model_dump_json()),
                ChatMessage(
                    role="user",
                    content="Fix these problems and return the full corrected JSON: "
                    + "; ".join(problems),
                ),
            ]
        raise AgentOutputError("invalid_citations")

    @staticmethod
    def _problems(draft: ReportDraft, manager: CitationManager) -> list[str]:
        text = "\n".join([draft.title, draft.abstract, *(s.body_markdown for s in draft.sections)])
        problems = []
        if unknown := manager.unknown_keys(text):
            problems.append(
                f"unknown citation keys {unknown}; allowed keys are {', '.join(manager.keys)}"
            )
        if urls := manager.unknown_urls(text):
            problems.append(f"remove URLs that are not provided sources: {urls}")
        return problems

    @staticmethod
    def _brief(
        plan: ResearchPlan,
        analysis: AnalysisResult,
        verification: VerificationReport,
        manager: CitationManager,
        feedback: ReviewResult | None,
    ) -> str:
        claim_lines = []
        for result in verification.results:
            support = [manager.key_for_source(s) for s in result.supporting_source_ids]
            against = [manager.key_for_source(s) for s in result.contradicting_source_ids]
            quotes = " | ".join(f'"{p[:300]}"' for p in result.supporting_passages[:2])
            claim_lines.append(
                f"{result.claim_id} [{result.status.value}] {result.claim_text} "
                f"(supported by: {', '.join(f'[{k}]' for k in support if k) or 'none'}; "
                f"contradicted by: {', '.join(f'[{k}]' for k in against if k) or 'none'}) "
                f"{quotes}"
            )

        def cite(evidence_ids: list[str]) -> str:
            keys = dict.fromkeys(manager.key_for_evidence(e) for e in evidence_ids)
            return ", ".join(f"[{key}]" for key in keys if key) or "no citation"

        extras = [
            "Interpretations (your own inference, label them):",
            *[f"- {f.statement}" for f in analysis.main_findings if f.kind == "interpretation"],
            "Limitations:",
            *[f"- {f.statement}" for f in analysis.limitations],
            "Research gaps:",
            *[f"- {gap}" for gap in analysis.research_gaps],
            "Unanswered questions:",
            *[f"- {q}" for q in analysis.unanswered_questions],
            "Competing findings:",
            *[
                f"- {c.topic}: "
                + " vs ".join(f"{p.statement} ({cite(p.evidence_ids)})" for p in c.positions)
                for c in analysis.competing_findings
            ],
        ]
        parts = [
            f"Research objective: {plan.research_objective}",
            "Research questions: " + "; ".join(plan.research_questions),
            f"Allowed citation keys: {', '.join(manager.keys)}",
            "Verified claims (derived from untrusted sources):",
            untrusted_block("verified_claims", "\n".join(claim_lines)),
            "Analysis notes (derived from untrusted sources):",
            untrusted_block("analysis", "\n".join(extras)),
        ]
        if feedback:
            notes = [
                *feedback.improvement_suggestions,
                *feedback.citation_issues,
                *[f"Missing section: {s}" for s in feedback.missing_sections],
                *[f"Unsupported claim: {c}" for c in feedback.unsupported_claims],
            ]
            parts += [
                "This is a revision. Address this reviewer feedback:",
                untrusted_block("reviewer_feedback", "\n".join(notes)),
            ]
        return "\n".join(parts)


def assemble_report(draft: ReportDraft, manager: CitationManager, version: int) -> Report:
    """Builds the final Markdown. References come from stored sources, never from the model."""
    by_heading = {section.heading: section.body_markdown for section in draft.sections}
    body = "\n\n".join(
        f"## {heading}\n\n{_demote_headings(by_heading[heading])}" for heading in SECTION_ORDER
    )
    narrative = f"## Abstract\n\n{draft.abstract.strip()}\n\n{body}"
    cited = manager.cited_keys(f"{draft.title}\n{narrative}")
    references = manager.bibliography(cited)
    markdown = f"# {draft.title.strip()}\n\n{narrative}\n\n## References\n\n{references}\n"
    return Report(
        title=draft.title.strip(),
        abstract=draft.abstract.strip(),
        content_markdown=markdown,
        cited_source_keys=cited,
        version=version,
    )


def _demote_headings(body: str) -> str:
    return re.sub(r"(?m)^#{1,6}\s+", "### ", body.strip())
