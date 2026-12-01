import httpx
import pytest

from app.config import Settings
from app.tools.search.base import ProviderError
from app.tools.search.crossref import CrossrefProvider
from app.tools.search.openalex import OpenAlexProvider
from app.tools.search.web_search import WebSearchProvider
from app.tools.search.wikipedia import WikipediaProvider

pytestmark = pytest.mark.anyio


async def test_tavily_uses_bearer_auth_and_never_treats_snippets_as_documents():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer test-key"
        assert "test-key" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://example.org/article",
                        "title": "Paper",
                        "content": "Discovery only",
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = WebSearchProvider(client, Settings(_env_file=None, tavily_api_key="test-key"))
        result = (await provider.search("graph neural networks"))[0]
    assert result.snippet == "Discovery only"
    assert result.author is None and result.publication_date is None
    assert "extracted_content" not in result.model_dump()


async def test_wikipedia_returns_article_urls_without_a_key_and_skips_bad_rows():
    def handler(request):
        assert request.url.params["srsearch"] == "merge sort stability"
        assert "ThinkMesh" in request.headers["User-Agent"]
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [
                        {"title": "Merge sort", "snippet": "<span>discovery only</span>"},
                        {"snippet": "no title"},
                        {"title": "Stable sort (computing)"},
                    ]
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = WikipediaProvider(client, Settings(_env_file=None))
        results = await provider.search("merge sort stability")
    assert [item.url for item in results] == [
        "https://en.wikipedia.org/wiki/Merge_sort",
        "https://en.wikipedia.org/wiki/Stable_sort_%28computing%29",
    ]
    assert {item.source_type for item in results} == {"web"}
    assert all(item.snippet is None for item in results)


async def test_missing_tavily_key_does_not_make_a_network_request():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: pytest.fail())
    ) as client:
        provider = WebSearchProvider(client, Settings(_env_file=None, tavily_api_key=""))
        with pytest.raises(ProviderError, match="provider_not_configured"):
            await provider.search("test query")


async def test_crossref_preserves_partial_dates_and_missing_metadata():
    payload = {
        "message": {
            "items": [
                {
                    "DOI": "10.1234/ABC",
                    "title": ["Graph study"],
                    "published": {"date-parts": [[2024]]},
                },
                {
                    "URL": "https://example.org/paper",
                    "author": [{"given": "Ada", "family": "Lovelace"}],
                },
            ]
        }
    }
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as client:
        results = await CrossrefProvider(client, Settings(_env_file=None)).search("graph study")
    assert results[0].publication_date == "2024"
    assert results[0].doi == "10.1234/abc"
    assert results[0].author is None
    assert results[1].title is None
    assert results[1].author == "Ada Lovelace"


async def test_openalex_prefers_accessible_original_landing_page():
    payload = {
        "results": [
            {
                "display_name": "Molecular graphs",
                "doi": "https://doi.org/10.1234/ABC",
                "best_oa_location": {"landing_page_url": "https://repository.example.org/paper"},
                "authorships": [{"author": {"display_name": "Research Author"}}],
            }
        ]
    }
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as client:
        results = await OpenAlexProvider(client, Settings(_env_file=None)).search(
            "molecular graphs"
        )
    assert results[0].url == "https://repository.example.org/paper"
    assert results[0].publication_date is None


async def test_transient_failures_are_bounded_and_errors_are_sanitized():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(503, text="secret-provider-debug-information")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = CrossrefProvider(client, Settings(_env_file=None, provider_retry_attempts=2))
        with pytest.raises(ProviderError, match="^provider_unavailable$"):
            await provider.search("test query")
    assert len(requests) == 2


@pytest.mark.parametrize(
    "status,code", [(401, "provider_unauthorized"), (429, "provider_rate_limited")]
)
async def test_auth_and_rate_limit_errors_do_not_retry(status, code):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderError, match=code):
            await CrossrefProvider(client, Settings(_env_file=None)).search("test query")
    assert len(requests) == 1


async def test_undecodable_provider_response_is_a_provider_error():
    def handler(request):
        raise httpx.DecodingError("bad body", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ProviderError, match="provider_invalid_response"):
            await CrossrefProvider(client, Settings(_env_file=None)).search("test query")


async def test_malformed_provider_data_is_rejected():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"message": {"items": "invalid"}})
        )
    ) as client:
        with pytest.raises(ProviderError, match="provider_invalid_response"):
            await CrossrefProvider(client, Settings(_env_file=None)).search("test query")


async def test_crossref_null_date_parts_do_not_discard_the_result():
    payload = {
        "message": {
            "items": [
                {"DOI": "10.1234/a", "published": {"date-parts": [[None]]}},
                {"DOI": "10.1234/b", "published": {"date-parts": [[2024, None]]}},
            ]
        }
    }
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as client:
        results = await CrossrefProvider(client, Settings(_env_file=None)).search("test query")
    assert [result.publication_date for result in results] == [None, "2024"]


async def test_one_malformed_record_does_not_discard_valid_results():
    crossref = {
        "message": {
            "items": [
                {"URL": "http://exa mple.com/", "title": ["Broken"]},
                {"title": "not-a-list", "DOI": "10.1234/bad"},
                {"URL": "https://example.org/good", "title": ["Good"]},
            ]
        }
    }
    openalex = {
        "results": [
            {
                "display_name": "Broken",
                "best_oa_location": {"landing_page_url": "http://exa mple.com/"},
            },
            {"display_name": "Good", "best_oa_location": {"landing_page_url": "https://ok.org/p"}},
        ]
    }
    tavily = {
        "results": [
            {"title": "Broken", "url": "not a url"},
            {"title": "Good", "url": "https://example.org/good", "content": "snippet"},
        ]
    }
    cases = [
        (CrossrefProvider, crossref, Settings(_env_file=None), "Good"),
        (OpenAlexProvider, openalex, Settings(_env_file=None), "Good"),
        (WebSearchProvider, tavily, Settings(_env_file=None, tavily_api_key="key"), "Good"),
    ]
    for provider, payload, config, expected in cases:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request, body=payload: httpx.Response(200, json=body)
            )
        ) as client:
            results = await provider(client, config).search("test query")
        assert [result.title for result in results] == [expected], provider.__name__
