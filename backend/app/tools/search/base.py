from abc import ABC, abstractmethod
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from app.config import Settings
from app.schemas.sources import SearchRequest, SearchResult


class ProviderError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class TransientProviderError(ProviderError):
    pass


class SearchProvider(ABC):
    name: str

    def __init__(self, client: httpx.AsyncClient, settings: Settings):
        self.client = client
        self.settings = settings

    def get_provider_name(self) -> str:
        return self.name

    @abstractmethod
    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        raise NotImplementedError

    async def health_check(self) -> bool:
        try:
            await self.search("research", 1)
            return True
        except ProviderError:
            return False

    def validate_request(self, query: str, limit: int) -> SearchRequest:
        return SearchRequest(query=query, limit=limit)

    async def request_json(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self.settings.provider_retry_attempts),
            wait=wait_random_exponential(multiplier=0.5, max=4),
            retry=retry_if_exception_type(TransientProviderError),
            reraise=True,
        ):
            with attempt:
                try:
                    response = await self.client.request(
                        method,
                        url,
                        timeout=self.settings.provider_timeout_seconds,
                        follow_redirects=False,
                        **kwargs,
                    )
                except (httpx.TimeoutException, httpx.TransportError):
                    raise TransientProviderError("provider_unreachable") from None
                except httpx.HTTPError:
                    raise ProviderError("provider_invalid_response") from None
                if response.status_code == 429:
                    raise ProviderError("provider_rate_limited")
                if response.status_code >= 500:
                    raise TransientProviderError("provider_unavailable")
                if response.status_code in {401, 403}:
                    raise ProviderError("provider_unauthorized")
                if not response.is_success:
                    raise ProviderError("provider_request_rejected")
                try:
                    payload = response.json()
                except ValueError:
                    raise ProviderError("provider_invalid_response") from None
                if not isinstance(payload, dict):
                    raise ProviderError("provider_invalid_response")
                return payload
        raise ProviderError("provider_unavailable")
