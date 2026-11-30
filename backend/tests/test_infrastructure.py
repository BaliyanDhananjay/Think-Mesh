import os

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("THINKMESH_INTEGRATION") != "1",
    reason="Set THINKMESH_INTEGRATION=1 with running PostgreSQL and Redis.",
)
def test_real_database_and_redis_readiness():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 200
        assert response.json()["checks"] == {"api": "ok", "postgresql": "ok", "redis": "ok"}
