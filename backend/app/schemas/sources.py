from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.tools.retrieval.normalizer import normalize_url


class SearchRequest(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)

    @field_validator("query", mode="before")
    @classmethod
    def strip_query(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class SearchResult(BaseModel):
    provider: str
    title: str | None = None
    url: str
    author: str | None = None
    publication_date: str | None = None
    publisher: str | None = None
    source_type: Literal["web", "academic"]
    doi: str | None = None
    snippet: str | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return normalize_url(value)


class DocumentPage(BaseModel):
    page_number: int
    text: str


class ExtractedDocument(BaseModel):
    text: str
    title: str | None = None
    author: str | None = None
    pages: list[DocumentPage] = Field(default_factory=list)


class RetrievedDocument(ExtractedDocument):
    url: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    content_hash: str
    text_hash: str


class CollectedSource(SearchResult):
    id: str
    discovered_by: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    retrieval_status: Literal[
        "pending", "retrieved", "failed", "blocked", "unsupported", "duplicate"
    ]
    retrieved_at: datetime | None = None
    extracted_content: str | None = None
    content_hash: str | None = None
    pages: list[DocumentPage] = Field(default_factory=list)
    error_code: str | None = None
    duplicate_of: str | None = None
    resolved_url: str | None = None


class ProviderFailure(BaseModel):
    provider: str
    code: str


class CollectionOptions(BaseModel):
    max_sources: int = Field(default=8, ge=1, le=50)
    results_per_query: int = Field(default=5, ge=1, le=20)
    max_queries: int = Field(default=5, ge=1, le=10)
    max_search_requests: int = Field(default=12, ge=1, le=30)


class CollectionResult(BaseModel):
    sources: list[CollectedSource]
    provider_failures: list[ProviderFailure]
    search_requests: int
