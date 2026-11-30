import asyncio
import json
from typing import Any

from pydantic import BaseModel

from app.config import Settings
from app.llm.base import (
    ChatMessage,
    ChatResponse,
    EmbeddingResponse,
    LLMProvider,
    TokenUsage,
    ToolDefinition,
)
from app.schemas.evidence import Evidence
from app.schemas.reports import CLAIM_SECTIONS, SECTION_ORDER
from app.schemas.sources import CollectedSource

USAGE = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)

TEXT_ONE = (
    "Graph neural networks represent molecules as graphs of atoms and bonds. "
    "They predict molecular properties with high accuracy on benchmark datasets. "
    "However, they require large labelled datasets and are expensive to train."
)
TEXT_TWO = "Message passing lets each atom aggregate information from its bonded neighbours."


class ScriptedProvider(LLMProvider):
    """Returns queued replies: dict/model/str become JSON content; exceptions are raised."""

    name = "scripted"
    model = "test-model"
    embedding_model = "test-embed"

    def __init__(self, *replies: Any):
        self.replies = list(replies)
        self.calls: list[list[ChatMessage]] = []

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        response_schema: type[BaseModel] | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatResponse:
        self.calls.append(list(messages))
        reply = self.replies.pop(0)
        if callable(reply):
            reply = await reply()
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, ChatResponse):
            return reply
        if isinstance(reply, BaseModel):
            reply = reply.model_dump_json()
        elif not isinstance(reply, str):
            reply = json.dumps(reply)
        return ChatResponse(content=reply, usage=USAGE, model=self.model, finish_reason="stop")

    async def embed(self, texts: list[str]) -> EmbeddingResponse:
        return EmbeddingResponse(vectors=[[0.0] for _ in texts])

    @property
    def system_text(self) -> str:
        return "\n".join(c[0].content or "" for c in self.calls)

    @property
    def user_text(self) -> str:
        return "\n".join(m.content or "" for c in self.calls for m in c if m.role == "user")


async def hang() -> None:
    await asyncio.sleep(30)


def settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,
        llm_provider="openai",
        llm_api_key="k",
        llm_model="test-model",
        agent_timeout_seconds=1,
        **overrides,
    )


def make_source(source_id: str, text: str, **overrides: Any) -> CollectedSource:
    values: dict[str, Any] = {
        "provider": "crossref",
        "url": f"https://example.org/{source_id}",
        "source_type": "academic",
        "id": source_id,
        "retrieval_status": "retrieved",
        "extracted_content": text,
        "title": f"Title {source_id}",
    }
    return CollectedSource(**(values | overrides))


def make_evidence(evidence_id: str, source_id: str, passage: str, **overrides: Any) -> Evidence:
    values: dict[str, Any] = {
        "id": evidence_id,
        "source_id": source_id,
        "claim_text": f"Claim for {evidence_id}",
        "supporting_passage": passage,
        "evidence_type": "fact",
    }
    return Evidence(**(values | overrides))


def standard_sources() -> list[CollectedSource]:
    return [
        make_source(
            "Sa1",
            TEXT_ONE,
            author="Ada Lovelace",
            publication_date="2024",
            publisher="Example Press",
        ),
        make_source("Sb2", TEXT_TWO, author=None, publication_date=None),
    ]


def standard_evidence() -> list[Evidence]:
    return [
        make_evidence("E1", "Sa1", TEXT_ONE.split(". ")[0] + "."),
        make_evidence(
            "E2", "Sa1", "They require large labelled datasets and are expensive to train."
        ),
        make_evidence("E3", "Sb2", TEXT_TWO),
    ]


def plan_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "research_objective": "Investigate how graph neural networks are used in drug discovery.",
        "main_topic": "Graph neural networks",
        "research_questions": ["What are the applications?", "What are the limitations?"],
        "research_dimensions": ["applications", "limitations"],
        "subtasks": [
            {
                "id": "T1",
                "description": "Applications of GNNs",
                "search_queries": [
                    "graph neural networks drug discovery",
                    "gnn molecular property prediction",
                    "gnn virtual screening",
                ],
                "priority": 2,
            },
            {
                "id": "T2",
                "description": "Limitations",
                "search_queries": ["graph neural network limitations drug discovery"],
                "priority": 1,
            },
        ],
        "expected_sources": ["academic", "web"],
        "expected_evidence": ["benchmark results"],
        "research_depth": "deep",
        "completion_criteria": ["Applications and limitations are covered"],
    }
    return payload | overrides


def draft_payload(**section_bodies: str) -> dict[str, Any]:
    bodies = {
        name: f"Section text about {name.lower()} with enough words to count"
        + (" [S1]." if name in CLAIM_SECTIONS else ".")
        for name in SECTION_ORDER
    }
    bodies["Detailed Findings"] = "GNNs represent molecules as graphs [S1]."
    bodies |= section_bodies
    return {
        "title": "Graph Neural Networks in Drug Discovery",
        "abstract": "This report summarises sourced evidence about graph neural networks [S1].",
        "sections": [{"heading": name, "body_markdown": bodies[name]} for name in SECTION_ORDER],
    }
