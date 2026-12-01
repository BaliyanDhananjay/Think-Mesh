from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", PROJECT_ROOT / "backend" / ".env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = Field(default="", repr=False)
    redis_url: str = Field(default="", repr=False)
    frontend_url: AnyHttpUrl = "http://localhost:5173"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    tavily_api_key: SecretStr = SecretStr("")
    openalex_api_key: SecretStr = SecretStr("")
    research_contact_email: str = ""
    provider_timeout_seconds: float = Field(default=15, ge=1, le=60)
    provider_retry_attempts: int = Field(default=3, ge=1, le=5)
    retrieval_timeout_seconds: float = Field(default=30, ge=1, le=120)
    retrieval_max_bytes: int = Field(default=5_000_000, ge=1024, le=20_000_000)
    retrieval_max_redirects: int = Field(default=5, ge=0, le=10)
    retrieval_max_pdf_pages: int = Field(default=100, ge=1, le=500)
    retrieval_min_interval_seconds: float = Field(default=1, ge=0, le=60)
    retrieval_max_crawl_delay_seconds: float = Field(default=60, ge=0, le=600)

    llm_provider: Literal["", "openai", "openai_compatible"] = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = ""
    embedding_model: str = ""
    llm_timeout_seconds: float = Field(default=60, ge=1, le=600)
    llm_retry_attempts: int = Field(default=3, ge=1, le=6)
    llm_retry_backoff_seconds: float = Field(default=1, ge=0, le=10)
    llm_max_output_tokens: int = Field(default=4096, ge=256, le=64000)
    llm_temperature: float | None = Field(default=None, ge=0, le=2)
    llm_token_limit_param: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"
    llm_structured_mode: Literal["json_schema", "json_object"] = "json_schema"
    llm_input_cost_per_million: float | None = Field(default=None, ge=0)
    llm_output_cost_per_million: float | None = Field(default=None, ge=0)

    agent_timeout_seconds: float = Field(default=180, ge=1, le=1800)
    research_stage_timeout_seconds: float = Field(default=300, ge=10, le=1200)
    research_run_timeout_seconds: float = Field(default=1200, ge=60, le=3000)
    research_max_tokens: int = Field(default=160_000, ge=1024, le=4_000_000)
    research_max_active_per_user: int = Field(default=3, ge=1, le=100)
    review_quality_threshold: float = Field(default=0.7, ge=0, le=1)
    evidence_chunk_chars: int = Field(default=6000, ge=1000, le=30000)
    evidence_max_chunks_per_source: int = Field(default=5, ge=1, le=20)
    evidence_max_items_per_source: int = Field(default=8, ge=1, le=40)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if value and make_url(value).drivername != "postgresql+psycopg":
            raise ValueError("DATABASE_URL must use postgresql+psycopg")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: str) -> str:
        if value and urlsplit(value).scheme not in {"redis", "rediss"}:
            raise ValueError("REDIS_URL must use redis or rediss")
        return value

    @field_validator("llm_base_url")
    @classmethod
    def validate_llm_base_url(cls, value: str) -> str:
        if urlsplit(value).scheme not in {"http", "https"}:
            raise ValueError("LLM_BASE_URL must use http or https")
        return value.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
