import asyncio
import os
from contextlib import asynccontextmanager
from io import BytesIO
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from pypdf import PdfReader

from app.config import get_settings
from app.database.session import create_database_engine
from tests.test_workflow import PASSAGE, make_workflow, successful_replies

pytestmark = pytest.mark.integration


def authenticate(client, email):
    payload = {"email": email, "password": "valid-test-passphrase"}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201
    login = client.post("/api/v1/auth/login", json=payload)
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_submission_idempotency_retry_and_delete(account_client, monkeypatch):
    client, email = account_client
    headers = authenticate(client, email) | {"Idempotency-Key": str(uuid4())}
    published = []
    monkeypatch.setattr("app.api.v1.research.publish_job", lambda *args: published.append(args))
    base = "/api/v1/research"
    payload = {"query": "Compare stable sorting algorithms"}
    first = client.post(base, json=payload, headers=headers)
    assert first.status_code == 202, first.text
    job_id = first.json()["id"]
    assert client.post(base, json=payload, headers=headers).json()["id"] == job_id
    assert client.post(base, json={"query": "Different query"}, headers=headers).status_code == 409
    assert len(client.get(base, headers=headers).json()) == 1
    assert client.delete(f"{base}/{job_id}", headers=headers).status_code == 409
    assert client.post(f"{base}/{job_id}/cancel", headers=headers).json()["status"] == "cancelled"
    result = client.post(f"{base}/{job_id}/retry", headers=headers)
    assert result.status_code == 202 and result.json()["attempt"] == 2
    assert client.post(f"{base}/{job_id}/retry", headers=headers).json()["attempt"] == 2
    assert published[-1][1] == 2
    assert client.post(f"{base}/{job_id}/cancel", headers=headers).status_code == 200
    assert client.delete(f"{base}/{job_id}", headers=headers).status_code == 204
    assert client.get(f"{base}/{job_id}", headers=headers).status_code == 404


def test_research_requires_authentication_and_owner(account_client):
    client, email = account_client
    headers = authenticate(client, email)
    assert client.get("/api/v1/research").status_code == 401
    assert client.get(f"/api/v1/research/{uuid4()}", headers=headers).status_code == 404


def test_active_research_is_capped_per_account(account_client, monkeypatch):
    client, email = account_client
    headers = authenticate(client, email)
    monkeypatch.setattr("app.api.v1.research.publish_job", lambda *args: None)
    base = "/api/v1/research"
    limit = get_settings().research_max_active_per_user
    keys = [str(uuid4()) for _ in range(limit + 1)]
    jobs = []
    for index, key in enumerate(keys[:limit]):
        payload = {"query": f"Compare sorting algorithms, variant {index}"}
        response = client.post(base, json=payload, headers=headers | {"Idempotency-Key": key})
        assert response.status_code == 202, response.text
        jobs.append(response.json()["id"])
    extra = {"query": "One more comparison of sorting algorithms"}
    over = client.post(base, json=extra, headers=headers | {"Idempotency-Key": keys[-1]})
    assert over.status_code == 429 and over.json()["detail"] == "research_limit_reached"
    replay = client.post(
        base,
        json={"query": "Compare sorting algorithms, variant 0"},
        headers=headers | {"Idempotency-Key": keys[0]},
    )
    assert replay.status_code == 202 and replay.json()["id"] == jobs[0]
    assert client.post(f"{base}/{jobs[0]}/cancel", headers=headers).status_code == 200
    accepted = client.post(base, json=extra, headers=headers | {"Idempotency-Key": keys[-1]})
    assert accepted.status_code == 202, accepted.text
    assert client.post(f"{base}/{jobs[0]}/retry", headers=headers).status_code == 429


def test_worker_persists_artifacts_and_replays_events(account_client, monkeypatch):
    from app.tasks.research_tasks import execute_job

    client, email = account_client
    headers = authenticate(client, email)
    workers = []

    @asynccontextmanager
    async def scripted_runner(store, *, cancelled, on_progress, on_stage_start):
        runner, provider, _ = make_workflow(
            *successful_replies(),
            saver=store.saver,
            cancelled=cancelled,
            on_stage_start=on_stage_start,
        )
        runner.on_progress = on_progress
        runner.exclusive = store.exclusive
        workers.append(provider)
        yield runner

    monkeypatch.setattr("app.api.v1.research.publish_job", lambda *args: None)
    monkeypatch.setattr("app.tasks.research_tasks.configured_runner", scripted_runner)
    base = "/api/v1/research"
    pending = client.post(base, json={"query": "Compare graph representations"}, headers=headers)
    assert pending.status_code == 202
    root = f"{base}/{pending.json()['id']}"
    identifier = UUID(pending.json()["id"])
    engine = create_database_engine(get_settings().database_url)
    assert engine is not None
    try:
        asyncio.run(execute_job(engine, identifier, 1))
        asyncio.run(execute_job(engine, identifier, 1))
    finally:
        engine.dispose()
    state = client.get(root, headers=headers).json()
    assert state["status"] == "completed", state
    assert state["source_count"] == state["evidence_count"] == 1
    assert len(workers) == 1 and len(workers[0].calls) == 6
    report = client.get(f"{root}/report", headers=headers)
    assert report.status_code == 200, report.text
    result = report.json()
    assert len(result["citations"]) == 1 and result["citations"][0]["claim_id"] == "C1"
    source_id = result["citations"][0]["source_id"]
    evidence = client.get(f"/api/v1/sources/{source_id}/evidence", headers=headers).json()
    assert evidence[0]["supporting_passage"] == PASSAGE
    assessment = evidence[0]["extraction_metadata"]["assessments"][0]
    assert (assessment["claim_id"], assessment["status"], assessment["relationship"]) == (
        "C1",
        "SUPPORTED",
        "supports",
    )
    export = client.get(f"/api/v1/reports/{result['id']}/export/markdown", headers=headers)
    assert export.text == result["content_markdown"]
    pdf = client.get(f"/api/v1/reports/{result['id']}/export/pdf", headers=headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert "Detailed Findings" in PdfReader(BytesIO(pdf.content)).pages[0].extract_text()
    events = client.get(f"{root}/events", headers=headers)
    assert events.status_code == 200
    assert events.headers["content-type"].startswith("text/event-stream")
    assert "event: research.completed" in events.text
    assert "event: planner.completed" in events.text
    assert events.text.index("event: planner.started") < events.text.index(
        "event: planner.completed"
    )
    assert PASSAGE not in events.text
    first_cursor = events.text.splitlines()[0].split(": ")[1]
    replay = client.get(f"{root}/events", headers=headers | {"Last-Event-ID": first_cursor})
    assert "event: research.queued\n" not in replay.text
    assert "event: research.completed" in replay.text
    outsider = authenticate(client, email.replace("@", "-other@"))
    assert client.get(root, headers=outsider).status_code == 404
    assert client.get(f"{root}/events", headers=outsider).status_code == 404
    assert client.get(f"/api/v1/sources/{source_id}", headers=outsider).status_code == 404
    assert client.get(f"/api/v1/reports/{result['id']}", headers=outsider).status_code == 404
    assert client.get(f"{root}/conversation", headers=outsider).status_code == 404
    question = {
        "question": "How do graph neural networks represent molecules?",
        "request_id": str(uuid4()),
    }
    assert client.post(f"{root}/followup", json=question, headers=outsider).status_code == 404
    turn = client.post(f"{root}/followup", json=question, headers=headers)
    assert turn.status_code == 200, turn.text
    assert turn.json()["answer"]["citations"][0]["passage"] == PASSAGE
    assert client.post(f"{root}/followup", json=question, headers=headers).json() == turn.json()
    history = client.get(f"{root}/conversation", headers=headers).json()
    assert history == [turn.json()["question"], turn.json()["answer"]]
    unrelated = client.post(
        f"{root}/followup",
        headers=headers,
        json={
            "question": "What is the distance to Neptune?",
            "request_id": str(uuid4()),
        },
    )
    assert unrelated.json()["answer"]["citations"] == []
    assert (
        client.get(f"/api/v1/reports/{result['id']}/export/pdf", headers=outsider).status_code
        == 404
    )
    assert client.delete(root, headers=headers).status_code == 204


@pytest.mark.skipif(os.getenv("THINKMESH_WORKER_SMOKE") != "1", reason="requires running worker")
def test_real_worker_consumes_a_submitted_job_without_model_credentials(account_client):
    if get_settings().llm_provider:
        pytest.skip("Run this no-provider smoke test with both test and worker LLM_PROVIDER unset.")
    client, email = account_client
    headers = authenticate(client, email)
    response = client.post("/api/v1/research", headers=headers, json={"query": "Stable sorting"})
    assert response.status_code == 202
    path = f"/api/v1/research/{response.json()['id']}"
    deadline = monotonic() + 15
    while monotonic() < deadline:
        state = client.get(path, headers=headers).json()
        if state["status"] == "failed":
            assert state["error_code"] == "llm_not_configured"
            assert "event: research.started" in client.get(f"{path}/events", headers=headers).text
            assert client.delete(path, headers=headers).status_code == 204
            return
        sleep(0.25)
    pytest.fail("The running worker did not consume the submitted job.")
