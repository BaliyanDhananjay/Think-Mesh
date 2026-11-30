import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import create_database_engine
from app.main import create_app
from app.models.accounts import User


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def account_client():
    if os.getenv("THINKMESH_INTEGRATION") != "1":
        pytest.skip("requires PostgreSQL and Redis")
    email = f"phase5-{uuid4().hex}@example.com"
    engine = create_database_engine(get_settings().database_url)
    assert engine is not None
    try:
        with TestClient(create_app()) as client:
            yield client, email
    finally:
        with Session(engine) as db, db.begin():
            db.execute(delete(User).where(User.email.in_([email, email.replace("@", "-other@")])))
        engine.dispose()
