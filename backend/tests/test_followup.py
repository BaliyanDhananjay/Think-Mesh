from uuid import uuid4

from app.services.followup import Candidate, PassageCitation, find_passages


def candidate(passage: str, claim: str = "") -> Candidate:
    return Candidate(
        PassageCitation(
            source_id=uuid4(), evidence_id=uuid4(), source_title="Test source", passage=passage
        ),
        claim,
    )


def test_follows_context_to_rank_original_passages_and_deduplicates_quotes():
    first = candidate("Memory measurements for merge sort were consistent.")
    second = candidate("Memory measurements for counting sort depended on the integer range.")
    result = find_passages(
        "What were the memory measurements?",
        [first, second, second],
        "How does counting sort work?",
    )
    assert result == [second.citation, first.citation]


def test_does_not_use_model_claim_text_or_history_as_evidence():
    unrelated = candidate(
        "Merge sort divides the input into smaller arrays.", "Cosmic radiation doses"
    )
    assert find_passages("What are cosmic radiation doses?", [unrelated], "merge sort") == []
    assert find_passages("What about it?", [unrelated], "merge sort") == []
