from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.graph.edges import after_review, after_verification
from app.graph.state import ResearchRequest, RunPolicy, initial_state


@pytest.fixture
def state():
    request = ResearchRequest(user_id=uuid4(), query="Compare sorting algorithms")
    return initial_state(request, RunPolicy(), datetime.now(UTC))


def test_verification_retry_is_bounded(state):
    state["additional_queries"] = ["sorting benchmark assumptions"]
    assert after_verification(state) == "additional_research"
    state["retry_count"] = 1
    assert after_verification(state) == "save_report"
    state["claims"] = [{"claim_id": "C1"}]
    assert after_verification(state) == "generate_report"


def test_review_allows_at_most_two_revisions(state):
    assert after_review(state) == "generate_report"
    state["revision_count"] = 2
    assert after_review(state) == "save_report"
    with pytest.raises(ValidationError):
        RunPolicy(max_report_revisions=3)


def test_positive_decisions_skip_retry(state):
    state["evidence_sufficient"] = True
    state["review_result"] = {"approved": True}
    assert after_verification(state) == "generate_report"
    assert after_review(state) == "save_report"
