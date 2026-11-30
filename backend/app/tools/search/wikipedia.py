from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, ValidationError

from app.schemas.sources import SearchResult
from app.tools.search.base import ProviderError, SearchProvider

WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "ThinkMeshResearch/0.1 (open-source research tool)"


class Page(BaseModel):
    title: str
    snippet: str | None = None


class Query(BaseModel):
    search: list[dict[str, Any]]


class WikipediaResponse(BaseModel):
    query: Query


class WikipediaProvider(SearchProvider):
    """Keyless discovery of Wikipedia articles; the article itself is fetched as the source."""

    name = "wikipedia"

    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        request = self.validate_request(query, limit)
        payload = await self.request_json(
            "GET",
            WIKIPEDIA_API,
            headers={"User-Agent": USER_AGENT},
            params={
                "action": "query",
                "list": "search",
                "srsearch": request.query,
                "srlimit": str(request.limit),
                "srnamespace": "0",
                "format": "json",
            },
        )
        try:
            response = WikipediaResponse.model_validate(payload)
        except ValidationError:
            raise ProviderError("provider_invalid_response") from None
        results = []
        for raw in response.query.search[: request.limit]:
            try:
                page = Page.model_validate(raw)
                results.append(
                    SearchResult(
                        provider=self.name,
                        title=page.title,
                        url=f"https://en.wikipedia.org/wiki/{quote(page.title.replace(' ', '_'))}",
                        publisher="Wikipedia",
                        source_type="web",
                    )
                )
            except (ValidationError, ValueError):
                continue  # One malformed record must not discard the other results.
        return results
