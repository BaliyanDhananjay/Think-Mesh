import httpx

from app.config import Settings
from app.llm.base import LLMError, LLMProvider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider

# Register additional adapters here; application code only depends on LLMProvider.
_ADAPTERS = {"openai": OpenAICompatibleProvider, "openai_compatible": OpenAICompatibleProvider}


def llm_http_client() -> httpx.AsyncClient:
    # No keep-alive: a pooled connection that a proxy silently dropped would hang until timeout.
    return httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_keepalive_connections=0),
    )


def create_llm_provider(client: httpx.AsyncClient, settings: Settings) -> LLMProvider:
    if not settings.llm_provider:
        raise LLMError("llm_not_configured")
    if not settings.llm_model:
        raise LLMError("llm_model_not_configured")
    if settings.llm_provider == "openai" and not settings.llm_api_key.get_secret_value():
        raise LLMError("llm_api_key_not_configured")
    return _ADAPTERS[settings.llm_provider](client, settings, name=settings.llm_provider)
