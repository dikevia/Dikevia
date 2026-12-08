"""Passage-level retrieval metric regressions; no network or data access."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from audit_passage_overlap import score_passages  # noqa: E402


def span(start, end, **overrides):
    return {"source_type": "LEGIFRANCE_LEGI", "source_id": "article-1",
            "version_id": "version-1", "text_sha256": "a" * 64,
            "start": start, "end": end, **overrides}


def test_overlapping_retrieval_cannot_inflate_recall():
    result = score_passages([span(10, 30), span(20, 40)],
                            [span(0, 25), span(20, 35), span(0, 25)])
    assert result["relevant_characters"] == 30
    assert result["retrieved_unique_characters"] == 35
    assert result["overlapping_characters"] == 25
    assert result["precision"] == pytest.approx(25 / 35)
    assert result["recall"] == pytest.approx(25 / 30)


@pytest.mark.parametrize("difference", [
    {"version_id": "version-2"}, {"source_id": "article-2"}, {"text_sha256": "b" * 64},
    {"source_type": "LEGIFRANCE_LODA"},
])
def test_other_version_or_identity_cannot_supply_relevant_characters(difference):
    result = score_passages([span(10, 30)], [span(10, 30, **difference)])
    assert result["precision"] == result["recall"] == 0


def test_unjudged_and_empty_retrieval_are_distinct():
    assert score_passages([], [span(0, 10)])["recall"] is None
    assert score_passages([span(0, 10)], [])["recall"] == 0


@pytest.mark.parametrize("bad", [span(-1, 3), span(4, 4), span(False, 3), span(0, 3, text_sha256="bad")])
def test_invalid_offsets_and_hashes_fail_closed(bad):
    with pytest.raises(ValueError):
        score_passages([bad], [])
