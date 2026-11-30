from time import perf_counter

from app.agents.base import AgentError, AgentResult
from app.config import Settings
from app.llm.base import TokenUsage
from app.schemas.agents import ResearchOutput
from app.schemas.research import DEPTH_LIMITS, ResearchOptions, ResearchPlan
from app.schemas.sources import CollectionOptions
from app.services.source_service import SourceCollectionService


class ResearcherAgent:
    """Executes the plan with the real search providers; it makes no LLM calls."""

    name = "researcher"

    def __init__(self, service: SourceCollectionService, settings: Settings):
        self.service = service
        self.settings = settings

    async def run(
        self, plan: ResearchPlan, options: ResearchOptions
    ) -> AgentResult[ResearchOutput]:
        queries = plan.prioritized_queries(DEPTH_LIMITS[plan.research_depth].max_queries)
        return await self._collect(queries, options, plan)

    async def collect_additional(
        self, queries: list[str], options: ResearchOptions
    ) -> AgentResult[ResearchOutput]:
        limit = DEPTH_LIMITS[options.depth].max_queries
        return await self._collect(list(dict.fromkeys(queries))[:limit], options, None)

    async def _collect(
        self, queries: list[str], options: ResearchOptions, plan: ResearchPlan | None
    ) -> AgentResult[ResearchOutput]:
        started = perf_counter()
        if not queries:
            raise AgentError("no_search_queries")
        collection = await self.service.collect(
            queries,
            CollectionOptions(
                max_sources=options.source_budget,
                results_per_query=5,
                max_queries=len(queries),
                max_search_requests=min(30, len(queries) * len(self.service.providers)),
            ),
        )
        source_tasks = {
            source.id: [
                task.id
                for task in (plan.subtasks if plan else [])
                if any(query in source.queries for query in task.search_queries)
            ]
            for source in collection.sources
        }
        warnings = [
            f"{failure.provider}: {failure.code}" for failure in collection.provider_failures
        ]
        return AgentResult(
            output=ResearchOutput(collection=collection, source_tasks=source_tasks),
            agent=self.name,
            usage=TokenUsage(),
            duration_ms=round((perf_counter() - started) * 1000),
            model="",
            warnings=warnings,
        )
