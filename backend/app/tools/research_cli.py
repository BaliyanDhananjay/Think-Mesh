import argparse
import asyncio
import os
from pathlib import Path
from uuid import uuid4

import httpx

from app.config import Settings
from app.schemas.sources import CollectionOptions
from app.services.source_service import SourceCollectionService
from app.tools.retrieval.fetcher import DocumentFetcher
from app.tools.search.factory import create_search_providers


async def run(query: str, providers: list[str], max_sources: int) -> int:
    settings = Settings()
    options = CollectionOptions(max_sources=max_sources)
    async with httpx.AsyncClient(trust_env=False) as client, DocumentFetcher(settings) as fetcher:
        adapters = create_search_providers(providers, client, settings)
        result = await SourceCollectionService(adapters, fetcher).collect([query], options)
    storage = Path(__file__).resolve().parents[2] / "storage" / "collections"
    storage.mkdir(parents=True, exist_ok=True)
    destination = storage / f"{uuid4()}.json"
    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(result.model_dump_json(indent=2))
    retrieved = sum(source.retrieval_status == "retrieved" for source in result.sources)
    print(f"Discovered {len(result.sources)} sources; retrieved {retrieved} original documents.")
    for failure in result.provider_failures:
        print(f"{failure.provider}: {failure.code}")
    print(f"Collection manifest: {destination}")
    return 0 if retrieved else 2


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect original research sources, not a report.")
    parser.add_argument("query")
    parser.add_argument(
        "--providers",
        nargs="+",
        choices=["crossref", "openalex", "tavily", "wikipedia"],
        default=["crossref", "openalex"],
    )
    parser.add_argument("--max-sources", type=int, default=3, choices=range(1, 51), metavar="1-50")
    arguments = parser.parse_args()
    if len(arguments.query.strip()) < 3:
        parser.error("query must be at least 3 characters")
    raise SystemExit(asyncio.run(run(arguments.query, arguments.providers, arguments.max_sources)))


if __name__ == "__main__":
    main()
