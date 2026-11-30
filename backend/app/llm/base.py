import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

Role = Literal["system", "user", "assistant", "tool"]


class LLMError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class TransientLLMError(LLMError):
    pass


class LLMRefusalError(LLMError):
    pass


class LLMOutputError(LLMError):
    pass


class ToolDefinition(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    description: str
    parameters: dict[str, Any]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ChatMessage(BaseModel):
    role: Role
    content: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] | None = None


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )


def estimate_cost(usage: TokenUsage, input_rate: float | None, output_rate: float | None):
    """Estimated USD cost from per-million-token rates, or None when rates are not configured."""
    if input_rate is None or output_rate is None:
        return None
    return (usage.prompt_tokens * input_rate + usage.completion_tokens * output_rate) / 1_000_000


class ChatResponse(BaseModel):
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model: str = ""
    finish_reason: str | None = None
    refusal: str | None = None


class EmbeddingResponse(BaseModel):
    vectors: list[list[float]]
    usage: TokenUsage = Field(default_factory=TokenUsage)
    model: str = ""


@dataclass
class StructuredResult[T]:
    parsed: T
    usage: TokenUsage
    model: str


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def _strip_fences(content: str) -> str:
    match = _FENCE.match(content)
    return match.group(1) if match else content


def _error_summary(error: ValidationError) -> str:
    # Only locations and messages: never echo the model's own (possibly untrusted) values.
    parts = [
        f"{'.'.join(str(part) for part in item['loc']) or 'root'}: {item['msg']}"
        for item in error.errors()[:8]
    ]
    return "; ".join(parts)


class LLMProvider(ABC):
    name: str
    model: str
    embedding_model: str

    @abstractmethod
    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        response_schema: type[BaseModel] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatResponse: ...

    @abstractmethod
    async def embed(self, texts: list[str]) -> EmbeddingResponse: ...

    async def generate_structured[T: BaseModel](
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        repair_attempts: int = 1,
        max_output_tokens: int | None = None,
    ) -> StructuredResult[T]:
        conversation = list(messages)
        usage = TokenUsage()
        for _attempt in range(repair_attempts + 1):
            response = await self.chat(
                conversation, response_schema=schema, max_output_tokens=max_output_tokens
            )
            usage = usage + response.usage
            if response.refusal:
                raise LLMRefusalError("llm_refusal")
            if response.finish_reason == "length":
                raise LLMOutputError("llm_output_truncated")
            if response.finish_reason == "content_filter":
                raise LLMOutputError("llm_content_filtered")
            content = response.content or ""
            try:
                parsed = schema.model_validate_json(_strip_fences(content))
            except ValidationError as error:
                summary = _error_summary(error)
            else:
                return StructuredResult(parsed=parsed, usage=usage, model=response.model)
            conversation = [
                *conversation,
                ChatMessage(role="assistant", content=content),
                ChatMessage(
                    role="user",
                    content=(
                        f"Your previous JSON failed validation: {summary}. "
                        "Return only the corrected JSON object."
                    ),
                ),
            ]
        raise LLMOutputError("llm_invalid_structured_output")
