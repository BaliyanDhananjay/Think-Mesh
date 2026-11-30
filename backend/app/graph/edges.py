from typing import Literal

from app.graph.state import ResearchState, RunPolicy


def after_verification(
    state: ResearchState,
) -> Literal["additional_research", "generate_report", "save_report"]:
    if state.get("evidence_sufficient"):
        return "generate_report"
    policy = RunPolicy.model_validate(state["policy"])
    if (
        state.get("additional_queries")
        and state["retry_count"] + 1 < policy.max_research_iterations
    ):
        return "additional_research"
    return "generate_report" if state.get("claims") else "save_report"


def after_review(state: ResearchState) -> Literal["generate_report", "save_report"]:
    if state.get("review_result", {}).get("approved"):
        return "save_report"
    policy = RunPolicy.model_validate(state["policy"])
    if state["revision_count"] < policy.max_report_revisions:
        return "generate_report"
    return "save_report"
