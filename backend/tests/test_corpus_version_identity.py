"""Regression tests for exact legal version identity across retrieval passes."""
from uuid import UUID

import pytest

from app.legal_corpus import interleave_legal_corpus_results


@pytest.mark.parametrize("coverage", [False, True])
@pytest.mark.parametrize("identifier_type", [str, UUID])
def test_distinct_versions_and_mixed_representation(coverage, identifier_type):
    v1 = UUID("11111111-1111-4111-8111-111111111111")
    v2 = UUID("22222222-2222-4222-8222-222222222222")
    a = {"source_id": "LEGITEXT1", "version_id": str(v1) if identifier_type is str else v1,
         "document_kind": "CODE", "points": frozenset({"old"})}
    b = {**a, "version_id": str(v2) if identifier_type is str else v2,
         "points": frozenset({"new"})}
    duplicate = {**a, "version_id": str(v1)}
    result = interleave_legal_corpus_results(
        [[a, b], [duplicate]], limit=12,
        passage_points=(lambda item: item["points"]) if coverage else None,
    )
    assert result == [a, b]


@pytest.mark.parametrize("coverage", [False, True])
def test_better_passage_same_uuid(coverage):
    v = UUID("11111111-1111-4111-8111-111111111111")
    a = {"source_id": "LEGITEXT1", "version_id": v,
         "document_kind": "CODE", "points": frozenset()}
    better = {**a, "version_id": str(v), "points": frozenset({"rule"})}
    b = {"source_id": "LEGITEXT2", "version_id": "other",
         "document_kind": "ADMIN_CASELAW", "points": frozenset({"case"})}
    result = interleave_legal_corpus_results(
        [[a, b], [better]], limit=2,
        passage_points=(lambda item: item["points"]) if coverage else None,
    )
    assert result == ([better, b] if coverage else [a, b])


@pytest.mark.parametrize("coverage", [False, True])
def test_fallback_identity_is_consistent(coverage):
    a = {"source_id": "A", "version_id": None,
         "document_kind": "CODE", "points": frozenset({"a"})}
    b = {"source_id": "A", "version_id": 42,
         "document_kind": "CODE", "points": frozenset({"b", "c"})}
    c = {"source_id": "B", "document_kind": "DECREE", "points": frozenset({"d"})}
    result = interleave_legal_corpus_results(
        [[a, c], [b]], limit=3,
        passage_points=(lambda item: item["points"]) if coverage else None,
    )
    assert result == ([b, c] if coverage else [a, c])
