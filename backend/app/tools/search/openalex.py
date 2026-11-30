from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.schemas.sources import SearchResult
from app.tools.retrieval.normalizer import normalize_doi
from app.tools.search.base import ProviderError, SearchProvider


class Author(BaseModel):
    display_name: str | None = None


class Authorship(BaseModel):
    author: Author


class Venue(BaseModel):
    display_name: str | None = None


class Location(BaseModel):
    landing_page_url: str | None = None
    pdf_url: str | None = None
    source: Venue | None = None


class Work(BaseModel):
    display_name: str | None = None
    doi: str | None = None
    publication_date: str | None = None
    authorships: list[Authorship] = Field(default_factory=list)
    primary_location: Location | None = None
    best_oa_location: Location | None = None


class OpenAlexResponse(BaseModel):
    results: list[dict[str, Any]]


class OpenAlexProvider(SearchProvider):
    name = "openalex"

    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        request = self.validate_request(query, limit)
        key = self.settings.openalex_api_key.get_secret_value()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        payload = await self.request_json(
            "GET",
            "https://api.openalex.org/works",
            headers=headers,
            params={"search": request.query, "per_page": request.limit},
        )
        try:
            response = OpenAlexResponse.model_validate(payload)
        except ValidationError:
            raise ProviderError("provider_invalid_response") from None
        results = []
        for raw in response.results[: request.limit]:
            try:
                work = Work.model_validate(raw)
                location = work.best_oa_location or work.primary_location
                url = (location.landing_page_url or location.pdf_url) if location else None
                doi = normalize_doi(work.doi)
                if not url and doi:
                    url = f"https://doi.org/{doi}"
                if not url:
                    continue
                names = [entry.author.display_name for entry in work.authorships]
                results.append(
                    SearchResult(
                        provider=self.name,
                        title=work.display_name,
                        url=url,
                        author="; ".join(name for name in names if name) or None,
                        publication_date=work.publication_date,
                        doi=doi,
                        source_type="academic",
                        publisher=httpx.URL(url).host,
                    )
                )
            except (ValidationError, ValueError, httpx.InvalidURL):
                continue  # One malformed record must not discard the other results.
        return results
