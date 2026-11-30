import httpx

from app.config import Settings
from app.tools.search.base import SearchProvider
from app.tools.search.crossref import CrossrefProvider
from app.tools.search.openalex import OpenAlexProvider
from app.tools.search.web_search import WebSearchProvider
from app.tools.search.wikipedia import WikipediaProvider


def create_search_providers(
    names: list[str], client: httpx.AsyncClient, settings: Settings
) -> list[SearchProvider]:
    adapters = {
        "crossref": CrossrefProvider,
        "openalex": OpenAlexProvider,
        "tavily": WebSearchProvider,
        "wikipedia": WikipediaProvider,
    }
    if not names or any(name not in adapters for name in names):
        raise ValueError("Choose crossref, openalex, tavily, and/or wikipedia.")
    return [adapters[name](client, settings) for name in dict.fromkeys(names)]
