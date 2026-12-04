from app.orchestrator import _bound_generation_sources, _indexed_research_queries


def test_cmo_pay_question_prioritizes_the_treatment_article():
    question = "Qui me rémunère pendant un congé de maladie ordinaire ?"
    queries = _indexed_research_queries(question, "FPT", [question])
    assert queries[0].endswith("article L822-3")
    assert queries[1].endswith("article L822-2")
    assert question in queries
    assert _indexed_research_queries(question, "FPH", [question]) == [question]


def test_bounded_generation_reserves_one_public_pedagogical_guide():
    normative = [
        {"source_id": f"law-{i}", "claim_eligible": True, "research_axis_matches": ["axis"]}
        for i in range(15)
    ]
    guide = {
        "source_id": "guide",
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY",
        "claim_eligible": False,
        "research_axis_relevant": True,
        "citation_integrity": {"valid": True},
        "legal_assurance": {"usable_for_interpretation": True},
    }
    private = {**guide, "source_id": "private", "private_test_only": True}
    irrelevant = {**guide, "source_id": "irrelevant", "research_axis_relevant": False}
    selected = _bound_generation_sources(normative + [private, irrelevant, guide], ["axis"], limit=4)
    assert guide in selected
    assert private not in selected and irrelevant not in selected
    assert sum(s["claim_eligible"] for s in selected) == 3
    assert len(selected) == 4


def test_tight_budget_does_not_replace_mandatory_axis_evidence_with_guide():
    first = {"source_id": "a", "claim_eligible": True, "research_axis_matches": ["a"]}
    second = {"source_id": "b", "claim_eligible": True, "research_axis_matches": ["b"]}
    guide = {"source_id": "guide", "claim_eligible": False, "reference_role": "NON_NORMATIVE_CONTEXT_ONLY"}
    assert _bound_generation_sources([first, second, guide], ["a", "b"], limit=2) == [first, second]


def test_generation_prefers_admissible_multi_axis_source_in_tight_budget():
    sources = [
        {"source_id": "first", "claim_eligible": True, "research_axis_matches": ["a"]},
        {"source_id": "second", "claim_eligible": True, "research_axis_matches": ["b"]},
        {"source_id": "context", "claim_eligible": False, "research_axis_matches": ["a", "b", "c"]},
        {"source_id": "combined", "claim_eligible": True, "research_axis_matches": ["a", "c"]},
    ]
    chosen = _bound_generation_sources(sources, ["a", "b", "c"], limit=2)
    assert [source["source_id"] for source in chosen] == ["second", "combined"]
