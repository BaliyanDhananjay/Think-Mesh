from typing import Any

from pydantic import BaseModel, ValidationError

from app.schemas.sources import SearchResult
from app.tools.search.base import ProviderError, SearchProvider


class WebResult(BaseModel):
    title: str | None = None
    url: str
    content: str | None = None


class WebResponse(BaseModel):
    results: list[dict[str, Any]]


class WebSearchProvider(SearchProvider):
    name = "tavily"

    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        request = self.validate_request(query, limit)
        key = self.settings.tavily_api_key.get_secret_value()
        if not key:
            raise ProviderError("provider_not_configured")
        payload = await self.request_json(
            "POST",
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "query": request.query,
                "max_results": request.limit,
                "search_depth": "basic",
                "include_answer": False,
                "include_raw_content": False,
            },
        )
        try:
            response = WebResponse.model_validate(payload)
        except ValidationError:
            raise ProviderError("provider_invalid_response") from None
        results = []
        for raw in response.results[: request.limit]:
            try:
                item = WebResult.model_validate(raw)
                results.append(
                    SearchResult(
                        provider=self.name,
                        title=item.title,
                        url=item.url,
                        snippet=item.content,
                        source_type="web",
                    )
                )
            except (ValidationError, ValueError):
                continue  # One malformed record must not discard the other results.
        return results
