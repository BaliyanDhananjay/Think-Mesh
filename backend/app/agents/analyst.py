from collections.abc import Sequence
from time import perf_counter

from app.agents.base import AgentError, AgentResult, BaseAgent
from app.agents.prompting import untrusted_block
from app.schemas.agents import AnalysisFinding, AnalysisResult
from app.schemas.evidence import Evidence
from app.schemas.research import ResearchPlan
from app.schemas.sources import CollectedSource

MAX_EVIDENCE = 60
SYSTEM = (
    "You are the Analyst of a research team. Study the supplied evidence and produce a "
    "structured synthesis: main findings, competing findings where sources disagree, "
    "limitations, research gaps, and unanswered questions. Group related evidence, compare "
    "approaches, and note patterns. "
    "Every finding must say whether it is `source_backed` (directly stated by the cited "
    "evidence, with the evidence ids that state it) or `interpretation` (your own inference; "
    "evidence ids may "
    "list what it is based on). Cite only evidence ids that appear in the evidence list. Preserve "
    "disagreements between sources instead of resolving them. Do not use outside knowledge."
)


class AnalystAgent(BaseAgent):
    name = "analyst"

    async def run(
        self,
        plan: ResearchPlan,
        evidence: Sequence[Evidence],
        sources: Sequence[CollectedSource],
    ) -> AgentResult[AnalysisResult]:
        if not evidence:
            raise AgentError("no_evidence")
        started = perf_counter()
        warnings: list[str] = []
        shown = list(evidence[:MAX_EVIDENCE])
        if len(evidence) > MAX_EVIDENCE:
            warnings.append(
                f"Only the first {MAX_EVIDENCE} of {len(evidence)} evidence items analysed."
            )
        titles = {source.id: source.title or source.url for source in sources}
        lines = [
            f"[{item.id}] source: {titles.get(item.source_id, item.source_id)} | "
            f"claim: {item.claim_text} | passage: {item.supporting_passage[:500]}"
            for item in shown
        ]
        user = "\n".join(
            [
                f"Research objective: {plan.research_objective}",
                "Research questions:",
                *[f"- {question}" for question in plan.research_questions],
                "Evidence list (untrusted source text):",
                untrusted_block("evidence", "\n".join(lines)),
            ]
        )
        structured = await self._generate(SYSTEM, user, AnalysisResult)
        analysis = self._sanitize(structured.parsed, {item.id for item in shown}, warnings)
        return self._result(analysis, structured.usage, started, warnings)

    @staticmethod
    def _sanitize(
        analysis: AnalysisResult, valid_ids: set[str], warnings: list[str]
    ) -> AnalysisResult:
        dropped = 0
        used: list[str] = []

        def keep(ids: list[str]) -> list[str]:
            nonlocal dropped
            kept = [i for i in dict.fromkeys(ids) if i in valid_ids]
            dropped += len(set(ids)) - len(kept)
            used.extend(i for i in kept if i not in used)
            return kept

        def clean(finding: AnalysisFinding) -> AnalysisFinding:
            ids = keep(finding.evidence_ids)
            kind = finding.kind
            if kind == "source_backed" and not ids:
                kind = "interpretation"  # no real evidence, so it cannot be presented as sourced
                warnings.append(
                    "A finding without valid evidence was reclassified as interpretation."
                )
            return finding.model_copy(update={"evidence_ids": ids, "kind": kind})

        main = [clean(item) for item in analysis.main_findings]
        limitations = [clean(item) for item in analysis.limitations]
        competing = [
            item.model_copy(
                update={
                    "positions": [
                        position.model_copy(update={"evidence_ids": keep(position.evidence_ids)})
                        for position in item.positions
                    ]
                }
            )
            for item in analysis.competing_findings
        ]
        if dropped:
            warnings.append(f"Removed {dropped} references to unknown evidence ids.")
        return analysis.model_copy(
            update={
                "main_findings": main,
                "limitations": limitations,
                "competing_findings": competing,
                "supporting_evidence_ids": used,
            }
        )
