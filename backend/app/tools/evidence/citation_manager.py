import re
from collections import defaultdict
from collections.abc import Iterable, Sequence

from pydantic import BaseModel

from app.schemas.evidence import Evidence
from app.schemas.sources import CollectedSource

_SEPARATOR = r"\s*(?:[,;&\-–—]|and)\s*"
_GROUP = re.compile(rf"\[\s*(S\d+(?:{_SEPARATOR}S\d+)*)\s*\]")
_KEY = re.compile(r"S(\d+)(?:\s*[\-–—]\s*S(\d+))?")
_URL = re.compile(r"https?://[^\s)>\]\"']+")
MAX_RANGE = 50


class Citation(BaseModel):
    key: str
    source_id: str
    url: str
    title: str | None = None
    author: str | None = None
    publication_date: str | None = None
    publisher: str | None = None


def _key_order(key: str) -> int:
    return int(key[1:])


def _comparable(url: str) -> str:
    return re.sub(r"^https?://", "", url.rstrip(".,;:/").lower())


def _group_keys(group: str) -> list[str]:
    keys = []
    for start, end in _KEY.findall(group):
        first = int(start)
        last = int(end) if end else first
        if 0 <= last - first <= MAX_RANGE:
            keys.extend(f"S{number}" for number in range(first, last + 1))
        else:
            keys += [f"S{first}", f"S{last}"]
    return keys


class CitationManager:
    """Maps stable citation keys to stored sources. Only sources with evidence are citable."""

    def __init__(self, sources: Sequence[CollectedSource], evidence: Sequence[Evidence]):
        with_evidence = {item.source_id for item in evidence}
        unique = {source.id: source for source in sources if source.id in with_evidence}
        self._sources = list(unique.values())
        self._by_key = {f"S{index}": source for index, source in enumerate(self._sources, 1)}
        self._key_by_source = {source.id: key for key, source in self._by_key.items()}
        self._evidence: dict[str, list[Evidence]] = defaultdict(list)
        self._key_by_evidence: dict[str, str] = {}
        for item in evidence:
            if item.source_id in self._key_by_source:
                self._evidence[self._key_by_source[item.source_id]].append(item)
                self._key_by_evidence[item.id] = self._key_by_source[item.source_id]
        self._urls = {
            _comparable(url)
            for source in self._sources
            for url in (source.url, source.resolved_url)
            if url
        }

    @property
    def keys(self) -> list[str]:
        return list(self._by_key)

    def key_for_source(self, source_id: str) -> str | None:
        return self._key_by_source.get(source_id)

    def key_for_evidence(self, evidence_id: str) -> str | None:
        return self._key_by_evidence.get(evidence_id)

    def source_id_for(self, key: str) -> str | None:
        source = self._by_key.get(key)
        return source.id if source else None

    def citation(self, key: str) -> Citation | None:
        source = self._by_key.get(key)
        if source is None:
            return None
        return Citation(
            key=key,
            source_id=source.id,
            url=source.resolved_url or source.url,
            title=source.title,
            author=source.author,
            publication_date=source.publication_date,
            publisher=source.publisher,
        )

    def evidence_for(self, key: str) -> list[Evidence]:
        return list(self._evidence.get(key, []))

    def cited_keys(self, text: str) -> list[str]:
        found: list[str] = []
        for group in _GROUP.findall(text):
            for key in _group_keys(group):
                if key not in found:
                    found.append(key)
        return found

    def unknown_keys(self, text: str) -> list[str]:
        return [key for key in self.cited_keys(text) if key not in self._by_key]

    def unknown_urls(self, text: str) -> list[str]:
        """URLs in generated text that are not the URL of any stored source."""
        unknown = []
        for found in _URL.findall(text):
            url = found.rstrip(".,;:!?")
            if _comparable(url) not in self._urls and url not in unknown:
                unknown.append(url)
        return unknown

    def bibliography(self, keys: Iterable[str]) -> str:
        entries = []
        for key in sorted(set(keys) & set(self._by_key), key=_key_order):
            citation = self.citation(key)
            assert citation is not None
            parts = [
                part
                for part in (
                    citation.author,
                    citation.title or "Untitled source",
                    citation.publisher,
                    citation.publication_date,
                )
                if part
            ]
            entries.append(f"- **[{key}]** {'. '.join(parts)}. <{citation.url}>")
        return "\n".join(entries) if entries else "No sources were cited."
