import json
from contextvars import ContextVar
from dataclasses import dataclass

from pydantic import BaseModel

from app.llm.base import (
    ChatMessage,
    ChatResponse,
    EmbeddingResponse,
    LLMError,
    LLMProvider,
    TokenUsage,
    ToolDefinition,
)
from app.llm.schema import strict_json_schema


@dataclass
class Ledger:
    limit: int
    charged: int
    usage: TokenUsage


ledger_context: ContextVar[Ledger] = ContextVar("workflow_token_ledger")


class BudgetedProvider(LLMProvider):
    def __init__(self, provider: LLMProvider, output_limit: int, transport_attempts: int):
        self.provider = provider
        self.name = provider.name
        self.model = provider.model
        self.embedding_model = provider.embedding_model
        self.output_limit = output_limit
        self.transport_attempts = transport_attempts

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        response_schema: type[BaseModel] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatResponse:
        if tools or any(message.tool_calls or message.role == "tool" for message in messages):
            raise LLMError("workflow_tools_not_allowed")
        ledger = ledger_context.get()
        schema = strict_json_schema(response_schema) if response_schema else {}
        messages_json = json.dumps([message.model_dump() for message in messages])
        input_estimate = len(messages_json) + 2 * len(json.dumps(schema)) + 512
        available = (ledger.limit - ledger.charged) // self.transport_attempts - input_estimate
        output_limit = min(self.output_limit, max_output_tokens or self.output_limit, available)
        if output_limit < 256:
            raise LLMError("workflow_token_budget_exhausted")
        reserved = input_estimate + output_limit
        before = ledger.charged
        # Hold the worst case while the request may still be retried, then settle to what was spent.
        ledger.charged = before + reserved * self.transport_attempts
        try:
            response = await self.provider.chat(
                messages, response_schema=response_schema, max_output_tokens=output_limit
            )
        except BaseException:
            ledger.charged = before + reserved
            raise
        ledger.usage = ledger.usage + response.usage
        ledger.charged = before + (response.usage.total_tokens or reserved)
        if ledger.charged > ledger.limit:
            raise LLMError("workflow_token_budget_exhausted")
        return response

    async def embed(self, texts: list[str]) -> EmbeddingResponse:
        raise LLMError("workflow_embeddings_not_allowed")
