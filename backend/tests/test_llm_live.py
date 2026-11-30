import os

import httpx
import pytest
from pydantic import BaseModel

from app.config import Settings
from app.llm.base import ChatMessage
from app.llm.factory import create_llm_provider

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.live_provider,
    pytest.mark.skipif(
        os.getenv("THINKMESH_PROVIDER_SMOKE") != "1",
        reason="Opt in with THINKMESH_PROVIDER_SMOKE=1; makes real, billable LLM requests.",
    ),
]


class Capital(BaseModel):
    country: str
    capital: str


async def test_live_structured_output_from_the_configured_provider():
    settings = Settings()
    if not settings.llm_provider or not settings.llm_model:
        pytest.skip("LLM_PROVIDER and LLM_MODEL are not configured.")
    async with httpx.AsyncClient(trust_env=False) as client:
        provider = create_llm_provider(client, settings)
        result = await provider.generate_structured(
            [ChatMessage(role="user", content="Answer as JSON: what is the capital of France?")],
            Capital,
        )
    assert result.parsed.capital.lower() == "paris"
    assert result.usage.total_tokens > 0


async def test_live_embeddings_from_the_configured_provider():
    settings = Settings()
    if not settings.llm_provider or not settings.embedding_model:
        pytest.skip("LLM_PROVIDER and EMBEDDING_MODEL are not configured.")
    async with httpx.AsyncClient(trust_env=False) as client:
        result = await create_llm_provider(client, settings).embed(["graph neural networks"])
    assert len(result.vectors) == 1 and len(result.vectors[0]) > 0
