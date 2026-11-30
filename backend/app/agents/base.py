import asyncio
import logging
from dataclasses import dataclass, field
from time import perf_counter

from pydantic import BaseModel

from app.agents.prompting import GUARD
from app.config import Settings
from app.llm.base import (
    ChatMessage,
    LLMOutputError,
    LLMProvider,
    StructuredResult,
    TokenUsage,
    estimate_cost,
)

logger = logging.getLogger(__name__)


class AgentError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class AgentTimeoutError(AgentError):
    pass


class AgentOutputError(AgentError):
    pass


@dataclass
class AgentResult[T]:
    output: T
    agent: str
    usage: TokenUsage
    duration_ms: int
    model: str
    estimated_cost_usd: float | None = None
    warnings: list[str] = field(default_factory=list)


class BaseAgent:
    """Shared plumbing: timeouts, injection guard, usage and cost accounting, logging."""

    name: str

    def __init__(self, provider: LLMProvider, settings: Settings):
        self.provider = provider
        self.settings = settings

    async def _generate[T: BaseModel](
        self,
        system: str,
        user: str,
        schema: type[T],
        *,
        feedback: list[ChatMessage] | None = None,
    ) -> StructuredResult[T]:
        messages = [
            ChatMessage(role="system", content=f"{system}\n\n{GUARD}"),
            ChatMessage(role="user", content=user),
            *(feedback or []),
        ]
        try:
            async with asyncio.timeout(self.settings.agent_timeout_seconds):
                return await self.provider.generate_structured(messages, schema)
        except TimeoutError:
            raise AgentTimeoutError("agent_timeout") from None
        except LLMOutputError as error:
            raise AgentOutputError(error.code) from None

    def _result[T](
        self,
        output: T,
        usage: TokenUsage,
        started: float,
        warnings: list[str] | None = None,
    ) -> AgentResult[T]:
        duration_ms = round((perf_counter() - started) * 1000)
        cost = estimate_cost(
            usage,
            self.settings.llm_input_cost_per_million,
            self.settings.llm_output_cost_per_million,
        )
        logger.info(
            "agent.completed",
            extra={
                "agent": self.name,
                "model": self.provider.model,
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "duration_ms": duration_ms,
            },
        )
        return AgentResult(
            output=output,
            agent=self.name,
            usage=usage,
            duration_ms=duration_ms,
            model=self.provider.model,
            estimated_cost_usd=cost,
            warnings=warnings or [],
        )
