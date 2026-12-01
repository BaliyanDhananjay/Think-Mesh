import json
import logging
import math
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import perf_counter
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception_type,
    stop_after_attempt,
    wait_random_exponential,
)

from app.config import Settings
from app.llm.base import (
    ChatMessage,
    ChatResponse,
    EmbeddingResponse,
    LLMError,
    LLMOutputError,
    LLMProvider,
    TokenUsage,
    ToolCall,
    ToolDefinition,
    TransientLLMError,
)
from app.llm.schema import strict_json_schema

logger = logging.getLogger(__name__)


class _Function(BaseModel):
    name: str
    arguments: str = "{}"


class _ToolCallPayload(BaseModel):
    id: str
    function: _Function


class _MessagePayload(BaseModel):
    content: str | None = None
    refusal: str | None = None
    tool_calls: list[_ToolCallPayload] | None = None


class _Choice(BaseModel):
    message: _MessagePayload
    finish_reason: str | None = None


class _Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class _ChatPayload(BaseModel):
    choices: list[_Choice] = Field(min_length=1)
    usage: _Usage | None = None
    model: str = ""


class _EmbeddingItem(BaseModel):
    embedding: list[float]
    index: int


class _EmbeddingPayload(BaseModel):
    data: list[_EmbeddingItem]
    usage: _Usage | None = None
    model: str = ""


def _wire_message(message: ChatMessage) -> dict[str, Any]:
    wire: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_call_id:
        wire["tool_call_id"] = message.tool_call_id
    if message.tool_calls:
        wire["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
            }
            for call in message.tool_calls
        ]
    return wire


def _usage(raw: _Usage | None) -> TokenUsage:
    if raw is None:
        return TokenUsage()
    total = raw.total_tokens or raw.prompt_tokens + raw.completion_tokens
    return TokenUsage(
        prompt_tokens=raw.prompt_tokens, completion_tokens=raw.completion_tokens, total_tokens=total
    )


def _tool_arguments(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except ValueError:
        raise LLMOutputError("llm_invalid_tool_arguments") from None
    if not isinstance(parsed, dict):
        raise LLMOutputError("llm_invalid_tool_arguments")
    return parsed


def _retry_delay(response: httpx.Response) -> float:
    """Wait the provider asks for (seconds or HTTP-date); bounded against bad headers."""
    value = response.headers.get("retry-after", "").strip()
    try:
        delay = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return 0.0
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        delay = (when - datetime.now(UTC)).total_seconds()
    return min(max(delay, 0.0), 65.0) if math.isfinite(delay) else 0.0


class _RetryLater(TransientLLMError):
    def __init__(self, code: str, delay: float):
        super().__init__(code)
        self.delay = delay


def _provider_reason(response: httpx.Response) -> str:
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return "unreadable"
    return str(message)[:300]


class OpenAICompatibleProvider(LLMProvider):
    """Chat Completions and Embeddings over HTTP; works with OpenAI and compatible servers."""

    def __init__(self, client: httpx.AsyncClient, settings: Settings, *, name: str):
        self.client = client
        self.settings = settings
        self.name = name
        self.model = settings.llm_model
        self.embedding_model = settings.embedding_model

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = self.settings.llm_api_key.get_secret_value()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        backoff = wait_random_exponential(multiplier=self.settings.llm_retry_backoff_seconds, max=8)

        def wait(state: RetryCallState) -> float:
            # Only consulted before another attempt, so the final failure never sleeps.
            error = state.outcome.exception() if state.outcome else None
            return max(backoff(state), getattr(error, "delay", 0.0))

        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self.settings.llm_retry_attempts),
            wait=wait,
            retry=retry_if_exception_type(TransientLLMError),
            reraise=True,
        ):
            with attempt:
                try:
                    response = await self.client.post(
                        self.settings.llm_base_url + path,
                        json=payload,
                        headers=headers,
                        timeout=httpx.Timeout(
                            self.settings.llm_timeout_seconds,
                            connect=min(10.0, self.settings.llm_timeout_seconds),
                        ),
                    )
                except (httpx.TimeoutException, httpx.TransportError):
                    raise TransientLLMError("llm_unreachable") from None
                if response.status_code == 429:
                    raise _RetryLater("llm_rate_limited", _retry_delay(response))
                if response.status_code >= 500:
                    raise _RetryLater("llm_unavailable", _retry_delay(response))
                if response.status_code in {401, 403}:
                    raise LLMError("llm_unauthorized")
                if not response.is_success:
                    logger.warning(
                        "llm.rejected status=%s reason=%s",
                        response.status_code,
                        _provider_reason(response),
                        extra={"provider": self.name, "status_code": response.status_code},
                    )
                    raise LLMError("llm_request_rejected")
                try:
                    data = response.json()
                except ValueError:
                    raise LLMError("llm_invalid_response") from None
                if not isinstance(data, dict):
                    raise LLMError("llm_invalid_response")
                return data
        raise LLMError("llm_unavailable")

    def _apply_schema(self, payload: dict[str, Any], schema: type[BaseModel]) -> None:
        json_schema = strict_json_schema(schema)
        if self.settings.llm_structured_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
            payload["messages"].insert(
                0,
                {
                    "role": "system",
                    "content": (
                        "Respond with a single JSON object that conforms to this JSON Schema, "
                        f"and no other text: {json.dumps(json_schema)}"
                    ),
                },
            )
            return
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": re.sub(r"[^A-Za-z0-9_-]", "_", schema.__name__)[:64],
                "strict": True,
                "schema": json_schema,
            },
        }

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        response_schema: type[BaseModel] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatResponse:
        if not messages:
            raise LLMError("llm_empty_conversation")
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [_wire_message(message) for message in messages],
            self.settings.llm_token_limit_param: max_output_tokens
            or self.settings.llm_max_output_tokens,
        }
        if self.settings.llm_temperature is not None:
            payload["temperature"] = self.settings.llm_temperature
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ]
        if response_schema is not None:
            self._apply_schema(payload, response_schema)
        started = perf_counter()
        try:
            data = await self._post("/chat/completions", payload)
        except LLMError as error:
            logger.warning(
                "llm.failed",
                extra={"provider": self.name, "model": self.model, "error_code": error.code},
            )
            raise
        try:
            parsed = _ChatPayload.model_validate(data)
        except ValidationError:
            raise LLMError("llm_invalid_response") from None
        choice = parsed.choices[0]
        usage = _usage(parsed.usage)
        logger.info(
            "llm.completed",
            extra={
                "provider": self.name,
                "model": parsed.model or self.model,
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            },
        )
        return ChatResponse(
            content=choice.message.content,
            refusal=choice.message.refusal,
            finish_reason=choice.finish_reason,
            usage=usage,
            model=parsed.model or self.model,
            tool_calls=[
                ToolCall(
                    id=call.id,
                    name=call.function.name,
                    arguments=_tool_arguments(call.function.arguments),
                )
                for call in choice.message.tool_calls or []
            ],
        )

    async def embed(self, texts: list[str]) -> EmbeddingResponse:
        if not self.embedding_model:
            raise LLMError("llm_embedding_model_not_configured")
        if not texts or any(not text.strip() for text in texts):
            raise LLMError("llm_invalid_embedding_input")
        data = await self._post(
            "/embeddings",
            {"model": self.embedding_model, "input": texts, "encoding_format": "float"},
        )
        try:
            parsed = _EmbeddingPayload.model_validate(data)
        except ValidationError:
            raise LLMError("llm_invalid_response") from None
        ordered = sorted(parsed.data, key=lambda item: item.index)
        if len(ordered) != len(texts):
            raise LLMError("llm_invalid_response")
        return EmbeddingResponse(
            vectors=[item.embedding for item in ordered],
            usage=_usage(parsed.usage),
            model=parsed.model or self.embedding_model,
        )
