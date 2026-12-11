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


def _grounded_source(identifier, family, evidence_axes, **extra):
    return dict({
        "source_id": identifier, "document_kind": family,
        "source_type": "LEGIFRANCE_LEGI" if family == "CODE" else "LEGIFRANCE_LODA",
        "content_kind": "FULL_TEXT", "claim_eligible": True, "analysis_eligible": True,
        "research_axis_relevant": True, "citation_integrity": {"valid": True},
        "research_axis_matches": ["a"], "research_axis_evidence_matches": evidence_axes,
    }, **extra)


def test_grounded_complement_requires_passage_evidence_not_only_shared_theme():
    code = _grounded_source("code", "CODE", ["a"])
    wrong_decree = _grounded_source("wrong-decree", "DECREE", [])
    right_decree = _grounded_source("right-decree", "DECREE", ["a"])
    sources = [code, wrong_decree, right_decree]
    assert _bound_generation_sources(sources, ["a"], limit=2) == [code, wrong_decree]
    assert _bound_generation_sources(sources, ["a"], limit=2, request_grounded=True) == [code, right_decree]


def test_grounded_fillers_prefer_passage_evidence_within_same_family():
    code = _grounded_source("code", "CODE", ["a"])
    theme_only = _grounded_source("theme-only", "CODE", [])
    second_rule = _grounded_source("second-rule", "CODE", ["a"])
    third_rule = _grounded_source("third-rule", "CODE", ["a"])
    sources = [code, theme_only, second_rule, third_rule]
    assert _bound_generation_sources(sources, ["a"], limit=3) == [code, theme_only, second_rule]
    assert _bound_generation_sources(sources, ["a"], limit=3, request_grounded=True) == [code, second_rule, third_rule]


def test_grounded_defense_reserves_decision_with_passage_evidence():
    code = _grounded_source("code", "CODE", ["a"])
    decree = _grounded_source("decree", "DECREE", ["a"])
    passage = "Le juge examine les faits reprochés et la proportionnalité de la sanction."
    decision = _grounded_source(
        "CETATEXT000012345678", "ADMIN_CASELAW", ["a"],
        source_type="LEGIFRANCE_CETAT_FULL_TEXT", public_service_scope="FPT",
        temporal_status="DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
        full_text=passage, excerpt=passage,
    )
    theme_only = dict(decision, source_id="CETATEXT000012345679", research_axis_evidence_matches=[])
    sources = [code, theme_only, decree, decision]
    assert _bound_generation_sources(sources, ["a"], limit=3, reserve_defense_case_law=True) == [code, theme_only, decree]
    assert _bound_generation_sources(sources, ["a"], limit=3, reserve_defense_case_law=True, request_grounded=True) == [code, decree, decision]


def test_grounded_selection_keeps_fallback_when_no_passage_matches():
    sources = [_grounded_source(str(i), "CODE", []) for i in range(5)]
    assert _bound_generation_sources(sources, ["a"], limit=2, request_grounded=True) == sources[:2]


def test_grounded_selection_preserves_exact_source_and_transferred_facts():
    exact = _grounded_source("exact", "CODE", [])
    matched = _grounded_source("matched", "CODE", ["a"])
    personal = {"source_id": "facts", "claim_eligible": False,
                "reference_role": "PERSONAL_CONTEXT_ONLY", "transfer_status": "TRANSMITTED_FOR_THIS_REQUEST"}
    other = _grounded_source("other", "CODE", ["a"])
    sources = [other, exact, matched, personal]
    assert _bound_generation_sources(sources, ["a"], limit=3, exact_ids=frozenset({"exact"}),
                                     request_grounded=True) == [other, exact, personal]


def test_generation_classifies_each_candidate_at_most_once(monkeypatch):
    from collections import Counter
    from app import orchestrator

    original = orchestrator.classify_legal_source
    calls = Counter()

    def counted(source):
        calls[source["source_id"]] += 1
        return original(source)

    monkeypatch.setattr(orchestrator, "classify_legal_source", counted)
    def norm(identifier, family, axes, **extra):
        return {
            "source_id": identifier, "document_kind": family,
            "source_type": "LEGIFRANCE_LEGI", "content_kind": "FULL_TEXT",
            "claim_eligible": True, "analysis_eligible": True,
            "research_axis_relevant": True, "research_axis_matches": axes,
            "citation_integrity": {"valid": True}, **extra,
        }

    sources = [
        norm("code-a", "CODE", ["a"]),
        norm("code-b", "CODE", ["b"]),
        *[norm(f"extra-{i}", "CODE", ["a"]) for i in range(10)],
        norm("guide", "CODE", ["a"], source_type="INSTITUTIONAL_GUIDANCE",
             legal_assurance={"source_family": "DECREE"}),
        norm("decree", "DECREE", ["a"]),
    ]
    chosen = _bound_generation_sources(sources, ["a", "b"], limit=3)
    assert [source["source_id"] for source in chosen] == ["code-a", "code-b", "decree"]
    assert calls and max(calls.values()) == 1
    assert sources[-2]["legal_assurance"] == {"source_family": "DECREE"}


def test_generation_no_axes_reuses_classification_without_trusting_assurance(monkeypatch):
    from collections import Counter
    from app import orchestrator

    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", True)
    original = orchestrator.classify_legal_source
    calls = Counter()

    def counted(source):
        calls[source["source_id"]] += 1
        return original(source)

    monkeypatch.setattr(orchestrator, "classify_legal_source", counted)
    sources = [
        {"source_id": str(i), "document_kind": "CODE", "source_type": "LEGIFRANCE_LEGI",
         "claim_eligible": True, "research_axis_relevant": True,
         "content_kind": "FULL_TEXT", "citation_integrity": {"valid": True}}
        for i in range(12)
    ]
    decree = {**sources[0], "source_id": "decree", "document_kind": "DECREE"}
    chosen = _bound_generation_sources([*sources, decree], [], limit=6)
    assert decree in chosen
    assert len(chosen) == 6
    assert calls and max(calls.values()) == 1
