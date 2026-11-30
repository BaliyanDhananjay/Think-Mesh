from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.dependencies import get_database_engine, get_redis
from app.main import create_app


@pytest.fixture
def client():
    application = create_app(Settings(_env_file=None, database_url="", redis_url=""))
    with TestClient(application) as test_client:
        yield test_client


def test_liveness_without_external_services(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["checks"] == {"api": "ok"}
    assert response.json()["service"] == "ThinkMesh API"
    assert UUID(response.headers["X-Request-ID"])


def test_readiness_does_not_claim_unconfigured_services_are_healthy(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["checks"] == {
        "api": "ok",
        "postgresql": "not_configured",
        "redis": "not_configured",
    }


def test_readiness_checks_both_services(client):
    engine = MagicMock()
    redis = AsyncMock()
    client.app.dependency_overrides[get_database_engine] = lambda: engine
    client.app.dependency_overrides[get_redis] = lambda: redis
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"] == {"api": "ok", "postgresql": "ok", "redis": "ok"}
    engine.connect.return_value.__enter__.return_value.execute.assert_called_once()
    redis.ping.assert_awaited_once()


@pytest.mark.parametrize("dependency", ["postgresql", "redis"])
def test_dependency_failure_is_sanitized(client, dependency):
    engine = MagicMock()
    redis = AsyncMock()
    if dependency == "postgresql":
        engine.connect.side_effect = ConnectionError("secret-database-password")
    else:
        redis.ping.side_effect = ConnectionError("secret-redis-password")
    client.app.dependency_overrides[get_database_engine] = lambda: engine
    client.app.dependency_overrides[get_redis] = lambda: redis
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"][dependency] == "unavailable"
    assert "secret" not in response.text


def test_cors_is_restricted_to_frontend(client):
    allowed = client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    denied = client.get("/api/v1/health", headers={"Origin": "https://untrusted.example"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in denied.headers


def test_production_hides_api_documentation():
    application = create_app(Settings(_env_file=None, environment="production"))
    with TestClient(application) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
