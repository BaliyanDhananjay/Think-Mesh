import pytest
from pydantic import BaseModel

from app.llm.schema import strict_json_schema
from app.schemas.agents import AnalysisResult, ReviewJudgement, VerificationOutput
from app.schemas.evidence import ExtractionOutput
from app.schemas.reports import ReportDraft
from app.schemas.research import ResearchPlan
from app.tools.evidence.citation_manager import CitationManager
from tests.fakes import make_evidence, make_source, standard_evidence, standard_sources

UNSUPPORTED = {"allOf", "not", "if", "then", "else", "dependentRequired", "dependentSchemas"}


def walk(node, path="root"):
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, f"{path}[{index}]")


@pytest.mark.parametrize(
    "model",
    [
        ResearchPlan,
        ExtractionOutput,
        AnalysisResult,
        VerificationOutput,
        ReportDraft,
        ReviewJudgement,
    ],
)
def test_every_agent_output_schema_is_valid_for_strict_structured_outputs(model: type[BaseModel]):
    schema = strict_json_schema(model)
    assert schema["type"] == "object" and "anyOf" not in schema
    for path, node in walk(schema):
        assert not UNSUPPORTED & set(node), (
            f"{model.__name__} uses an unsupported keyword at {path}"
        )
        if "properties" in node:
            assert node["additionalProperties"] is False, path
            assert node["required"] == list(node["properties"]), path
        assert not (node.get("type") == "object" and "properties" not in node), path


def manager():
    return CitationManager(standard_sources(), standard_evidence())


def test_keys_are_stable_sequential_and_only_for_sources_with_evidence():
    unused = make_source("Sz9", "text no evidence")
    citations = CitationManager([*standard_sources(), unused], standard_evidence())
    assert citations.keys == ["S1", "S2"]
    assert citations.key_for_source("Sa1") == "S1"
    assert citations.key_for_source("Sz9") is None
    assert citations.key_for_evidence("E3") == "S2"
    assert [e.id for e in citations.evidence_for("S1")] == ["E1", "E2"]
    assert CitationManager(standard_sources(), standard_evidence()).keys == citations.keys


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Claim [S1].", ["S1"]),
        ("Claim [S1, S2] and [S2].", ["S1", "S2"]),
        ("Claim [S1][S2].", ["S1", "S2"]),
        ("Claim [S1; S2].", ["S1", "S2"]),
        ("[S2](https://example.org/Sb2)", ["S2"]),
        ("Claim [S1-S3] and [S5–S4].", ["S1", "S2", "S3", "S5", "S4"]),
        ("Claim [ S2 ] and [S1, S9 ] and [S7 and S8].", ["S2", "S1", "S9", "S7", "S8"]),
        ("Claim [S1-S900].", ["S1", "S900"]),
        ("Plain S1 or (S2) or [S] or [S1x] or [1]", []),
    ],
)
def test_citation_keys_are_extracted_only_from_bracket_groups(text, expected):
    assert manager().cited_keys(text) == expected


def test_unknown_keys_and_urls_are_detected():
    citations = manager()
    assert citations.unknown_keys("Real [S1] and invented [S7, S2].") == ["S7"]
    assert citations.unknown_urls("See https://example.org/Sa1 and https://evil.example/x.") == [
        "https://evil.example/x"
    ]
    assert citations.unknown_urls("Source <https://EXAMPLE.org/Sa1/>.") == []
    assert citations.unknown_urls("Source http://example.org/Sa1.") == []
    assert citations.unknown_keys("Range [S1–S3] and [ S9 ].") == ["S3", "S9"]


def test_bibliography_never_fabricates_missing_metadata():
    entries = manager().bibliography(["S2", "S1"]).splitlines()
    assert entries[0].startswith("- **[S1]** Ada Lovelace. Title Sa1. Example Press. 2024.")
    assert "<https://example.org/Sa1>" in entries[0]
    assert entries[1] == "- **[S2]** Title Sb2. <https://example.org/Sb2>"


def test_bibliography_ignores_unknown_keys_and_handles_no_citations():
    citations = manager()
    assert citations.bibliography(["S9"]) == "No sources were cited."
    assert citations.bibliography([]) == "No sources were cited."


def test_citation_links_to_url_and_relevant_evidence():
    citations = CitationManager(
        [make_source("Sa1", "text", resolved_url="https://final.example.org/a")],
        [make_evidence("E1", "Sa1", "passage")],
    )
    citation = citations.citation("S1")
    assert citation.url == "https://final.example.org/a"
    assert citations.evidence_for("S1")[0].supporting_passage == "passage"
    assert citations.citation("S2") is None
    assert citations.unknown_urls("https://final.example.org/a") == []
