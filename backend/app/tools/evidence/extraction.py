import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.agents.prompting import GUARD, untrusted_block
from app.config import Settings
from app.llm.base import (
    ChatMessage,
    LLMOutputError,
    LLMProvider,
    LLMRefusalError,
    TokenUsage,
)
from app.schemas.evidence import Evidence, ExtractionOutput
from app.schemas.sources import CollectedSource

# Eight short passages fit well inside this; it stops a runaway generation from stalling a stage.
EXTRACTION_MAX_OUTPUT_TOKENS = 2500

EXTRACTION_SYSTEM = (
    "You extract evidence from one source document chunk for a research project. For each "
    "important fact, statistic, method, result, definition, or limitation that is relevant to "
    "the research objective, copy the supporting passage EXACTLY as written (character for "
    "character: no edits, no ellipses, no paraphrase). Write `claim` as one neutral sentence "
    "stating only what the passage says, adding nothing. If the chunk has nothing relevant, "
    "return an empty list. Never invent text that is not in the chunk."
)


@dataclass
class ExtractionResult:
    evidence: list[Evidence] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)
    rejected_passages: int = 0
    warnings: list[str] = field(default_factory=list)


def locate_passage(text: str, passage: str) -> tuple[int, int] | None:
    """Find a quoted passage in the source, tolerating only whitespace differences."""
    needle = passage.strip()
    if not needle:
        return None
    index = text.find(needle)
    if index >= 0:
        return index, index + len(needle)
    words = needle.split()
    if len(words) < 3:
        return None
    match = re.search(r"\s+".join(re.escape(word) for word in words), text)
    return (match.start(), match.end()) if match else None


def _chunks(text: str, size: int, overlap: int, limit: int) -> list[str]:
    if len(text) <= size:
        return [text]
    # A start whose whole chunk already sits inside the previous overlap adds nothing.
    starts = [s for s in range(0, len(text), size - overlap) if s == 0 or s + overlap < len(text)]
    if len(starts) > limit:
        last = len(starts) - 1
        starts = (
            [starts[round(i * last / (limit - 1))] for i in range(limit)]
            if limit > 1
            else starts[:1]
        )
    return [text[start : start + size] for start in dict.fromkeys(starts)]


def _page_number(offset: int, source: CollectedSource) -> int | None:
    if not source.pages:
        return None
    joined = "\n\n".join(page.text for page in source.pages)
    position = offset + len(joined) - len(joined.lstrip())
    cursor = 0
    for page in source.pages:
        end = cursor + len(page.text)
        if position < end + 2:
            return page.page_number
        cursor = end + 2
    return None


class EvidenceExtractor:
    """Turns retrieved documents into evidence whose passages are verbatim source text."""

    def __init__(self, provider: LLMProvider, settings: Settings):
        self.provider = provider
        self.settings = settings

    async def extract(
        self, sources: Sequence[CollectedSource], objective: str, *, first_index: int = 1
    ) -> ExtractionResult:
        result = ExtractionResult()
        counter = first_index
        for source in sources:
            text = source.extracted_content
            if source.retrieval_status != "retrieved" or not text:
                continue
            seen: set[int] = set()
            added = 0
            for chunk in _chunks(
                text,
                self.settings.evidence_chunk_chars,
                200,
                self.settings.evidence_max_chunks_per_source,
            ):
                if added >= self.settings.evidence_max_items_per_source:
                    break
                output = await self._extract_chunk(source, objective, chunk, result)
                for item in output.items if output else []:
                    span = locate_passage(text, item.passage)
                    if span is None:
                        result.rejected_passages += 1
                        continue
                    if span[0] in seen or added >= self.settings.evidence_max_items_per_source:
                        continue
                    seen.add(span[0])
                    added += 1
                    heading = item.section_heading
                    result.evidence.append(
                        Evidence(
                            id=f"E{counter}",
                            source_id=source.id,
                            claim_text=item.claim,
                            supporting_passage=text[span[0] : span[1]],
                            section_heading=(
                                heading[:200]
                                if heading and heading.lower() in text.lower()
                                else None
                            ),
                            page_number=_page_number(span[0], source),
                            char_start=span[0],
                            char_end=span[1],
                            evidence_type=item.evidence_type,
                        )
                    )
                    counter += 1
        return result

    async def _extract_chunk(
        self, source: CollectedSource, objective: str, chunk: str, result: ExtractionResult
    ) -> ExtractionOutput | None:
        messages = [
            ChatMessage(role="system", content=f"{EXTRACTION_SYSTEM}\n\n{GUARD}"),
            ChatMessage(
                role="user",
                content=(
                    f"Research objective: {objective}\n\n"
                    f"{untrusted_block(f'source {source.id}', chunk)}"
                ),
            ),
        ]
        try:
            async with asyncio.timeout(self.settings.agent_timeout_seconds):
                structured = await self.provider.generate_structured(
                    messages, ExtractionOutput, max_output_tokens=EXTRACTION_MAX_OUTPUT_TOKENS
                )
        except TimeoutError:
            result.warnings.append(f"{source.id}: extraction timed out for one chunk")
            return None
        except (LLMOutputError, LLMRefusalError) as error:
            result.warnings.append(f"{source.id}: {error.code}")
            return None
        result.usage = result.usage + structured.usage
        return structured.parsed
