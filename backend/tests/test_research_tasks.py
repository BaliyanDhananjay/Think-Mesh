import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import create_database_engine
from app.models.accounts import AuthSession, User
from app.models.research import ResearchSession
from tests.test_research_api import authenticate

pytestmark = pytest.mark.integration


@pytest.fixture
def engine(account_client):
    engine = create_database_engine(get_settings().database_url)
    assert engine is not None
    yield engine
    engine.dispose()


def submit(client, headers, monkeypatch):
    monkeypatch.setattr("app.api.v1.research.publish_job", lambda *args: None)
    response = client.post("/api/v1/research", json={"query": "Compare graphs"}, headers=headers)
    assert response.status_code == 202
    return UUID(response.json()["id"])


def test_an_unexpected_crash_fails_the_attempt_instead_of_leaving_it_running(
    account_client, monkeypatch, engine
):
    from app.tasks.research_tasks import execute_job

    client, email = account_client
    headers = authenticate(client, email)
    identifier = submit(client, headers, monkeypatch)

    @asynccontextmanager
    async def broken_runner(store, **_):
        raise KeyError("bug")
        yield

    monkeypatch.setattr("app.tasks.research_tasks.configured_runner", broken_runner)
    asyncio.run(execute_job(engine, identifier, 1))
    job = client.get(f"/api/v1/research/{identifier}", headers=headers).json()
    assert (job["status"], job["error_code"]) == ("failed", "workflow_internal_error")


def test_reconcile_only_republishes_stale_jobs(account_client, monkeypatch, engine):
    from app.tasks import research_tasks

    client, email = account_client
    headers = authenticate(client, email)
    fresh = submit(client, headers, monkeypatch)
    stale = submit(client, headers, monkeypatch)
    with Session(engine) as db, db.begin():
        db.execute(
            update(ResearchSession)
            .where(ResearchSession.id == stale)
            .values(updated_at=datetime.now(UTC) - timedelta(minutes=5))
        )
    published = []
    monkeypatch.setattr(research_tasks, "publish_job", lambda *args: published.append(args[0]))
    research_tasks.reconcile_research()
    assert stale in published and fresh not in published


def test_expired_auth_sessions_are_purged(account_client, engine):
    from app.tasks.research_tasks import purge_auth_sessions

    client, email = account_client
    authenticate(client, email)
    login = client.post(
        "/api/v1/auth/login", json={"email": email, "password": "valid-test-passphrase"}
    )
    assert login.status_code == 200
    with Session(engine) as db, db.begin():
        expired, active = db.scalars(
            select(AuthSession.id).join(User).where(User.email == email.casefold())
        ).all()
        db.execute(
            update(AuthSession)
            .where(AuthSession.id == expired)
            .values(refresh_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    purge_auth_sessions()
    with Session(engine) as db:
        assert db.get(AuthSession, expired) is None
        assert db.get(AuthSession, active) is not None
