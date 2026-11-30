import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

_GROUP = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")
_KEY = re.compile(r"S\d+")
_URL = re.compile(r"https?://[^\s)>\]\"']+")
_BIBLIOGRAPHY_HEADING = re.compile(r"^#+\s*(references|bibliography|sources)\b", re.IGNORECASE)
_ENTRY = re.compile(r"^\W*\[S\d+\]")
_MIN_CLAIM_CHARS = 80


class ReportScores(BaseModel):
    """Objective integrity measures for one finished report. None of them judges prose quality."""

    citation_markers: int
    unknown_citation_keys: list[str]
    unknown_urls: list[str]
    evidence_passages: int
    passages_missing_from_source: list[str]
    cited_paragraph_ratio: float
    distinct_domains: int
    assessment_counts: dict[str, int]
    failures: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def _comparable(url: str) -> str:
    return url.rstrip(".,;:/").lower()


def cited_keys(markdown: str) -> list[str]:
    return [key for group in _GROUP.findall(markdown) for key in _KEY.findall(group)]


def _claim_paragraphs(markdown: str) -> list[str]:
    paragraphs: list[str] = []
    in_bibliography = False
    for block in re.split(r"\n\s*\n", markdown):
        text = block.strip()
        if not text:
            continue
        if text.startswith("#"):
            in_bibliography = bool(_BIBLIOGRAPHY_HEADING.match(text))
            continue
        if in_bibliography or _ENTRY.match(text) or len(text) < _MIN_CLAIM_CHARS:
            continue
        paragraphs.append(text)
    return paragraphs


def score_report(
    report: Mapping[str, Any],
    sources: Sequence[Mapping[str, Any]],
    evidence: Sequence[Mapping[str, Any]],
) -> ReportScores:
    """Score a saved report against the sources and passages stored for it.

    `report` carries `content_markdown` and `citations` (`citation_key`, `source_id`);
    `sources` need
    `id`, `url` and `extracted_content`; `evidence` needs `source_id`, `evidence_key`,
    `supporting_passage` and `extraction_metadata`.
    """
    markdown = str(report.get("content_markdown", ""))
    stored_ids = {source["id"] for source in sources}
    known = {
        item["citation_key"]
        for item in report.get("citations", [])
        if item["source_id"] in stored_ids
    }
    markers = cited_keys(markdown)
    unknown_keys = sorted({key for key in markers if key not in known}, key=lambda k: int(k[1:]))

    allowed_urls = set()
    for source in sources:
        resolved = (source.get("provenance") or {}).get("resolved_url")
        allowed_urls.update(_comparable(url) for url in (source["url"], resolved) if url)
    unknown_urls = sorted(
        {
            found.rstrip(".,;:!?")
            for found in _URL.findall(markdown)
            if _comparable(found.rstrip(".,;:!?")) not in allowed_urls
        }
    )

    text_by_id = {
        source["id"]: _squash(source.get("extracted_content") or "") for source in sources
    }
    missing = [
        item["evidence_key"]
        for item in evidence
        if _squash(item["supporting_passage"]) not in text_by_id.get(item["source_id"], "")
    ]

    paragraphs = _claim_paragraphs(markdown)
    cited = sum(1 for paragraph in paragraphs if _GROUP.search(paragraph))
    statuses = Counter(
        assessment["status"]
        for item in evidence
        for assessment in (item.get("extraction_metadata") or {}).get("assessments", [])
    )
    domains = {urlsplit(source["url"]).hostname for source in sources if source["url"]}

    failures: list[str] = []
    if not markers:
        failures.append("report_has_no_citations")
    if unknown_keys:
        failures.append("report_cites_unknown_sources")
    if unknown_urls:
        failures.append("report_contains_unstored_urls")
    if not evidence:
        failures.append("no_stored_evidence")
    if missing:
        failures.append("evidence_not_verbatim_in_source")

    return ReportScores(
        citation_markers=len(markers),
        unknown_citation_keys=unknown_keys,
        unknown_urls=unknown_urls,
        evidence_passages=len(evidence),
        passages_missing_from_source=missing,
        cited_paragraph_ratio=round(cited / len(paragraphs), 3) if paragraphs else 0.0,
        distinct_domains=len(domains - {None}),
        assessment_counts=dict(statuses),
        failures=failures,
    )
