import argparse
import json
import os
import secrets
import sys
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx

from app.evaluation.metrics import score_report

DEFAULT_QUESTIONS = Path(__file__).with_name("questions.json")
TERMINAL = {"completed", "incomplete", "needs_human_review", "failed", "cancelled"}
REPORTED = {"completed", "needs_human_review"}


def authenticate(client: httpx.Client) -> None:
    email = os.getenv("THINKMESH_EVAL_EMAIL")
    password = os.getenv("THINKMESH_EVAL_PASSWORD")
    if not email or not password:
        email, password = f"eval-{uuid4().hex[:12]}@example.com", secrets.token_urlsafe(24)
        client.post(
            "/auth/register", json={"email": email, "password": password}
        ).raise_for_status()
    response = client.post("/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


def collect_artifacts(client: httpx.Client, job: dict) -> tuple[dict, list[dict], list[dict]]:
    report = client.get(f"/research/{job['id']}/report")
    report.raise_for_status()
    summaries = client.get(f"/research/{job['id']}/sources")
    summaries.raise_for_status()
    sources, evidence = [], []
    for summary in summaries.json():
        detail = client.get(f"/sources/{summary['id']}")
        detail.raise_for_status()
        sources.append(detail.json())
        rows = client.get(f"/sources/{summary['id']}/evidence")
        rows.raise_for_status()
        evidence.extend(rows.json())
    return report.json(), sources, evidence


def run_question(
    client: httpx.Client, question: dict, *, timeout: float, poll_seconds: float
) -> dict:
    created = client.post(
        "/research",
        json={"query": question["query"], "options": question.get("options", {})},
        headers={"Idempotency-Key": str(uuid4())},
    )
    created.raise_for_status()
    identifier = created.json()["id"]
    started = monotonic()
    job = created.json()
    while job["status"] not in TERMINAL:
        if monotonic() - started > timeout:
            client.post(f"/research/{identifier}/cancel")
            return {"id": question["id"], "status": "evaluation_timeout", "passed": False}
        sleep(poll_seconds)
        polled = client.get(f"/research/{identifier}")
        polled.raise_for_status()
        job = polled.json()
    result = {
        "id": question["id"],
        "research_id": identifier,
        "status": job["status"],
        "error_code": job["error_code"],
        "seconds": round(monotonic() - started, 1),
        "token_usage": job["token_usage"],
        "sources": job["source_count"],
        "evidence": job["evidence_count"],
    }
    if job["status"] not in REPORTED:
        return result | {"passed": False}
    report, sources, evidence = collect_artifacts(client, job)
    scores = score_report(report, sources, evidence)
    return result | {
        "passed": scores.passed,
        "review_status": report["status"],
        "quality_score": report["quality_score"],
        "scores": scores.model_dump(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run questions against a live ThinkMesh API and check report integrity."
    )
    parser.add_argument("--base-url", default="http://localhost:8000/api/v1")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--only", help="Run only the question with this id.")
    parser.add_argument("--timeout", type=float, default=1500, help="Seconds per question.")
    parser.add_argument("--poll-seconds", type=float, default=5)
    parser.add_argument("--output", type=Path, help="Write the JSON results to this file.")
    args = parser.parse_args()
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    if args.only:
        questions = [item for item in questions if item["id"] == args.only]
    if not questions:
        parser.exit(2, "No questions selected.\n")
    results = []
    with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
        authenticate(client)
        for question in questions:
            print(f"Running {question['id']} ...", file=sys.stderr, flush=True)
            results.append(
                run_question(client, question, timeout=args.timeout, poll_seconds=args.poll_seconds)
            )
    summary = {"passed": sum(item["passed"] for item in results), "total": len(results)}
    document = json.dumps({"summary": summary, "results": results}, indent=2)
    if args.output:
        args.output.write_text(document, encoding="utf-8")
    print(document)
    raise SystemExit(0 if summary["passed"] == summary["total"] else 2)


if __name__ == "__main__":
    main()
