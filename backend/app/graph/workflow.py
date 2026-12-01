from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.graph.edges import after_review, after_verification
from app.graph.nodes import (
    CancellationCheck,
    ResearchNodes,
    StageStarted,
    WorkflowAgents,
    not_cancelled,
)
from app.graph.state import (
    Payload,
    ResearchRequest,
    ResearchState,
    RunPolicy,
    WorkflowStatus,
    initial_state,
)

STAGES = {
    "validate_input": ("create_research_plan",),
    "create_research_plan": ("generate_search_tasks",),
    "generate_search_tasks": ("execute_research",),
    "execute_research": ("extract_evidence",),
    "extract_evidence": ("analyze_evidence",),
    "analyze_evidence": ("verify_claims",),
    "verify_claims": ("evaluate_verification",),
    "evaluate_verification": ("additional_research", "generate_report", "save_report"),
    "additional_research": ("extract_evidence",),
    "generate_report": ("review_report", "save_report"),
    "review_report": ("evaluate_report",),
    "evaluate_report": ("generate_report", "save_report"),
    "save_report": (END,),
}


def _route(stage: str):
    def route(state: ResearchState) -> str:
        status = state["workflow_status"]
        # A failed revision keeps the earlier reviewed version rather than discarding it.
        if status == WorkflowStatus.FAILED and stage == "generate_report":
            return "save_report" if state.get("report_status") else "handle_failure"
        if status in {WorkflowStatus.FAILED, WorkflowStatus.CANCELLED}:
            return "handle_failure"
        if stage == "evaluate_verification":
            return after_verification(state)
        if stage == "evaluate_report":
            return after_review(state)
        return STAGES[stage][0]

    return route


def build_workflow(
    agents: WorkflowAgents,
    checkpointer: BaseCheckpointSaver,
    *,
    cancelled: CancellationCheck = not_cancelled,
    poll_seconds: float = 1,
    on_stage_start: StageStarted | None = None,
) -> CompiledStateGraph:
    if poll_seconds <= 0:
        raise ValueError("Cancellation poll interval must be positive.")
    nodes = ResearchNodes(agents, cancelled, poll_seconds, on_stage_start)
    builder = StateGraph(ResearchState)
    for stage in STAGES:
        builder.add_node(stage, nodes.guarded(stage, getattr(nodes, stage)))
    builder.add_node("handle_failure", nodes.handle_failure)
    builder.add_edge(START, "validate_input")
    for stage, destinations in STAGES.items():
        builder.add_conditional_edges(stage, _route(stage), [*destinations, "handle_failure"])
    builder.add_edge("handle_failure", END)
    return builder.compile(checkpointer=checkpointer)


def thread_config(research_id: UUID) -> RunnableConfig:
    return {"configurable": {"thread_id": str(research_id)}, "recursion_limit": 100}


class WorkflowRunner:
    def __init__(
        self,
        graph: CompiledStateGraph,
        exclusive: Callable[[UUID], AbstractAsyncContextManager[None]] | None = None,
        execution_config: Payload | None = None,
        on_progress: Callable[[ResearchState], Awaitable[None]] | None = None,
    ):
        self.graph = graph
        self.exclusive = exclusive or (lambda research_id: nullcontext())
        self.execution_config = execution_config or {}
        self.on_progress = on_progress

    async def _invoke(self, state: ResearchState | None, config: RunnableConfig) -> ResearchState:
        if self.on_progress is None:
            return await self.graph.ainvoke(state, config, durability="sync")
        async for snapshot in self.graph.astream(
            state,
            config,
            stream_mode="values",
            durability="sync",
        ):
            await self.on_progress(snapshot)
        return (await self.graph.aget_state(config)).values

    async def start(self, request: ResearchRequest, policy: RunPolicy) -> ResearchState:
        config = thread_config(request.research_id)
        async with self.exclusive(request.research_id):
            if (await self.graph.aget_state(config)).values:
                raise ValueError("Research ID already exists. Resume instead.")
            deadline = datetime.now(UTC) + timedelta(seconds=policy.run_timeout_seconds)
            state = initial_state(request, policy, deadline)
            state["execution_config"] = self.execution_config
            return await self._invoke(state, config)

    async def snapshot(self, research_id: UUID, user_id: UUID):
        snapshot = await self.graph.aget_state(thread_config(research_id))
        if not snapshot.values or snapshot.values.get("user_id") != str(user_id):
            raise ValueError("Research checkpoint not found.")
        return snapshot

    async def resume(self, research_id: UUID, user_id: UUID) -> ResearchState:
        async with self.exclusive(research_id):
            snapshot = await self.snapshot(research_id, user_id)
            if not snapshot.next:
                return snapshot.values
            if snapshot.values.get("execution_config", {}) != self.execution_config:
                raise ValueError(
                    "Workflow settings changed. Restore the original settings to resume."
                )
            return await self._invoke(None, thread_config(research_id))
