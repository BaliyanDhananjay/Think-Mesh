import hashlib
from collections.abc import Sequence

import httpx

from app.schemas.sources import (
    CollectedSource,
    CollectionOptions,
    CollectionResult,
    ProviderFailure,
    SearchRequest,
    SearchResult,
)
from app.tools.retrieval.fetcher import DocumentFetcher
from app.tools.retrieval.normalizer import normalize_doi, normalize_url
from app.tools.search.base import ProviderError, SearchProvider
from app.utils.exceptions import RetrievalError

TRACKING_PARAMETERS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
}


def canonical_url(value: str) -> str:
    url = httpx.URL(normalize_url(value))
    for parameter in TRACKING_PARAMETERS:
        url = url.copy_remove_param(parameter)
    return str(url)


def source_keys(source: SearchResult) -> set[str]:
    keys = {f"url:{canonical_url(source.url)}"}
    doi = normalize_doi(source.doi)
    if doi:
        keys.add(f"doi:{doi}")
    return keys


def source_id(source: SearchResult) -> str:
    doi = normalize_doi(source.doi)
    identity = f"doi:{doi}" if doi else f"url:{canonical_url(source.url)}"
    return "S" + hashlib.sha256(identity.encode()).hexdigest()[:16]


class SourceCollectionService:
    def __init__(self, providers: Sequence[SearchProvider], fetcher: DocumentFetcher):
        self.providers = providers
        self.fetcher = fetcher

    async def collect(
        self, queries: list[str], options: CollectionOptions | None = None
    ) -> CollectionResult:
        options = options or CollectionOptions()
        if not queries or len(queries) > options.max_queries:
            raise ValueError("Query count must be between 1 and the configured maximum.")
        queries = list(dict.fromkeys(SearchRequest(query=query).query for query in queries))
        sources: list[CollectedSource] = []
        failures: list[ProviderFailure] = []
        index: dict[str, CollectedSource] = {}
        requests = 0
        for query in queries:
            for provider in self.providers:
                if requests >= options.max_search_requests or len(sources) >= options.max_sources:
                    break
                requests += 1
                try:
                    results = await provider.search(query, options.results_per_query)
                except ProviderError as error:
                    failures.append(ProviderFailure(provider=provider.name, code=error.code))
                    continue
                for candidate in results[: options.results_per_query]:
                    keys = source_keys(candidate)
                    existing = next((index[key] for key in sorted(keys) if key in index), None)
                    if existing:
                        if provider.name not in existing.discovered_by:
                            existing.discovered_by.append(provider.name)
                        if query not in existing.queries:
                            existing.queries.append(query)
                        for field in ("title", "author", "publication_date", "publisher", "doi"):
                            if getattr(existing, field) is None:
                                setattr(existing, field, getattr(candidate, field))
                        for key in keys:
                            index[key] = existing
                        continue
                    if len(sources) >= options.max_sources:
                        break
                    source = CollectedSource(
                        **candidate.model_dump(),
                        id=source_id(candidate),
                        discovered_by=[provider.name],
                        queries=[query],
                        retrieval_status="pending",
                    )
                    sources.append(source)
                    for key in keys:
                        index[key] = source
        hashes: dict[str, str] = {}
        for source in sources:
            try:
                document = await self.fetcher.fetch(source.url)
            except RetrievalError as error:
                source.retrieval_status = error.status
                source.error_code = error.code
                continue
            source.retrieval_status = "retrieved"
            source.retrieved_at = document.retrieved_at
            source.extracted_content = document.text
            source.content_hash = document.content_hash
            source.pages = document.pages
            source.resolved_url = document.url
            source.title = source.title or document.title
            source.author = source.author or document.author
            source.publisher = source.publisher or httpx.URL(document.url).host
            if document.text_hash in hashes:
                source.retrieval_status = "duplicate"
                source.duplicate_of = hashes[document.text_hash]
            else:
                hashes[document.text_hash] = source.id
        return CollectionResult(
            sources=sources, provider_failures=failures, search_requests=requests
        )
