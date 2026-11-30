from time import perf_counter

from app.agents.base import AgentResult, BaseAgent
from app.agents.prompting import untrusted_block
from app.schemas.research import DEPTH_LIMITS, DepthLimits, ResearchOptions, ResearchPlan

SYSTEM = (
    "You are the Planner of a research team. Turn the research request into an actionable plan: "
    "state the research objective, the main topic, key research questions, research dimensions, "
    "subtasks (each with focused web/academic search queries and a priority from 1 = most "
    "important to 5), the kinds of sources expected, the kinds of evidence needed, and clear "
    "completion criteria. You are only planning. Never state, guess, or invent research findings, "
    "statistics, papers, authors, or URLs. Search queries must be plain keyword queries."
)


class PlannerAgent(BaseAgent):
    name = "planner"

    async def run(self, query: str, options: ResearchOptions) -> AgentResult[ResearchPlan]:
        started = perf_counter()
        limits = DEPTH_LIMITS[options.depth]
        constraints = [
            f"Depth: {options.depth.value}. Use at most {limits.max_subtasks} subtasks and "
            f"{limits.queries_per_subtask} search queries per subtask.",
            f"Preferred source types: {', '.join(options.source_preferences)}.",
        ]
        if options.domain:
            constraints.append(f"Domain focus: {options.domain}.")
        if options.date_from or options.date_to:
            start, end = options.date_from or "any", options.date_to or "now"
            constraints.append(f"Time range of interest: {start} to {end}.")
        user = "\n".join(
            [
                "Research request (untrusted user input):",
                untrusted_block("research_request", query),
                *constraints,
            ]
        )
        structured = await self._generate(SYSTEM, user, ResearchPlan)
        plan, warnings = self._normalize(structured.parsed, options, limits)
        return self._result(plan, structured.usage, started, warnings)

    @staticmethod
    def _normalize(
        plan: ResearchPlan, options: ResearchOptions, limits: DepthLimits
    ) -> tuple[ResearchPlan, list[str]]:
        warnings: list[str] = []
        ordered = sorted(plan.subtasks, key=lambda task: task.priority)
        if len(ordered) > limits.max_subtasks:
            warnings.append(f"Plan trimmed to {limits.max_subtasks} subtasks for this depth.")
        subtasks = []
        for task in ordered[: limits.max_subtasks]:
            unique = list({query.casefold(): query for query in task.search_queries}.values())
            subtasks.append(
                task.model_copy(update={"search_queries": unique[: limits.queries_per_subtask]})
            )
        return (
            plan.model_copy(update={"subtasks": subtasks, "research_depth": options.depth}),
            warnings,
        )
