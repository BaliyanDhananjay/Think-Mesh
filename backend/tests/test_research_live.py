import os

import httpx
import pytest

from app.config import Settings
from app.tools.retrieval.fetcher import DocumentFetcher
from app.tools.search.crossref import CrossrefProvider
from app.tools.search.openalex import OpenAlexProvider
from app.tools.search.web_search import WebSearchProvider

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.live_provider,
    pytest.mark.skipif(
        os.getenv("THINKMESH_PROVIDER_SMOKE") != "1",
        reason="Opt in with THINKMESH_PROVIDER_SMOKE=1; makes real external requests.",
    ),
]


async def test_live_crossref_search_returns_actual_publication_metadata():
    async with httpx.AsyncClient(trust_env=False) as client:
        results = await CrossrefProvider(client, Settings()).search(
            "graph neural networks drug discovery", 1
        )
    assert len(results) == 1
    assert results[0].url.startswith("http")
    assert results[0].doi


async def test_live_original_html_is_retrieved_with_robots_and_tls_checks():
    async with DocumentFetcher(Settings()) as fetcher:
        document = await fetcher.fetch("https://www.python.org/doc/")
    assert "Python" in document.text
    assert len(document.text) > 100
    assert len(document.content_hash) == 64


async def test_live_openalex_search_with_optional_key():
    settings = Settings()
    async with httpx.AsyncClient(trust_env=False) as client:
        assert await OpenAlexProvider(client, settings).search("graph neural networks", 1)


async def test_live_tavily_when_configured():
    settings = Settings()
    if not settings.tavily_api_key.get_secret_value():
        pytest.skip("TAVILY_API_KEY is not configured.")
    async with httpx.AsyncClient(trust_env=False) as client:
        assert await WebSearchProvider(client, settings).search("graph neural networks", 1)
