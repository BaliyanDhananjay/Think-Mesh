import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from app.agents.analyst import AnalystAgent
from app.agents.base import AgentError
from app.agents.planner import PlannerAgent
from app.agents.researcher import ResearcherAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.verifier import VerifierAgent
from app.agents.writer import WriterAgent
from app.graph.budget import Ledger, ledger_context
from app.graph.state import Payload, ResearchRequest, ResearchState, RunPolicy, WorkflowStatus
from app.llm.base import LLMError, TokenUsage
from app.schemas.agents import AnalysisResult, ClaimStatus, ReviewResult, VerificationReport
from app.schemas.evidence import Evidence
from app.schemas.reports import Report, ReportStatus
from app.schemas.research import DEPTH_LIMITS, ResearchOptions, ResearchPlan
from app.schemas.sources import CollectedSource
from app.tools.evidence.citation_manager import CitationManager
from app.tools.evidence.extraction import EvidenceExtractor

logger = logging.getLogger(__name__)
type Node = Callable[[ResearchState], Awaitable[Payload]]
type CancellationCheck = Callable[[str], Awaitable[bool]]
type StageStarted = Callable[[str, ResearchState], Awaitable[None]]


class StopRun(Exception):
    pass


async def not_cancelled(research_id: str) -> bool:
    return False


@dataclass(frozen=True)
class WorkflowAgents:
    planner: PlannerAgent
    researcher: ResearcherAgent
    extractor: EvidenceExtractor
    analyst: AnalystAgent
    verifier: VerifierAgent
    writer: WriterAgent
    reviewer: ReviewerAgent


def _plan(state: ResearchState) -> ResearchPlan:
    return ResearchPlan.model_validate(state["research_plan"])


def _options(state: ResearchState) -> ResearchOptions:
    return ResearchOptions.model_validate(state["research_options"])


def _sources(state: ResearchState) -> list[CollectedSource]:
    return [CollectedSource.model_validate(source) for source in state.get("sources", [])]


def _evidence(state: ResearchState) -> list[Evidence]:
    return [Evidence.model_validate(item) for item in state.get("evidence", [])]


def _verification(state: ResearchState) -> VerificationReport:
    return VerificationReport.model_validate(state["verification_results"])


class ResearchNodes:
    def __init__(
        self,
        agents: WorkflowAgents,
        cancelled: CancellationCheck,
        poll_seconds: float,
        on_stage_start: StageStarted | None,
    ):
        self.agents = agents
        self.cancelled = cancelled
        self.poll_seconds = poll_seconds
        self.on_stage_start = on_stage_start

    async def _is_cancelled(self, research_id: str) -> bool:
        try:
            return await self.cancelled(research_id)
        except Exception:
            # A transient storage error must not fail the stage; the next poll retries.
            logger.warning("workflow.cancellation_check_failed", exc_info=True)
            return False

    async def _watch_cancellation(self, research_id: str) -> None:
        while True:
            await asyncio.sleep(self.poll_seconds)
            if await self._is_cancelled(research_id):
                raise StopRun

    async def _cancellable(self, work: Coroutine[Any, Any, Payload], research_id: str) -> Payload:
        operation = asyncio.create_task(work)
        watcher = asyncio.create_task(self._watch_cancellation(research_id))
        try:
            await asyncio.wait((operation, watcher), return_when=asyncio.FIRST_COMPLETED)
            if watcher.done():
                await watcher
            return await operation
        finally:
            for task in (operation, watcher):
                if not task.done():
                    task.cancel()
            await asyncio.gather(operation, watcher, return_exceptions=True)

    def guarded(self, stage: str, node: Node) -> Node:
        async def run_stage(state: ResearchState) -> Payload:
            if self.on_stage_start:
                await self.on_stage_start(stage, state)
            return await node(state)

        async def execute(state: ResearchState) -> Payload:
            started = perf_counter()
            policy = RunPolicy.model_validate(state["policy"])
            usage = TokenUsage.model_validate(state["token_usage"])
            ledger = Ledger(policy.max_tokens, state["tokens_charged"], usage)
            token = ledger_context.set(ledger)
            status, code = "ok", None
            patch: Payload = {}
            logger.info(
                "workflow.stage_started",
                extra={"research_id": state["research_id"], "stage": stage},
            )
            try:
                remaining = datetime.fromisoformat(state["deadline"]) - datetime.now(UTC)
                seconds = remaining.total_seconds()
                if stage == "save_report":
                    # Saving makes no model calls; a run out of time still keeps its report.
                    seconds = max(seconds, policy.stage_timeout_seconds)
                if seconds <= 0:
                    raise AgentError("workflow_deadline_exceeded")
                async with asyncio.timeout(min(seconds, policy.stage_timeout_seconds)):
                    if await self._is_cancelled(state["research_id"]):
                        raise StopRun
                    patch = await self._cancellable(run_stage(state), state["research_id"])
            except StopRun:
                status, code = WorkflowStatus.CANCELLED, "workflow_cancelled"
            except TimeoutError:
                status = WorkflowStatus.FAILED
                code = (
                    "workflow_deadline_exceeded"
                    if seconds <= policy.stage_timeout_seconds
                    else "workflow_stage_timeout"
                )
            except (AgentError, LLMError) as error:
                status, code = WorkflowStatus.FAILED, error.code
            except Exception:
                logger.exception(
                    "workflow.stage_crashed",
                    extra={"research_id": state["research_id"], "stage": stage},
                )
                status, code = WorkflowStatus.FAILED, "workflow_stage_failed"
            finally:
                ledger_context.reset(token)
            duration = round((perf_counter() - started) * 1000)
            metric = {
                "stage": stage,
                "status": status,
                "duration_ms": duration,
                "token_delta": ledger.usage.total_tokens - usage.total_tokens,
                "timestamp": datetime.now(UTC).isoformat(),
            }
            logger.info(
                "workflow.stage_finished",
                extra={
                    "research_id": state["research_id"],
                    "stage": stage,
                    "duration_ms": duration,
                    "error_code": code,
                },
            )
            if code:
                patch = {
                    "workflow_status": status.value,
                    "errors": [*state["errors"], {"stage": stage, "code": code}],
                }
            return patch | {
                "token_usage": ledger.usage.model_dump(),
                "tokens_charged": ledger.charged,
                "execution_metrics": [*state["execution_metrics"], metric],
            }

        return execute

    async def validate_input(self, state: ResearchState) -> Payload:
        ResearchRequest(
            research_id=state["research_id"],
            user_id=state["user_id"],
            query=state["query"],
            options=_options(state),
        )
        return {}

    async def create_research_plan(self, state: ResearchState) -> Payload:
        result = await self.agents.planner.run(state["query"], _options(state))
        return {"research_plan": result.output.model_dump(mode="json"), "warnings": result.warnings}

    async def generate_search_tasks(self, state: ResearchState) -> Payload:
        plan = _plan(state)
        return {
            "search_tasks": plan.prioritized_queries(DEPTH_LIMITS[plan.research_depth].max_queries)
        }

    async def execute_research(self, state: ResearchState) -> Payload:
        plan, options = _plan(state), _options(state)
        policy = RunPolicy.model_validate(state["policy"])
        if policy.max_research_iterations > 1 and options.source_budget > 1:
            options = options.model_copy(update={"max_sources": options.source_budget - 1})
        result = await self.agents.researcher.run(plan, options)
        return {
            "sources": [
                source.model_dump(mode="json") for source in result.output.collection.sources
            ],
            "source_tasks": result.output.source_tasks,
            "research_queries_tried": list(state["search_tasks"]),
            "warnings": [*state.get("warnings", []), *result.warnings],
        }

    async def extract_evidence(self, state: ResearchState) -> Payload:
        evidence = _evidence(state)
        known = {item.source_id for item in evidence} | set(state.get("extracted_source_ids", []))
        new_sources = [source for source in _sources(state) if source.id not in known]
        result = await self.agents.extractor.extract(
            new_sources, _plan(state).research_objective, first_index=len(evidence) + 1
        )
        return {
            "evidence": [item.model_dump(mode="json") for item in evidence + result.evidence],
            "extracted_source_ids": sorted(known | {source.id for source in new_sources}),
            "warnings": [*state.get("warnings", []), *result.warnings],
        }

    async def analyze_evidence(self, state: ResearchState) -> Payload:
        evidence = _evidence(state)
        if not evidence:
            return {"analysis": None}
        result = await self.agents.analyst.run(_plan(state), evidence, _sources(state))
        return {
            "analysis": result.output.model_dump(mode="json"),
            "warnings": [*state.get("warnings", []), *result.warnings],
        }

    async def verify_claims(self, state: ResearchState) -> Payload:
        report = VerificationReport(results=[], suggested_queries=[])
        warnings = list(state.get("warnings", []))
        if raw := state.get("analysis"):
            analysis = AnalysisResult.model_validate(raw)
            if any(finding.kind == "source_backed" for finding in analysis.main_findings):
                result = await self.agents.verifier.run(analysis, _evidence(state))
                report = result.output
                warnings.extend(result.warnings)
        return {
            "verification_results": report.model_dump(mode="json"),
            "claims": [result.model_dump(mode="json") for result in report.results],
            "warnings": warnings,
        }

    async def evaluate_verification(self, state: ResearchState) -> Payload:
        report = _verification(state)
        policy = RunPolicy.model_validate(state["policy"])
        supporting = {ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED}
        supported_count = sum(
            result.status in supporting and not result.citation_mismatch
            for result in report.results
        )
        sufficient = (
            supported_count > 0
            and supported_count / len(report.results) >= policy.min_support_ratio
            and not report.insufficient_claim_ids
            and not report.unverified_finding_indices
            and not any(result.citation_mismatch for result in report.results)
        )
        tried = {query.casefold() for query in state["research_queries_tried"]}
        queries = []
        if not sufficient and len(state.get("sources", [])) < _options(state).source_budget:
            plan = _plan(state)
            candidates = [*report.suggested_queries, *plan.prioritized_queries(60)]
            if not candidates or all(query.casefold() in tried for query in candidates):
                topic = " ".join(plan.main_topic.split())
                candidates = [f"{topic} published research"]
            for query in candidates:
                if query.casefold() not in tried:
                    queries.append(query)
                    tried.add(query.casefold())
        return {"evidence_sufficient": sufficient, "additional_queries": queries}

    async def additional_research(self, state: ResearchState) -> Payload:
        options = _options(state)
        sources = {source.id: source for source in _sources(state)}
        remaining = options.source_budget - len(sources)
        queries = state["additional_queries"][: DEPTH_LIMITS[options.depth].max_queries]
        result = await self.agents.researcher.collect_additional(
            queries, options.model_copy(update={"max_sources": remaining})
        )
        hashes = {source.content_hash for source in sources.values() if source.content_hash}
        source_tasks = dict(state.get("source_tasks", {}))
        for source in result.output.collection.sources:
            if source.id not in sources and source.content_hash not in hashes:
                sources[source.id] = source
                source_tasks[source.id] = result.output.source_tasks.get(source.id, [])
                if source.content_hash:
                    hashes.add(source.content_hash)
        return {
            "sources": [source.model_dump(mode="json") for source in sources.values()],
            "source_tasks": source_tasks,
            "retry_count": state["retry_count"] + 1,
            "research_queries_tried": [*state["research_queries_tried"], *queries],
            "warnings": [*state.get("warnings", []), *result.warnings],
        }

    async def generate_report(self, state: ResearchState) -> Payload:
        feedback = state.get("review_result")
        version = state["revision_count"] + (2 if feedback else 1)
        result = await self.agents.writer.run(
            _plan(state),
            AnalysisResult.model_validate(state["analysis"]),
            _verification(state),
            CitationManager(_sources(state), _evidence(state)),
            feedback=ReviewResult.model_validate(feedback) if feedback else None,
            version=version,
        )
        return {
            "report": result.output.model_dump(mode="json"),
            "revision_count": version - 1,
            "warnings": [*state.get("warnings", []), *result.warnings],
        }

    async def review_report(self, state: ResearchState) -> Payload:
        result = await self.agents.reviewer.run(
            Report.model_validate(state["report"]),
            _plan(state),
            _verification(state),
            CitationManager(_sources(state), _evidence(state)),
        )
        return {
            "review_result": result.output.model_dump(mode="json"),
            "warnings": [*state.get("warnings", []), *result.warnings],
        }

    async def evaluate_report(self, state: ResearchState) -> Payload:
        approved = state["review_result"]["approved"] and state["evidence_sufficient"]
        status = ReportStatus.APPROVED if approved else ReportStatus.NEEDS_HUMAN_REVIEW
        return {"report_status": status.value}

    async def save_report(self, state: ResearchState) -> Payload:
        if not (raw := state.get("report")):
            return {"workflow_status": WorkflowStatus.INCOMPLETE.value}
        report = Report.model_validate(raw)
        report.status = ReportStatus(state["report_status"])
        report.quality_score = state["review_result"]["quality_score"]
        status = (
            WorkflowStatus.COMPLETED
            if report.status == ReportStatus.APPROVED
            else WorkflowStatus.NEEDS_HUMAN_REVIEW
        )
        return {"report": report.model_dump(mode="json"), "workflow_status": status.value}

    async def handle_failure(self, state: ResearchState) -> Payload:
        return {"workflow_status": state["workflow_status"]}
