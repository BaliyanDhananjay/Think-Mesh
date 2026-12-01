import asyncio
import json
import os
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from pydantic import BaseModel, Field

from app.config import Settings
from app.llm.base import (
    ChatMessage,
    LLMError,
    LLMOutputError,
    LLMRefusalError,
    TokenUsage,
    ToolDefinition,
    estimate_cost,
)
from app.llm.factory import create_llm_provider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider, _retry_delay
from app.llm.schema import strict_json_schema

pytestmark = pytest.mark.anyio

USER = [ChatMessage(role="user", content="hello")]


@pytest.fixture(autouse=True)
def no_ambient_llm_configuration(monkeypatch):
    # A developer's real provider settings must not change what these tests assert.
    for name in [*os.environ, "EMBEDDING_MODEL"]:
        if name.startswith("LLM_") or name == "EMBEDDING_MODEL":
            monkeypatch.delenv(name, raising=False)


class Answer(BaseModel):
    title: str = Field(default="x", min_length=2)
    score: int = Field(ge=0, le=10)
    note: str | None = None


def settings(**overrides):
    values = {
        "llm_provider": "openai",
        "llm_api_key": "sk-test-secret",
        "llm_model": "test-model",
        "embedding_model": "test-embed",
        "llm_retry_backoff_seconds": 0,
    }
    return Settings(_env_file=None, **(values | overrides))


def completion(content=None, *, finish="stop", usage=None, **message):
    return {
        "model": "test-model",
        "choices": [
            {
                "finish_reason": finish,
                "message": {"role": "assistant", "content": content, **message},
            }
        ],
        "usage": usage or {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    }


def provider(handler, **overrides):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(client, settings(**overrides), name="openai")


async def test_request_format_auth_and_usage():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["Authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=completion("hi"))

    response = await provider(handler).chat(USER)
    body = seen["body"]
    assert seen["auth"] == "Bearer sk-test-secret"
    assert seen["url"] == "https://api.openai.com/v1/chat/completions"
    assert body["model"] == "test-model"
    assert body["max_completion_tokens"] == 4096
    assert "max_tokens" not in body and "temperature" not in body
    assert response.content == "hi"
    assert response.usage == TokenUsage(prompt_tokens=11, completion_tokens=7, total_tokens=18)


async def test_token_limit_parameter_and_temperature_are_configurable():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=completion("ok"))

    chat = provider(handler, llm_token_limit_param="max_tokens", llm_temperature=0.2)
    await chat.chat(USER, max_output_tokens=500)
    assert bodies[0]["max_tokens"] == 500
    assert bodies[0]["temperature"] == 0.2
    assert "max_completion_tokens" not in bodies[0]


async def test_structured_output_uses_strict_json_schema_and_validates():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=completion('{"title": "Ok", "score": 7, "note": null}'))

    result = await provider(handler).generate_structured(USER, Answer)
    fmt = bodies[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["name"] == "Answer"
    assert result.parsed == Answer(title="Ok", score=7)
    assert result.usage.total_tokens == 18


async def test_json_object_mode_embeds_the_schema_instruction():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=completion('{"title": "Ok", "score": 1}'))

    await provider(handler, llm_structured_mode="json_object").generate_structured(USER, Answer)
    assert bodies[0]["response_format"] == {"type": "json_object"}
    system = bodies[0]["messages"][0]
    assert (
        system["role"] == "system" and "JSON" in system["content"] and "score" in system["content"]
    )


async def test_fenced_json_is_accepted():
    handler = lambda request: httpx.Response(  # noqa: E731
        200, json=completion('```json\n{"title": "Ok", "score": 3}\n```')
    )
    assert (await provider(handler).generate_structured(USER, Answer)).parsed.score == 3


async def test_invalid_output_is_repaired_once_and_usage_accumulates():
    replies = iter(
        [completion('{"title": "Ok", "score": 99}'), completion('{"title": "Ok", "score": 5}')]
    )
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=next(replies))

    result = await provider(handler).generate_structured(USER, Answer)
    assert result.parsed.score == 5
    assert result.usage.total_tokens == 36
    feedback = bodies[1]["messages"][-1]["content"]
    assert "score" in feedback and "99" not in feedback


async def test_repair_is_bounded_and_then_fails():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=completion("not json"))

    with pytest.raises(LLMOutputError, match="llm_invalid_structured_output"):
        await provider(handler).generate_structured(USER, Answer, repair_attempts=1)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "reply,code",
    [
        (completion(None, refusal="I cannot help with that."), "llm_refusal"),
        (completion('{"title": "Ok"', finish="length"), "llm_output_truncated"),
        (completion(None, finish="content_filter"), "llm_content_filtered"),
    ],
)
async def test_refusal_truncation_and_filtering_are_not_retried_as_valid_output(reply, code):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=reply)

    with pytest.raises((LLMRefusalError, LLMOutputError), match=code):
        await provider(handler).generate_structured(USER, Answer)
    assert len(calls) == 1


async def test_tool_calling_round_trip():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json=completion(
                None,
                finish="tool_calls",
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "lookup", "arguments": '{"term": "gnn"}'},
                    }
                ],
            ),
        )

    tool = ToolDefinition(name="lookup", description="Look up", parameters={"type": "object"})
    response = await provider(handler).chat(USER, tools=[tool])
    assert bodies[0]["tools"][0]["function"]["name"] == "lookup"
    assert response.tool_calls[0].name == "lookup"
    assert response.tool_calls[0].arguments == {"term": "gnn"}


async def test_invalid_tool_arguments_are_rejected():
    reply = completion(
        None,
        tool_calls=[{"id": "c", "type": "function", "function": {"name": "t", "arguments": "{"}}],
    )
    with pytest.raises(LLMOutputError, match="llm_invalid_tool_arguments"):
        await provider(lambda request: httpx.Response(200, json=reply)).chat(USER)


async def test_transient_failures_retry_up_to_the_limit():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, text="secret-provider-debug-details")

    with pytest.raises(LLMError, match="^llm_unavailable$"):
        await provider(handler, llm_retry_attempts=3).chat(USER)
    assert len(calls) == 3


async def test_rate_limit_is_retried_then_succeeds():
    replies = iter([httpx.Response(429), httpx.Response(200, json=completion("ok"))])
    assert (await provider(lambda request: next(replies)).chat(USER)).content == "ok"


async def test_retry_after_is_honoured_before_the_next_attempt():
    replies = iter(
        [
            httpx.Response(429, headers={"Retry-After": "0.3"}),
            httpx.Response(200, json=completion("ok")),
        ]
    )
    started = time.perf_counter()
    assert (await provider(lambda request: next(replies)).chat(USER)).content == "ok"
    assert time.perf_counter() - started >= 0.3


async def test_the_final_rate_limited_attempt_does_not_wait():
    response = httpx.Response(429, headers={"Retry-After": "60"})
    async with asyncio.timeout(5):
        with pytest.raises(LLMError, match="llm_rate_limited"):
            await provider(lambda request: response, llm_retry_attempts=1).chat(USER)


@pytest.mark.parametrize(
    "header,expected",
    [("12", 12.0), ("-5", 0.0), ("999", 65.0), ("nan", 0.0), ("inf", 0.0), ("soon", 0.0)],
)
def test_retry_after_seconds_are_bounded(header, expected):
    assert _retry_delay(httpx.Response(429, headers={"Retry-After": header})) == expected


def test_retry_after_accepts_an_http_date():
    when = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    assert 25 < _retry_delay(httpx.Response(429, headers={"Retry-After": when})) <= 30


@pytest.mark.parametrize("status,code", [(401, "llm_unauthorized"), (400, "llm_request_rejected")])
async def test_client_errors_are_not_retried_and_do_not_leak_details(status, code):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(status, json={"error": {"message": "sk-test-secret leaked"}})

    with pytest.raises(LLMError) as error:
        await provider(handler).chat(USER)
    assert error.value.code == code
    assert "sk-test-secret" not in str(error.value)
    assert len(calls) == 1


async def test_timeout_is_a_transient_failure():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMError, match="llm_unreachable"):
        await provider(handler, llm_retry_attempts=2).chat(USER)


async def test_malformed_provider_response_is_rejected():
    with pytest.raises(LLMError, match="llm_invalid_response"):
        await provider(lambda request: httpx.Response(200, json={"choices": []})).chat(USER)


async def test_embeddings_are_ordered_and_counted():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "test-embed",
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0]},
                ],
                "usage": {"prompt_tokens": 4, "total_tokens": 4},
            },
        )

    result = await provider(handler).embed(["a", "b"])
    assert result.vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert result.usage.total_tokens == 4
    assert bodies[0]["model"] == "test-embed" and bodies[0]["encoding_format"] == "float"


async def test_embedding_input_and_model_are_validated_before_any_request():
    def handler(request):
        pytest.fail("no request expected")

    with pytest.raises(LLMError, match="llm_invalid_embedding_input"):
        await provider(handler).embed(["  "])
    with pytest.raises(LLMError, match="llm_embedding_model_not_configured"):
        await provider(handler, embedding_model="").embed(["text"])


def test_cost_is_estimated_only_when_rates_are_configured():
    usage = TokenUsage(prompt_tokens=1_000_000, completion_tokens=500_000, total_tokens=1_500_000)
    assert estimate_cost(usage, 2.0, 4.0) == pytest.approx(4.0)
    assert estimate_cost(usage, None, 4.0) is None


def test_factory_requires_explicit_configuration():
    client = httpx.AsyncClient()
    with pytest.raises(LLMError, match="llm_not_configured"):
        create_llm_provider(client, Settings(_env_file=None))
    with pytest.raises(LLMError, match="llm_model_not_configured"):
        create_llm_provider(client, Settings(_env_file=None, llm_provider="openai"))
    with pytest.raises(LLMError, match="llm_api_key_not_configured"):
        create_llm_provider(client, Settings(_env_file=None, llm_provider="openai", llm_model="m"))
    local = Settings(
        _env_file=None,
        llm_provider="openai_compatible",
        llm_model="m",
        llm_base_url="http://localhost:11434/v1/",
    )
    assert create_llm_provider(client, local).model == "m"
    assert local.llm_base_url == "http://localhost:11434/v1"


def test_api_key_is_never_in_settings_repr():
    assert "sk-test-secret" not in repr(settings())


def test_strict_schema_requires_every_field_and_forbids_extras():
    schema = strict_json_schema(Answer)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["title", "score", "note"]
    assert "default" not in schema["properties"]["title"]
    assert "minLength" not in schema["properties"]["title"]
    assert schema["properties"]["score"]["maximum"] == 10


def test_a_field_named_title_or_default_is_preserved():
    class Tricky(BaseModel):
        title: str
        default: str

    schema = strict_json_schema(Tricky)
    assert set(schema["properties"]) == {"title", "default"}
    assert schema["required"] == ["title", "default"]
