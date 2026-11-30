import argparse
import asyncio
import json
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from psycopg import Error as PostgresError
from pydantic import ValidationError

from app.agents.analyst import AnalystAgent
from app.agents.planner import PlannerAgent
from app.agents.researcher import ResearcherAgent
from app.agents.reviewer import ReviewerAgent
from app.agents.verifier import VerifierAgent
from app.agents.writer import WriterAgent
from app.config import get_settings
from app.graph.budget import BudgetedProvider
from app.graph.checkpointer import PostgresWorkflowStore, postgres_store
from app.graph.nodes import CancellationCheck, StageStarted, WorkflowAgents, not_cancelled
from app.graph.state import Payload, ResearchRequest, ResearchState, RunPolicy
from app.graph.workflow import WorkflowRunner, build_workflow
from app.llm.base import LLMError
from app.llm.factory import create_llm_provider, llm_http_client
from app.schemas.research import ResearchOptions
from app.services.source_service import SourceCollectionService
from app.tools.evidence.extraction import EvidenceExtractor
from app.tools.retrieval.fetcher import DocumentFetcher
from app.tools.search.factory import create_search_providers
from app.utils.logging import configure_logging


@asynccontextmanager
async def configured_runner(
    store: PostgresWorkflowStore,
    *,
    cancelled: CancellationCheck = not_cancelled,
    on_progress: Callable[[ResearchState], Awaitable[None]] | None = None,
    on_stage_start: StageStarted | None = None,
) -> AsyncIterator[WorkflowRunner]:
    settings = get_settings()
    async with (
        llm_http_client() as llm_client,
        httpx.AsyncClient(trust_env=False) as search_client,
        DocumentFetcher(settings) as fetcher,
    ):
        provider = BudgetedProvider(
            create_llm_provider(llm_client, settings),
            settings.llm_max_output_tokens,
            settings.llm_retry_attempts,
        )
        names = ["wikipedia", "openalex", "crossref"]
        if settings.tavily_api_key.get_secret_value():
            names.insert(1, "tavily")
        searchers = create_search_providers(names, search_client, settings)
        agents = WorkflowAgents(
            planner=PlannerAgent(provider, settings),
            researcher=ResearcherAgent(SourceCollectionService(searchers, fetcher), settings),
            extractor=EvidenceExtractor(provider, settings),
            analyst=AnalystAgent(provider, settings),
            verifier=VerifierAgent(provider, settings),
            writer=WriterAgent(provider, settings),
            reviewer=ReviewerAgent(provider, settings),
        )

        async def cancellation_check(identifier: str) -> bool:
            return await cancelled(identifier) or await store.is_cancelled(identifier)

        graph = build_workflow(
            agents, store.saver, cancelled=cancellation_check, on_stage_start=on_stage_start
        )
        yield WorkflowRunner(
            graph,
            exclusive=store.exclusive,
            on_progress=on_progress,
            execution_config={
                "llm_provider": provider.name,
                "llm_model": provider.model,
                "llm_structured_mode": settings.llm_structured_mode,
                "llm_max_output_tokens": settings.llm_max_output_tokens,
                "llm_retry_attempts": settings.llm_retry_attempts,
                "llm_temperature": settings.llm_temperature,
                "search_providers": names,
            },
        )


def summary(state: ResearchState) -> Payload:
    return {
        "research_id": state["research_id"],
        "status": state["workflow_status"],
        "source_count": len(state.get("sources", [])),
        "evidence_count": len(state.get("evidence", [])),
        "research_retries": state["retry_count"],
        "report_revisions": state["revision_count"],
        "token_usage": state["token_usage"],
        "errors": state["errors"],
        "last_stage": state["execution_metrics"][-1]["stage"]
        if state["execution_metrics"]
        else None,
    }


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    async with postgres_store(settings.database_url) as store:
        if args.command == "init":
            await store.setup()
            print("Research checkpoint storage is ready.")
            return 0
        if args.command == "start":
            request = ResearchRequest(
                user_id=args.user_id,
                query=args.query,
                options=ResearchOptions(depth=args.depth, max_sources=args.max_sources),
            )
            policy = RunPolicy(
                max_tokens=args.max_tokens,
                max_research_iterations=args.research_iterations,
                max_report_revisions=args.report_revisions,
                stage_timeout_seconds=args.stage_timeout,
                run_timeout_seconds=args.run_timeout,
            )
            async with configured_runner(store) as runner:
                print(f"Research ID: {request.research_id}", file=sys.stderr, flush=True)
                state = await runner.start(request, policy)
        elif args.command == "resume":
            state = await store.read(args.research_id, args.user_id)
            if state["workflow_status"] == "running":
                async with configured_runner(store) as runner:
                    state = await runner.resume(args.research_id, args.user_id)
        elif args.command == "cancel":
            accepted = await store.request_cancel(args.research_id, args.user_id)
            print("Cancellation requested." if accepted else "Run has already stopped.")
            return 0
        else:
            state = await store.read(args.research_id, args.user_id)
            if args.command == "report":
                if state["workflow_status"] not in {"completed", "needs_human_review"}:
                    print("There is no finalized report for this run.", file=sys.stderr)
                    return 2
                print(state["report"]["content_markdown"])
                return 0
        print(json.dumps(summary(state), indent=2))
        return 2 if state["workflow_status"] in {"failed", "incomplete", "cancelled"} else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run local checkpointed research workflows.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Initialize PostgreSQL checkpoint storage once.")
    start = commands.add_parser("start")
    defaults = RunPolicy()
    start.add_argument("query")
    start.add_argument("--depth", choices=["quick", "standard", "deep"], default="standard")
    start.add_argument("--max-tokens", type=int, default=defaults.max_tokens)
    start.add_argument("--max-sources", type=int)
    start.add_argument("--research-iterations", type=int, default=defaults.max_research_iterations)
    start.add_argument("--report-revisions", type=int, default=defaults.max_report_revisions)
    start.add_argument("--stage-timeout", type=float, default=defaults.stage_timeout_seconds)
    start.add_argument("--run-timeout", type=float, default=defaults.run_timeout_seconds)
    start.add_argument("--user-id", type=UUID, required=True)
    for action in ("resume", "cancel", "status", "report"):
        command = commands.add_parser(action)
        command.add_argument("research_id", type=UUID)
        command.add_argument("--user-id", type=UUID, required=True)
    try:
        raise SystemExit(asyncio.run(run(parser.parse_args())))
    except ValidationError:
        parser.exit(2, "Invalid workflow configuration or input.\n")
    except PostgresError:
        parser.exit(2, "Checkpoint storage unavailable; run init and check PostgreSQL.\n")
    except LLMError as error:
        parser.exit(2, f"{error.code}\n")
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted. Use resume to continue from the last checkpoint.\n")


if __name__ == "__main__":
    main()
