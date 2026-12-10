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
    wrong_scope = {**guide, "source_id": "wrong-scope", "analysis_eligible": False}
    selected = _bound_generation_sources(normative + [private, irrelevant, wrong_scope, guide], ["axis"], limit=4)
    assert guide in selected
    assert private not in selected and irrelevant not in selected and wrong_scope not in selected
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



def test_optional_framework_reserves_distinct_evidence_without_displacing_required():
    from app.legal_coverage import framework_aspects
    aspects = framework_aspects(
        "Quelles sont les règles du temps partiel dans la fonction publique territoriale ?",
        public_service="FPT", question_intent="GENERAL_INFORMATION",
    )
    def source(identifier, passage, **extra):
        return dict({
            "source_id": identifier, "source_type": "LEGIFRANCE_LODA",
            "claim_eligible": True, "citation_integrity": {"valid": True},
            "excerpt": passage, "research_axis_matches": [],
        }, **extra)
    authorisation = source("a", "Temps partiel sur autorisation.", research_axis_matches=["required"])
    redundant = [source(str(i), "Temps partiel sur autorisation.") for i in range(10)]
    right = source("droit", "Le temps partiel est accordé de plein droit.")
    procedure = source("recours", "Le refus doit être précédé d'un entretien.")
    invalid = source("invalid", "Temps partiel de droit.", claim_eligible=False)
    all_sources = [authorisation, *redundant, invalid, right, procedure]
    result = _bound_generation_sources(all_sources, ["required"], limit=3, coverage_aspects=aspects)
    assert [s["source_id"] for s in result] == ["a", "droit", "recours"]
    assert _bound_generation_sources(all_sources, ["required"], limit=1, coverage_aspects=aspects) == [authorisation]
    assert _bound_generation_sources([authorisation, *redundant], ["required"], limit=2, coverage_aspects=aspects)[0] == authorisation


def test_generation_reserves_complementary_implementing_norm_for_same_axis():
    def norm(identifier, family, axis="temps partiel", **extra):
        return dict({
            "source_id": identifier, "document_kind": family,
            "source_type": "LEGIFRANCE_LEGI", "content_kind": "FULL_TEXT",
            "claim_eligible": True, "analysis_eligible": True,
            "research_axis_relevant": True, "research_axis_matches": [axis],
            "citation_integrity": {"valid": True},
        }, **extra)

    code = [norm(f"code-{i}", "CODE") for i in range(13)]
    invalid = norm("invalid", "DECREE", claim_eligible=False)
    unrelated = norm("unrelated", "DECREE", axis="discipline")
    private = norm("private", "DECREE", private_test_only=True)
    no_citation = norm("no-citation", "DECREE", citation_integrity={"valid": False})
    decree = norm("decree", "DECREE")
    selected = _bound_generation_sources(
        code + [invalid, unrelated, private, no_citation, decree],
        ["temps partiel"], limit=3,
    )
    assert [s["source_id"] for s in selected] == ["code-0", "code-1", "decree"]


def test_generation_preserves_mandatory_axes_before_complementary_family():
    first = {"source_id": "code", "document_kind": "CODE", "claim_eligible": True,
             "research_axis_matches": ["a"], "citation_integrity": {"valid": True}}
    second = {**first, "source_id": "second", "research_axis_matches": ["b"]}
    decree = {**first, "source_id": "decree", "document_kind": "DECREE"}
    assert _bound_generation_sources([first, second, decree], ["a", "b"], limit=2) == [first, second]


def test_generation_prefers_relevant_norm_to_case_law_at_equal_axis_coverage():
    def source(identifier, family, axes, **extra):
        return dict({
            "source_id": identifier, "document_kind": family,
            "source_type": "LEGIFRANCE_LEGI" if family == "CODE" else "LEGIFRANCE_CETAT_FULL_TEXT",
            "content_kind": "FULL_TEXT", "claim_eligible": True, "analysis_eligible": True,
            "research_axis_relevant": True, "citation_integrity": {"valid": True},
            "research_axis_matches": axes,
        }, **extra)
    decision = source("decision", "ADMIN_CASELAW", ["a"])
    invalid = source("invalid", "CODE", ["a"], claim_eligible=False)
    unrelated = source("unrelated", "CODE", ["b"])
    article = source("article", "CODE", ["a"])
    assert _bound_generation_sources(
        [decision, invalid, unrelated, article], ["a"], limit=1,
    ) == [article]


def test_multi_axis_case_law_retains_matching_norm_when_budget_permits():
    decision = {
        "source_id": "decision", "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
        "document_kind": "ADMIN_CASELAW", "content_kind": "FULL_TEXT",
        "claim_eligible": True, "analysis_eligible": True, "research_axis_relevant": True,
        "citation_integrity": {"valid": True}, "research_axis_matches": ["a", "b"],
    }
    duplicate = {**decision, "source_id": "second-decision"}
    article = {**decision, "source_id": "article", "source_type": "LEGIFRANCE_LEGI",
               "document_kind": "CODE", "research_axis_matches": ["a"]}
    sources = [decision, duplicate, article]
    assert _bound_generation_sources(sources, ["a", "b"], limit=1) == [decision]
    assert _bound_generation_sources(sources, ["a", "b"], limit=2) == [decision, article]
