"""Opt-in coverage regression tests; synthetic public text only."""
from app import orchestrator
from app.legal_coverage import follow_requested_points, point_facets, requested_search_leads


def test_compound_request_preserves_three_explicit_dimensions():
    question = ("Je suis fonctionnaire territorial. Mon employeur envisage une sanction. "
                "Quels sont mes droits, les obligations de mon administration et "
                "les moyens dont je dispose pour contester cette sanction ?")
    prior = ["Garanties de la procédure disciplinaire"]
    axes = follow_requested_points(prior, question, ["RECOURS"], None,
                                  request_grounded=True, preserve_explicit_dimensions=True)
    assert [point_facets(point, request_grounded=True) for point in axes[:3]] == [
        ["DROITS_EXPLICITES"], ["OBLIGATIONS_EXPLICITES"], ["RECOURS"],
    ]
    assert prior[0] in axes
    assert len(set(requested_search_leads(axes[:3]))) == 3
    assert all("sanction" in point for point in axes[:3])


def test_explicit_dimensions_are_topic_independent_and_not_from_background():
    axes = follow_requested_points([], "Contexte : mes droits et les obligations.\n"
                                   "Question : Quel délai de renouvellement ?", ["DELAI"], None,
                                   request_grounded=True, preserve_explicit_dimensions=True)
    assert len(axes) == 1
    assert point_facets(axes[0], request_grounded=True) == ["DELAI"]
    axes = follow_requested_points([], "Quels sont mes droits et les obligations de l'employeur "
                                   "en matière de congé annuel ?", [], None,
                                   request_grounded=True, preserve_explicit_dimensions=True)
    assert [point_facets(point, request_grounded=True) for point in axes] == [
        ["DROITS_EXPLICITES"], ["OBLIGATIONS_EXPLICITES"],
    ]


def test_explicit_dimensions_are_opt_in():
    axes = follow_requested_points([], "Quels sont mes droits, les obligations de mon employeur "
                                   "et les moyens de contester cette décision ?", ["RECOURS"], None,
                                   request_grounded=True)
    assert len(axes) == 1
    assert point_facets(axes[0], request_grounded=True) == ["RECOURS"]


def test_expert_appointment_is_not_a_remedy(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", True)
    assert orchestrator._unconfirmed_answer_facets(
        ["RECOURS"], [{"text": "Le président peut faire appel à un expert certifié."}]) == ["RECOURS"]
    assert not orchestrator._unconfirmed_answer_facets(
        ["RECOURS"], [{"text": "L'agent peut former un recours contentieux."}])


def test_roles_require_different_positive_text_signals(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", True)
    facets = ["DROITS_EXPLICITES", "OBLIGATIONS_EXPLICITES"]
    assert orchestrator._unconfirmed_answer_facets(
        facets, [{"text": "L'agent a droit à la consultation de son dossier."}]) == ["OBLIGATIONS_EXPLICITES"]
    assert orchestrator._unconfirmed_answer_facets(
        facets, [{"text": "L'administration doit informer l'agent."}]) == ["DROITS_EXPLICITES"]


def test_local_card_requires_evidence_in_displayed_excerpt(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", True)
    axis = "Recours demandé — Comment contester une sanction disciplinaire ?"
    base = {
        "source_type": "LOCAL_DOCUMENT", "founder_approved_text": True,
        "reference_role": "FACTUAL_CONTEXT_ONLY", "claim_eligible": False,
        "analysis_eligible": False, "research_axis_relevant": True,
        "research_axis_matches": [axis],
        "citation_integrity": {"valid": True, "verification_scope":
                               "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND"},
    }
    wrong = {**base, "source_id": "wrong", "excerpt":
             "La formation spécialisée peut faire appel à un expert en matière de santé."}
    right = {**base, "source_id": "right", "excerpt":
             "Une sanction disciplinaire peut être contestée par un recours contentieux."}
    # Isolate the actual displayed-passage admission from lexical stemming.
    monkeypatch.setattr(orchestrator, "_passage_supports_research_point",
                        lambda point, passage: "recours contentieux" in passage)
    assert [card["source_id"] for card in orchestrator._approved_local_documentary_cards(
        [wrong, right])] == ["right"]
    assert not orchestrator._approved_local_documentary_cards(
        [{**right, "semantic_relevance": "IRRELEVANT"}])
    assert not orchestrator._approved_local_documentary_cards(
        [{**right, "excerpt": "x" * 400 + right["excerpt"]}])
    assert not orchestrator._approved_local_documentary_cards(
        [{**right, "citation_integrity": {"valid": False}}])


def test_normative_priority_only_with_real_uncovered_passage(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", True)
    axes = ["Axe de droits", "Axe de recours"]
    base = {"claim_eligible": True, "research_axis_relevant": True,
            "analysis_eligible": True, "citation_integrity": {"valid": True}}
    decision = {**base, "source_id": "decision", "family": "ADMIN_CASELAW",
                "research_axis_evidence_matches": axes}
    norm = {**base, "source_id": "norm", "family": "LAW",
            "research_axis_evidence_matches": axes[:1]}
    unrelated = {**base, "source_id": "unrelated", "family": "LAW",
                 "research_axis_evidence_matches": []}
    monkeypatch.setattr(orchestrator, "classify_legal_source",
                        lambda source: {"source_family": source["family"]})
    selected = orchestrator._bound_generation_sources(
        [unrelated, decision, norm], axes, limit=1, passage_priorities=True)
    assert [s["source_id"] for s in selected] == ["norm"]
    selected = orchestrator._bound_generation_sources(
        [unrelated, decision, norm], axes, limit=2, passage_priorities=True)
    assert {s["source_id"] for s in selected} == {"norm", "decision"}
    selected = orchestrator._bound_generation_sources(
        [decision, {**norm, "claim_eligible": False}], axes, limit=1, passage_priorities=True)
    assert [s["source_id"] for s in selected] == ["decision"]


def test_semantic_recovery_uses_passage_backed_coverage_not_topic_match():
    sources = [
        {"research_axis_matches": ["A", "B"], "research_axis_evidence_matches": ["A"]},
        {"research_axis_matches": ["B"], "research_axis_evidence_matches": []},
        {"research_axis_matches": ["C"]},
    ]
    assert orchestrator._statutory_discovery_coverage(sources) == {"A", "B", "C"}
    assert orchestrator._statutory_discovery_coverage(sources, passage_backed=True) == {"A"}
    assert not {"A", "B"}.issubset(orchestrator._statutory_discovery_coverage(
        sources, passage_backed=True))


def test_early_cross_encoder_cannot_override_explicit_mechanism_exclusion(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", True)
    monkeypatch.setattr(orchestrator, "is_annual_leave_report_question", lambda question: True)
    monkeypatch.setattr(orchestrator, "added_duties_compensation_axes", lambda question: [])
    source = {"official_number": "2004-878", "title": "Décret relatif au compte épargne-temps",
              "cross_encoder_guard_protected": True}
    assert orchestrator._semantic_hard_topic_exclusion("Report de congés annuels", source)
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", False)
    assert not orchestrator._semantic_hard_topic_exclusion("Report de congés annuels", source)
