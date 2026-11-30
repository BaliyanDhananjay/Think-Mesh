from collections.abc import Sequence
from time import perf_counter

from app.agents.base import AgentError, AgentResult, BaseAgent
from app.agents.prompting import untrusted_block
from app.schemas.agents import (
    AnalysisResult,
    ClaimStatus,
    VerificationOutput,
    VerificationReport,
    VerificationResult,
)
from app.schemas.evidence import Evidence

MAX_EVIDENCE = 80
SYSTEM = (
    "You are the Verifier of a research team. Break each numbered finding into atomic factual "
    "claims, then judge each claim ONLY against the supplied evidence passages: SUPPORTED (the "
    "passages state it), PARTIALLY_SUPPORTED (they support part of it, or with caveats), "
    "CONTRADICTED (passages say the opposite), or INSUFFICIENT_EVIDENCE (no passage addresses it). "
    "This is an assessment of whether the evidence supports the claim, not of absolute truth. "
    "Never use outside knowledge. List the evidence ids behind each judgement; use empty lists "
    "when there are none. `finding_index` is the number of the finding the claim came from. "
    "If important claims lack evidence, suggest up to 5 plain keyword search queries that could "
    "find it."
)


class VerifierAgent(BaseAgent):
    name = "verifier"

    async def run(
        self, analysis: AnalysisResult, evidence: Sequence[Evidence]
    ) -> AgentResult[VerificationReport]:
        findings = [
            (index, finding)
            for index, finding in enumerate(analysis.main_findings)
            if finding.kind == "source_backed"
        ]
        if not findings or not evidence:
            raise AgentError("no_claims_to_verify")
        started = perf_counter()
        warnings: list[str] = []
        shown = list(evidence[:MAX_EVIDENCE])
        if len(evidence) > MAX_EVIDENCE:
            warnings.append(
                f"Only the first {MAX_EVIDENCE} of {len(evidence)} evidence items checked."
            )
        findings_block = "\n".join(
            f"{index}: {finding.statement} (cited: {', '.join(finding.evidence_ids) or 'none'})"
            for index, finding in findings
        )
        evidence_block = "\n".join(f"[{item.id}] {item.supporting_passage[:600]}" for item in shown)
        user = "\n".join(
            [
                "Findings to verify (derived from untrusted sources):",
                untrusted_block("findings", findings_block),
                "Evidence passages (untrusted source text):",
                untrusted_block("evidence", evidence_block),
            ]
        )
        structured = await self._generate(SYSTEM, user, VerificationOutput)
        by_id = {item.id: item for item in shown}
        expected_indices = {index for index, _finding in findings}
        judgements = [
            judgement
            for judgement in structured.parsed.judgements
            if judgement.finding_index in expected_indices
        ]
        if len(judgements) != len(structured.parsed.judgements):
            warnings.append("Ignored judgements not linked to a source-backed finding.")
        checked_indices = {judgement.finding_index for judgement in judgements}
        results = [
            self._check(f"C{number}", judgement, by_id, analysis, warnings)
            for number, judgement in enumerate(judgements, 1)
        ]
        report = VerificationReport(
            results=results,
            suggested_queries=structured.parsed.suggested_queries,
            unverified_finding_indices=sorted(expected_indices - checked_indices),
        )
        return self._result(report, structured.usage, started, warnings)

    @staticmethod
    def _check(claim_id, judgement, by_id, analysis, warnings) -> VerificationResult:
        support = [i for i in dict.fromkeys(judgement.supporting_evidence_ids) if i in by_id]
        against = [i for i in dict.fromkeys(judgement.contradicting_evidence_ids) if i in by_id]
        raw = set(judgement.supporting_evidence_ids) | set(judgement.contradicting_evidence_ids)
        invalid = len(raw - set(by_id))
        if invalid:
            warnings.append(f"{claim_id}: ignored {invalid} unknown evidence ids.")
        status, explanation = judgement.status, judgement.explanation
        claimed_support = status in {ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED}
        if claimed_support and not support:
            status = ClaimStatus.INSUFFICIENT_EVIDENCE
            explanation = f"Downgraded: no valid supporting evidence was cited. {explanation}"
        elif status == ClaimStatus.CONTRADICTED and not against:
            status = ClaimStatus.INSUFFICIENT_EVIDENCE
            explanation = f"Downgraded: no valid contradicting evidence was cited. {explanation}"
        elif status == ClaimStatus.SUPPORTED and against:
            status = ClaimStatus.PARTIALLY_SUPPORTED
            explanation = f"Contradicting evidence also exists. {explanation}"
        mismatch = False
        index = judgement.finding_index
        if status == ClaimStatus.SUPPORTED and index is not None:
            if 0 <= index < len(analysis.main_findings):
                cited = set(analysis.main_findings[index].evidence_ids)
                mismatch = bool(cited) and cited.isdisjoint(support)
        # Nothing is established for an insufficient claim, so it carries no evidence ids.
        established = status != ClaimStatus.INSUFFICIENT_EVIDENCE
        used_support = support if established else []
        used_against = against if established else []
        return VerificationResult(
            claim_id=claim_id,
            claim_text=judgement.claim_text,
            supporting_evidence_ids=used_support,
            contradicting_evidence_ids=used_against,
            supporting_source_ids=list(dict.fromkeys(by_id[i].source_id for i in used_support)),
            contradicting_source_ids=list(dict.fromkeys(by_id[i].source_id for i in used_against)),
            supporting_passages=[by_id[i].supporting_passage for i in used_support],
            status=status,
            explanation=explanation,
            citation_mismatch=mismatch,
        )
