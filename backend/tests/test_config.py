import pytest
from pydantic import ValidationError

from app.config import Settings
from app.database.session import create_database_engine


def test_missing_database_does_not_create_an_implicit_database():
    assert create_database_engine("") is None


@pytest.mark.parametrize("url", ["sqlite:///local.db", "postgresql://localhost/thinkmesh"])
def test_only_explicit_psycopg_postgres_driver_is_accepted(url):
    with pytest.raises(ValidationError, match="postgresql\\+psycopg"):
        Settings(_env_file=None, database_url=url)


def test_non_redis_broker_is_rejected():
    with pytest.raises(ValidationError, match="redis or rediss"):
        Settings(_env_file=None, redis_url="http://localhost:6379")


def test_database_credentials_are_not_in_settings_repr():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:private-password@localhost/thinkmesh",
        redis_url="redis://:private-password@localhost/0",
    )
    assert "private-password" not in repr(settings)


def test_empty_environment_values_fall_back_to_defaults(monkeypatch):
    for name in ("LLM_TIMEOUT_SECONDS", "LLM_TEMPERATURE", "LLM_STRUCTURED_MODE"):
        monkeypatch.setenv(name, "")
    settings = Settings(_env_file=None)
    assert settings.llm_timeout_seconds == 60
    assert settings.llm_temperature is None
    assert settings.llm_structured_mode == "json_schema"
