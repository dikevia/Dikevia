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



def _variant(version, name, *points):
    return {"version_id": version, "source_id": str(version), "document_kind": "CODE",
            "excerpt": name, "points": frozenset(points)}


def _variant_points(item):
    return item["points"]


def test_marginal_swap_after_fill_preserves_citations_and_covers_missing_axis():
    a1 = _variant("A", "A1", "rule")
    a2 = _variant("A", "A2", "recourse")
    b1 = _variant("B", "B1", "rule")
    batches = [[a1, b1], [a2]]
    assert interleave_legal_corpus_results(batches, limit=2, passage_points=_variant_points) == [a1, b1]
    assert interleave_legal_corpus_results(
        batches, limit=2, passage_points=_variant_points, optimize_variants=True,
    ) == [a2, b1]


def test_marginal_swap_considers_late_smaller_variant_and_preserves_input():
    v = UUID("11111111-1111-4111-8111-111111111111")
    a1 = _variant(v, "A1", "rule", "condition")
    a2 = _variant(str(v), "A2", "rule", "condition")
    a3 = _variant(str(v), "A3", "recourse")
    b1 = _variant("B", "B1", "rule", "condition")
    batches = [[a1, b1], [a2], [a3]]
    before = [[dict(item) for item in batch] for batch in batches]
    actual = interleave_legal_corpus_results(
        batches, limit=2, passage_points=_variant_points, optimize_variants=True,
    )
    assert actual == [a3, b1]
    assert actual[0] is a3 and actual[1] is b1
    assert batches == before


def test_marginal_swap_does_not_replace_at_equal_coverage_or_shrink_budget():
    a1 = _variant("A", "A1", "rule")
    a2 = _variant("A", "A2", "recourse")
    b1 = _variant("B", "B1", "independent")
    c1 = _variant("C", "C1")
    batches = [[a1, b1, c1], [a2]]
    assert interleave_legal_corpus_results(
        batches, limit=3, passage_points=_variant_points, optimize_variants=True,
    ) == [a1, b1, c1]


@pytest.mark.parametrize("with_points", [False, True])
def test_marginal_swap_preserves_fallback_without_coverage(with_points):
    batches = [[_variant("A", "A1"), _variant("B", "B1")], [_variant("A", "A2")]]
    kwargs = {"passage_points": _variant_points} if with_points else {}
    assert interleave_legal_corpus_results(batches, optimize_variants=True, **kwargs) == (
        interleave_legal_corpus_results(batches, **kwargs)
    )


def test_marginal_swap_paired_synthetic_nonregression():
    from random import Random

    rng = Random(476516)
    for _ in range(250):
        batches = [
            [_variant(str(rng.randrange(8)), f"{i}:{j}",
                      *(str(k) for k in range(6) if rng.random() < 0.25))
             for j in range(rng.randrange(1, 10))]
            for i in range(4)
        ]
        limit = rng.randrange(1, 9)
        baseline = interleave_legal_corpus_results(batches, limit=limit, passage_points=_variant_points)
        actual = interleave_legal_corpus_results(
            batches, limit=limit, passage_points=_variant_points, optimize_variants=True,
        )
        assert [x["version_id"] for x in actual] == [x["version_id"] for x in baseline]
        assert len(actual) <= limit
        assert len({x["version_id"] for x in actual}) == len(actual)
        assert len(set().union(*(x["points"] for x in actual))) >= len(
            set().union(*(x["points"] for x in baseline))
        )
        assert all(any(x is y for batch in batches for y in batch) for x in actual)
