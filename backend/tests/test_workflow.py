import asyncio
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.analyst import AnalystAgent
from app.agents.planner import PlannerAgent
from app.agents.researcher import ResearcherAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.verifier import VerifierAgent
from app.agents.writer import WriterAgent
from app.config import get_settings
from app.graph.budget import BudgetedProvider
from app.graph.checkpointer import postgres_store
from app.graph.nodes import WorkflowAgents, not_cancelled
from app.graph.state import ResearchRequest, RunPolicy, initial_state
from app.graph.workflow import WorkflowRunner, build_workflow, thread_config
from app.llm.base import LLMError
from app.schemas.sources import CollectionResult
from app.tools.evidence.extraction import EvidenceExtractor
from tests.fakes import ScriptedProvider, draft_payload, make_source, plan_payload, settings
from tests.test_agents import analysis_payload, judgement, review_payload, verification_payload

pytestmark = pytest.mark.anyio
QUERY = "Compare graph representations for molecular datasets"
PASSAGE = "Graph neural networks represent molecules as graphs of atoms and bonds."


def make_workflow(
    *replies, saver=None, cancelled=not_cancelled, sources=None, on_stage_start=None, **options
):
    config = settings(**options)
    scripted = ScriptedProvider(*replies)
    budgeted = BudgetedProvider(scripted, config.llm_max_output_tokens)
    service = AsyncMock()
    service.providers = [object()]
    sources = [make_source("source-a", PASSAGE)] if sources is None else sources
    service.collect.return_value = CollectionResult(
        sources=sources, provider_failures=[], search_requests=1
    )
    agents = WorkflowAgents(
        PlannerAgent(budgeted, config),
        ResearcherAgent(service, config),
        EvidenceExtractor(budgeted, config),
        AnalystAgent(budgeted, config),
        VerifierAgent(budgeted, config),
        WriterAgent(budgeted, config),
        ReviewerAgent(budgeted, config),
    )
    graph = build_workflow(
        agents,
        saver or InMemorySaver(),
        cancelled=cancelled,
        poll_seconds=0.01,
        on_stage_start=on_stage_start,
    )
    return WorkflowRunner(graph), scripted, service


def request_for_run():
    return ResearchRequest(user_id=uuid4(), query=QUERY)


def extraction():
    return {
        "items": [
            {"claim": PASSAGE, "passage": PASSAGE, "evidence_type": "fact", "section_heading": None}
        ]
    }


def successful_replies():
    return [
        plan_payload(),
        extraction(),
        analysis_payload(),
        verification_payload(judgement()),
        draft_payload(),
        review_payload(),
    ]


async def test_complete_workflow_preserves_evidence_citations_and_usage():
    runner, _, service = make_workflow(*successful_replies())
    request = request_for_run()
    state = await runner.start(request, RunPolicy())
    assert state["workflow_status"] == "completed", state["errors"]
    assert state["report"]["status"] == "approved"
    assert state["report"]["cited_source_keys"] == ["S1"]
    assert state["evidence"][0]["supporting_passage"] == PASSAGE
    assert state["claims"][0]["supporting_source_ids"] == ["source-a"]
    assert state["token_usage"]["total_tokens"] == 90
    assert [metric["stage"] for metric in state["execution_metrics"]][-1] == "save_report"
    assert state["retry_count"] == state["revision_count"] == 0
    assert (await runner.resume(request.research_id, request.user_id))["report"] == state["report"]
    service.collect.assert_awaited_once()
    with pytest.raises(ValueError, match="already exists"):
        await runner.start(request, RunPolicy())
    with pytest.raises(ValueError, match="not found"):
        await runner.resume(request.research_id, uuid4())


async def test_no_evidence_finishes_incomplete_without_writing():
    runner, provider, service = make_workflow(plan_payload(), sources=[])
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "incomplete", state["errors"]
    assert "report" not in state
    assert len(provider.calls) == 1
    assert state["retry_count"] == 1
    assert service.collect.await_args.args[0] == ["Graph neural networks published research"]


async def test_additional_research_rechecks_claims_and_preserves_a_global_source_budget():
    insufficient = verification_payload(
        judgement(status="INSUFFICIENT_EVIDENCE", supporting_evidence_ids=[]),
        queries=["independent molecular graph benchmark"],
    )
    runner, _, service = make_workflow(
        plan_payload(),
        extraction(),
        analysis_payload(),
        insufficient,
        extraction(),
        analysis_payload(),
        verification_payload(judgement()),
        draft_payload(),
        review_payload(),
    )
    service.collect.side_effect = [
        CollectionResult(
            sources=[make_source("first", PASSAGE)], provider_failures=[], search_requests=1
        ),
        CollectionResult(
            sources=[make_source("second", PASSAGE)], provider_failures=[], search_requests=1
        ),
    ]
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "completed", state["errors"]
    assert state["retry_count"] == 1
    assert [item["id"] for item in state["evidence"]] == ["E1", "E2"]
    retry = service.collect.await_args
    assert retry.args[0] == ["independent molecular graph benchmark"]
    assert retry.args[1].max_sources == 7


async def test_a_source_without_evidence_is_not_extracted_again():
    runner, provider, service = make_workflow(
        plan_payload(),
        {"items": []},
        extraction(),
        analysis_payload(),
        verification_payload(judgement()),
        draft_payload(),
        review_payload(),
    )
    service.collect.side_effect = [
        CollectionResult(
            sources=[make_source("first", PASSAGE)], provider_failures=[], search_requests=1
        ),
        CollectionResult(
            sources=[make_source("second", PASSAGE)], provider_failures=[], search_requests=1
        ),
    ]
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "completed", state["errors"]
    assert state["extracted_source_ids"] == ["first", "second"]
    prompts = [call[-1].content for call in provider.calls]
    assert sum("label=source_first>>>" in prompt for prompt in prompts) == 1


async def test_insufficient_evidence_cannot_be_approved_by_reviewer():
    replies = successful_replies()
    replies[3] = verification_payload(judgement(status="INSUFFICIENT_EVIDENCE"))
    runner, _, _ = make_workflow(*replies)
    state = await runner.start(request_for_run(), RunPolicy(max_research_iterations=1))
    assert state["workflow_status"] == "needs_human_review", state["errors"]
    assert state["report"]["status"] == "needs_human_review"


@pytest.mark.parametrize("omit_second", [False, True])
async def test_incomplete_or_mismatched_verification_prevents_approval(omit_second):
    replies = successful_replies()
    replies[2] = analysis_payload(
        main_findings=[
            {"statement": PASSAGE, "kind": "source_backed", "evidence_ids": ["E1"]},
            {"statement": PASSAGE, "kind": "source_backed", "evidence_ids": ["E2"]},
        ]
    )
    judgements = [judgement(), judgement()]
    if not omit_second:
        judgements.append(judgement(finding_index=1))
    replies[3] = verification_payload(*judgements)
    second_passage = "Each graph node can represent an atom in the molecule."
    other_item = extraction()["items"][0] | {"claim": second_passage, "passage": second_passage}
    replies[1]["items"].append(other_item)
    runner, _, _ = make_workflow(
        *replies, sources=[make_source("source-a", PASSAGE + second_passage)]
    )
    state = await runner.start(request_for_run(), RunPolicy(max_research_iterations=1))
    assert state["workflow_status"] == "needs_human_review", state["errors"]
    if omit_second:
        assert state["verification_results"]["unverified_finding_indices"] == [1]
    else:
        assert state["claims"][-1]["citation_mismatch"] is True


async def test_review_revisions_stop_at_two():
    replies = successful_replies()[:4]
    for _attempt in range(3):
        replies += [draft_payload(), review_payload(quality_score=0.2)]
    runner, _, _ = make_workflow(*replies)
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "needs_human_review", state["errors"]
    assert state["report"]["version"] == 3
    assert state["revision_count"] == 2


async def test_a_failed_revision_keeps_the_reviewed_earlier_report():
    replies = [
        *successful_replies()[:5],
        review_payload(quality_score=0.2),
        LLMError("llm_unavailable"),
    ]
    runner, _, _ = make_workflow(*replies)
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "needs_human_review", state["errors"]
    assert state["report"]["version"] == 1
    assert state["report"]["quality_score"] == 0.2
    assert state["errors"] == [{"stage": "generate_report", "code": "llm_unavailable"}]


async def test_a_revision_past_the_run_deadline_still_saves_the_earlier_report(monkeypatch):
    class Tomorrow(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=1)

    async def overrun():
        monkeypatch.setattr("app.graph.nodes.datetime", Tomorrow)
        return LLMError("llm_unavailable")

    replies = [*successful_replies()[:5], review_payload(quality_score=0.2), overrun]
    runner, _, _ = make_workflow(*replies)
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "needs_human_review", state["errors"]
    assert state["report"]["version"] == 1


async def test_a_first_draft_failure_still_fails_the_run():
    runner, _, _ = make_workflow(*successful_replies()[:4], LLMError("llm_unavailable"))
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "failed"
    assert "report" not in state


async def test_provider_failure_has_a_sanitized_terminal_status():
    runner, _, _ = make_workflow(LLMError("llm_unavailable"))
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "failed"
    assert state["errors"] == [{"stage": "create_research_plan", "code": "llm_unavailable"}]


async def test_token_budget_stops_work_before_sending_a_model_request():
    runner, provider, _ = make_workflow()
    state = await runner.start(request_for_run(), RunPolicy(max_tokens=1024))
    assert state["workflow_status"] == "failed"
    assert state["errors"][-1]["code"] == "workflow_token_budget_exhausted"
    assert provider.calls == []


async def test_stage_timeout_is_distinct_from_cancellation():
    async def stalled():
        await asyncio.Event().wait()

    runner, _, _ = make_workflow(stalled)
    state = await runner.start(request_for_run(), RunPolicy(stage_timeout_seconds=0.05))
    assert state["workflow_status"] == "failed"
    assert state["errors"][-1]["code"] == "workflow_stage_timeout"


async def test_a_failing_cancellation_check_does_not_fail_the_run():
    async def unreachable(identifier):
        await asyncio.sleep(0.02)
        raise ConnectionError("database restarted")

    runner, _, _ = make_workflow(*successful_replies(), cancelled=unreachable)
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "completed", state["errors"]


async def test_cancel_stops_an_active_stage_and_checkpoints_terminal_status():
    flag = asyncio.Event()
    stopped = asyncio.Event()

    async def stalled():
        flag.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async def cancelled(research_id):
        return flag.is_set()

    runner, _, service = make_workflow(stalled, cancelled=cancelled)
    state = await runner.start(request_for_run(), RunPolicy())
    assert state["workflow_status"] == "cancelled"
    assert stopped.is_set()
    service.collect.assert_not_awaited()


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("THINKMESH_INTEGRATION") != "1", reason="requires PostgreSQL")
async def test_postgres_resume_reopens_the_store_and_does_not_repeat_the_planner():
    request = request_for_run()
    database_url = get_settings().database_url
    policy = RunPolicy()
    config = thread_config(request.research_id)
    try:
        async with postgres_store(database_url) as store:
            await store.setup()
            runner, _, _ = make_workflow(plan_payload(), saver=store.saver)
            state = initial_state(request, policy, datetime.now(UTC) + timedelta(minutes=2))
            await runner.graph.ainvoke(
                state, config, interrupt_after=["create_research_plan"], durability="sync"
            )
            assert (await runner.snapshot(request.research_id, request.user_id)).next == (
                "generate_search_tasks",
            )
        async with postgres_store(database_url) as store:
            runner, provider, _ = make_workflow(*successful_replies()[1:], saver=store.saver)
            runner.exclusive = store.exclusive
            incompatible = WorkflowRunner(runner.graph, execution_config={"llm_model": "changed"})
            with pytest.raises(ValueError, match="settings changed"):
                await incompatible.resume(request.research_id, request.user_id)
            finished = await runner.resume(request.research_id, request.user_id)
            assert finished["workflow_status"] == "completed", finished["errors"]
            assert len(provider.calls) == 5
            assert (await store.read(request.research_id, request.user_id))["report"] == finished[
                "report"
            ]
            assert not await store.request_cancel(request.research_id, request.user_id)
            async with store.exclusive(request.research_id):
                with pytest.raises(ValueError, match="already active"):
                    async with store.exclusive(request.research_id):
                        pytest.fail("overlapping run acquired a lock from the same store")
                async with postgres_store(database_url) as second:
                    with pytest.raises(ValueError, match="already active"):
                        async with second.exclusive(request.research_id):
                            pytest.fail("overlapping run acquired the lock")
    finally:
        async with postgres_store(database_url) as store:
            await store.saver.adelete_thread(str(request.research_id))


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("THINKMESH_INTEGRATION") != "1", reason="requires PostgreSQL")
async def test_postgres_cancel_request_stops_a_run_from_another_connection():
    request = request_for_run()
    database_url = get_settings().database_url
    started = asyncio.Event()

    async def stalled():
        started.set()
        await asyncio.Event().wait()

    try:
        async with postgres_store(database_url) as store:
            await store.setup()
            runner, _, _ = make_workflow(stalled, saver=store.saver, cancelled=store.is_cancelled)
            runner.exclusive = store.exclusive
            async with asyncio.TaskGroup() as tasks:
                job = tasks.create_task(runner.start(request, RunPolicy()))
                async with asyncio.timeout(5):
                    await started.wait()
                async with postgres_store(database_url) as operator:
                    with pytest.raises(ValueError, match="not found"):
                        await operator.request_cancel(request.research_id, uuid4())
                    assert await operator.request_cancel(request.research_id, request.user_id)
            assert job.result()["workflow_status"] == "cancelled"
            assert (await store.read(request.research_id, request.user_id))["workflow_status"] == (
                "cancelled"
            )
    finally:
        async with postgres_store(database_url) as store:
            await store.saver.adelete_thread(str(request.research_id))
            await store.control.execute(
                "DELETE FROM thinkmesh_workflow_cancellations WHERE research_id = %s",
                (request.research_id,),
            )
