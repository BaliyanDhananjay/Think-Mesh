from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from app.schemas.sources import CollectionOptions, RetrievedDocument, SearchResult
from app.services.source_service import SourceCollectionService, canonical_url, source_id
from app.tools.search.base import ProviderError
from app.utils.exceptions import RetrievalError

pytestmark = pytest.mark.anyio


def result(url="https://example.org/paper", **overrides):
    return SearchResult(provider="crossref", url=url, source_type="academic", **overrides)


def document(url="https://example.org/paper", text="Exact original source text", digest="a"):
    return RetrievedDocument(
        url=url,
        text=text,
        content_hash=digest * 64,
        text_hash=digest * 64,
        retrieved_at=datetime.now(UTC),
    )


def provider(name, results):
    adapter = AsyncMock()
    adapter.name = name
    adapter.search.return_value = results
    return adapter


async def test_deduplicates_doi_variants_and_keeps_discovery_provenance():
    first = result(doi="10.1234/ABC")
    second = result(url="https://repository.example.org/paper", doi="https://doi.org/10.1234/abc")
    fetcher = AsyncMock()
    fetcher.fetch.return_value = document()
    service = SourceCollectionService(
        [
            provider("crossref", [first]),
            provider("openalex", [second]),
        ],
        fetcher,
    )
    collected = await service.collect(["graph research"])
    assert len(collected.sources) == 1
    assert collected.sources[0].discovered_by == ["crossref", "openalex"]
    assert collected.sources[0].extracted_content == "Exact original source text"
    fetcher.fetch.assert_awaited_once()


async def test_source_and_search_budgets_are_hard_limits():
    adapter = provider("crossref", [result(f"https://example.org/{index}") for index in range(10)])
    fetcher = AsyncMock()
    fetcher.fetch.return_value = document()
    collected = await SourceCollectionService([adapter], fetcher).collect(
        ["first query", "second query"], CollectionOptions(max_sources=2, max_search_requests=1)
    )
    assert len(collected.sources) == 2
    assert collected.search_requests == 1
    assert fetcher.fetch.await_count == 2


async def test_provider_outage_does_not_hide_results_from_other_providers():
    failing = provider("tavily", [])
    failing.search.side_effect = ProviderError("provider_not_configured")
    fetcher = AsyncMock()
    fetcher.fetch.return_value = document()
    collected = await SourceCollectionService(
        [failing, provider("crossref", [result()])], fetcher
    ).collect(["graph research"])
    assert collected.sources[0].retrieval_status == "retrieved"
    assert collected.provider_failures[0].code == "provider_not_configured"


async def test_failed_retrieval_never_promotes_a_snippet_to_evidence():
    fetcher = AsyncMock()
    fetcher.fetch.side_effect = RetrievalError("robots_denied", "blocked")
    collected = await SourceCollectionService(
        [provider("crossref", [result(snippet="Search snippet must not become evidence")])], fetcher
    ).collect(["graph research"])
    source = collected.sources[0]
    assert source.retrieval_status == "blocked"
    assert source.extracted_content is None and source.content_hash is None
    assert source.error_code == "robots_denied"


async def test_matching_original_content_is_marked_as_duplicate():
    fetcher = AsyncMock()
    fetcher.fetch.side_effect = [document(), document(url="https://other.example.org/copy")]
    collected = await SourceCollectionService(
        [
            provider(
                "crossref",
                [
                    result(),
                    result(url="https://other.example.org/copy"),
                ],
            )
        ],
        fetcher,
    ).collect(["graph research"])
    assert collected.sources[1].retrieval_status == "duplicate"
    assert collected.sources[1].duplicate_of == collected.sources[0].id


async def test_ids_are_stable_and_only_tracking_parameters_are_removed():
    assert source_id(result(url="https://example.org/paper#abstract")) == source_id(result())
    assert (
        canonical_url("https://example.org/paper?utm_source=test&id=42")
        == "https://example.org/paper?id=42"
    )
    assert source_id(result(doi="10.1234/ABC")) == source_id(result(doi="10.1234/abc"))


async def test_empty_results_are_an_empty_collection_not_fake_sources():
    fetcher = AsyncMock()
    collected = await SourceCollectionService([provider("crossref", [])], fetcher).collect(
        ["test query"]
    )
    assert collected.sources == []
    fetcher.fetch.assert_not_awaited()


async def test_invalid_queries_fail_before_search_or_retrieval():
    adapter = provider("crossref", [])
    with pytest.raises(ValueError):
        await SourceCollectionService([adapter], AsyncMock()).collect([])
    adapter.search.assert_not_awaited()
