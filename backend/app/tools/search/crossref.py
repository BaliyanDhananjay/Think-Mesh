from datetime import date
from itertools import takewhile
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.schemas.sources import SearchResult
from app.tools.retrieval.normalizer import normalize_doi
from app.tools.search.base import ProviderError, SearchProvider


class Contributor(BaseModel):
    given: str | None = None
    family: str | None = None
    name: str | None = None


class PublicationDate(BaseModel):
    date_parts: list[list[int | None]] = Field(alias="date-parts", default_factory=list)

    def as_text(self) -> str | None:
        if not self.date_parts:
            return None
        parts = list(takewhile(lambda part: part is not None, self.date_parts[0][:3]))
        if not parts:
            return None
        try:
            date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
        except ValueError:
            return None
        return "-".join(
            f"{part:04d}" if index == 0 else f"{part:02d}" for index, part in enumerate(parts)
        )


class Work(BaseModel):
    title: list[str] = Field(default_factory=list)
    url: str | None = Field(default=None, alias="URL")
    doi: str | None = Field(default=None, alias="DOI")
    author: list[Contributor] = Field(default_factory=list)
    publisher: str | None = None
    published: PublicationDate | None = None


class Message(BaseModel):
    items: list[dict[str, Any]]


class CrossrefResponse(BaseModel):
    message: Message


class CrossrefProvider(SearchProvider):
    name = "crossref"

    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        request = self.validate_request(query, limit)
        params = {"query.bibliographic": request.query, "rows": str(request.limit)}
        if self.settings.research_contact_email:
            params["mailto"] = self.settings.research_contact_email
        payload = await self.request_json("GET", "https://api.crossref.org/works", params=params)
        try:
            response = CrossrefResponse.model_validate(payload)
        except ValidationError:
            raise ProviderError("provider_invalid_response") from None
        results = []
        for raw in response.message.items[: request.limit]:
            try:
                work = Work.model_validate(raw)
                doi = normalize_doi(work.doi)
                url = work.url or (f"https://doi.org/{doi}" if doi else None)
                if not url:
                    continue
                names = [
                    entry.name or " ".join(filter(None, (entry.given, entry.family)))
                    for entry in work.author
                ]
                results.append(
                    SearchResult(
                        provider=self.name,
                        title=work.title[0] if work.title else None,
                        url=url,
                        doi=doi,
                        author="; ".join(filter(None, names)) or None,
                        publication_date=work.published.as_text() if work.published else None,
                        publisher=work.publisher,
                        source_type="academic",
                    )
                )
            except (ValidationError, ValueError):
                continue  # One malformed record must not discard the other results.
        return results
