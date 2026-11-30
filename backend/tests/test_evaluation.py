import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import pytest

from app.config import get_settings
from app.database.session import create_database_engine
from app.evaluation.cli import collect_artifacts, run_question
from app.evaluation.metrics import cited_keys, score_report
from tests.test_research_api import authenticate
from tests.test_workflow import make_workflow, successful_replies

PASSAGE = "Graph neural networks represent molecules as graphs of atoms and bonds."
LONG_CLAIM = "Graph neural networks represent molecules as graphs of atoms and bonds in studies"


def stored(**overrides):
    sources = [
        {
            "id": "id-1",
            "url": "https://example.org/a",
            "provenance": {},
            "extracted_content": f"Intro.  {PASSAGE}\nMore text.",
        }
    ]
    evidence = [
        {
            "source_id": "id-1",
            "evidence_key": "E1",
            "supporting_passage": PASSAGE,
            "extraction_metadata": {"assessments": [{"status": "SUPPORTED"}]},
        }
    ]
    markdown = f"# Report\n\n## Findings\n\n{LONG_CLAIM} [S1].\n\n## References\n\n[S1] https://example.org/a"
    report = {
        "content_markdown": markdown,
        "citations": [{"citation_key": "S1", "source_id": "id-1"}],
    }
    return report | overrides, sources, evidence


def test_cited_keys_handles_groups():
    assert cited_keys("a [S1, S2] b [S3]; c [S4;S5] d [X1]") == ["S1", "S2", "S3", "S4", "S5"]


def test_a_grounded_report_passes():
    scores = score_report(*stored())
    assert scores.passed, scores.failures
    assert scores.cited_paragraph_ratio == 1.0
    assert scores.assessment_counts == {"SUPPORTED": 1}
    assert scores.distinct_domains == 1


@pytest.mark.parametrize(
    ("change", "failure"),
    [
        (
            {"content_markdown": "No citations here, only a long enough sentence " * 3},
            "no_citations",
        ),
        ({"content_markdown": f"{LONG_CLAIM} [S2]."}, "unknown_sources"),
        ({"content_markdown": f"{LONG_CLAIM} [S1] https://invented.example/x"}, "unstored_urls"),
    ],
)
def test_report_problems_are_reported(change, failure):
    report, sources, evidence = stored()
    scores = score_report(report | change, sources, evidence)
    assert any(failure in item for item in scores.failures), scores.failures


def test_evidence_must_appear_in_the_source_text():
    report, sources, evidence = stored()
    evidence[0]["supporting_passage"] = "A sentence the source never contained."
    scores = score_report(report, sources, evidence)
    assert scores.passages_missing_from_source == ["E1"]
    assert "evidence_not_verbatim_in_source" in scores.failures


def test_uncited_paragraphs_lower_the_ratio_without_failing():
    report, sources, evidence = stored()
    extra = "An analytical paragraph that makes a claim but gives no source for it at all, sadly."
    report["content_markdown"] = report["content_markdown"].replace(
        "## References", f"{extra}\n\n## References"
    )
    scores = score_report(report, sources, evidence)
    assert scores.cited_paragraph_ratio == 0.5 and scores.passed


def test_run_question_reports_a_failed_job_without_scoring():
    job = {
        "id": "r1",
        "status": "failed",
        "error_code": "llm_not_configured",
        "token_usage": {},
        "source_count": 0,
        "evidence_count": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202 if request.method == "POST" else 200, json=job)

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api/v1") as client:
        result = run_question(client, {"id": "q", "query": "Anything"}, timeout=5, poll_seconds=0)
    assert result["passed"] is False and result["error_code"] == "llm_not_configured"
    assert "scores" not in result


@pytest.mark.integration
def test_scores_for_a_real_worker_run_through_the_api(account_client, monkeypatch):
    from app.tasks.research_tasks import execute_job

    client, email = account_client
    headers = authenticate(client, email)

    @asynccontextmanager
    async def scripted_runner(store, *, cancelled, on_progress, on_stage_start):
        runner, _, _ = make_workflow(
            *successful_replies(),
            saver=store.saver,
            cancelled=cancelled,
            on_stage_start=on_stage_start,
        )
        runner.on_progress = on_progress
        runner.exclusive = store.exclusive
        yield runner

    monkeypatch.setattr("app.api.v1.research.publish_job", lambda *args: None)
    monkeypatch.setattr("app.tasks.research_tasks.configured_runner", scripted_runner)
    created = client.post(
        "/api/v1/research", json={"query": "Compare graph representations"}, headers=headers
    )
    assert created.status_code == 202
    identifier = created.json()["id"]
    engine = create_database_engine(get_settings().database_url)
    assert engine is not None
    try:
        asyncio.run(execute_job(engine, UUID(identifier), 1))
    finally:
        engine.dispose()
    client.base_url = "http://testserver/api/v1"
    client.headers.update(headers)
    report, sources, evidence = collect_artifacts(client, {"id": identifier})
    scores = score_report(report, sources, evidence)
    assert scores.passed, scores
    assert scores.evidence_passages == 1 and scores.unknown_citation_keys == []
