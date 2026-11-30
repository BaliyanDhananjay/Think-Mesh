import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel

WORDS = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)
STOP_WORDS = frozenset(
    "a an and are as at be been but by can could did do does for from had has have how i in "
    "is it its me of on or our please report research should tell than that the their them "
    "there these they this those to us was we were what when where which who why will with "
    "would you your more about say said show mean explain evidence sources".split()
)


class PassageCitation(BaseModel):
    source_id: UUID
    evidence_id: UUID
    source_title: str | None
    passage: str


@dataclass(frozen=True)
class Candidate:
    citation: PassageCitation
    claim: str


def keywords(text: str) -> set[str]:
    return {word for word in WORDS.findall(text.casefold()) if word not in STOP_WORDS}


def find_passages(
    question: str,
    candidates: Sequence[Candidate],
    previous_question: str = "",
) -> list[PassageCitation]:
    requested = keywords(question)
    context = keywords(previous_question) - requested
    if not requested:
        return []
    minimum_matches = min(3, max(1, (len(requested) + 1) // 2))
    scored: list[tuple[int, int, int, PassageCitation]] = []
    for candidate in candidates:
        words = keywords(candidate.citation.passage)
        matches = len(requested & words)
        if matches >= minimum_matches:
            scored.append(
                (
                    matches,
                    len(context & words),
                    len(requested & keywords(candidate.claim)),
                    candidate.citation,
                )
            )
    scored.sort(key=lambda result: result[:3], reverse=True)
    passages: list[PassageCitation] = []
    seen: set[str] = set()
    for _, _, _, citation in scored:
        normalized = " ".join(citation.passage.split()).casefold()
        if normalized not in seen:
            seen.add(normalized)
            passages.append(citation)
        if len(passages) == 3:
            break
    return passages
