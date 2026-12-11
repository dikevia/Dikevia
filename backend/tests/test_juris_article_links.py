from app import orchestrator as juris


def test_discipline_planning_is_opt_in(monkeypatch):
    question = "Ma mairie veut me rétrograder sans m'avoir convoqué, quels sont mes droits ?"
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", False)
    baseline = juris._build_targeted_cgfp_article_queries(question)
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
    assert "article L532-5" not in baseline
    assert juris._build_targeted_cgfp_article_queries(question)[:2] == ["article L532-5", "article L533-1"]
    assert juris._build_targeted_cgfp_article_queries(question, "FPH") == []


def test_link_expansion_is_bounded_and_excludes_private_or_cross_code(monkeypatch):
    prefix = "Code général de la fonction publique — article "
    monkeypatch.setattr(juris, "_source_relevant_for_target", lambda *args: True)
    monkeypatch.setattr(juris, "is_verified_stored_normative_version", lambda row: row.get("verified"))
    source = dict(title=prefix+"L532-5", verified=True,
                  excerpt="Article L532-5. Article L. 533-1. Article R123-2. Article L111-1.")
    def search(rows):
        return juris._linked_cgfp_queries([rows], ["garanties"], "FPT", [])
    assert search([source, source]) == [prefix+"L533-1", prefix+"R123-2"]
    assert search([{**source, "raw_metadata": {"private_test_only": True}}, {**source, "verified": False}]) == []
    assert search([{**source, "excerpt": "Article L123-1 du code des relations entre le public et l'administration."}]) == []


def test_short_source_handles_distinguish_context_and_never_resolve_unknown_claim():
    from app.ai_provider import _document_wire_aliases, _restore_document_ids

    ids = ["CORPUS_VERSION_example", "PREUVE_1", "guide"]
    enc, dec = _document_wire_aliases(ids, citable_ids={ids[0]})
    assert enc[ids[0]] == "PREUVE_1_X"
    assert enc["guide"].startswith("CONTEXTE_")
    claims = [{"source_id": key} for key in [enc[ids[0]], ids[0], "PREUVE_899"]]
    _restore_document_ids({"claims": claims}, "claims", dec)
    assert [claim["source_id"] for claim in claims] == [ids[0], None, "PREUVE_899"]


def test_intent_driven_discovery_preserves_original_queries_and_axes(monkeypatch):
    question = "Ma mairie a-t-elle le droit de me rétrograder sans conseil de discipline ?"
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", False)
    baseline_queries, baseline_axes = juris._build_versant_fallback_research(question, "FPT")
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
    queries, axes = juris._build_versant_fallback_research(question, "FPT")
    assert queries[:len(baseline_queries)] == baseline_queries
    assert len(queries) == len(baseline_queries) + 1
    assert "garanties procédure" in queries[-1]
    assert axes == baseline_axes


def test_intent_driven_discovery_recognizes_defense_without_mandating_coverage(monkeypatch):
    question = "Comment me défendre contre cette sanction disciplinaire ?"
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", False)
    original_queries, original_axes = juris._build_versant_fallback_research(question, "FPT")
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
    queries, axes = juris._build_versant_fallback_research(question, "FPT")
    assert queries[:len(original_queries)] == original_queries
    assert len(queries) == len(original_queries) + 1
    assert "voies de recours" in queries[-1]
    assert axes == original_axes


def test_intent_driven_discovery_preserves_simple_definition_and_other_versants(monkeypatch):
    for question, versant in [
        ("C'est quoi la NBI ?", "FPT"),
        ("La direction peut-elle refuser mes congés annuels ?", "FPH"),
        ("La direction peut-elle refuser mes congés annuels ?", "FPE"),
    ]:
        monkeypatch.setattr(juris.settings, "juris_article_links_enabled", False)
        baseline = juris._build_versant_fallback_research(question, versant)
        monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
        assert juris._build_versant_fallback_research(question, versant) == baseline


def test_intent_driven_discovery_does_not_displace_existing_searches(monkeypatch):
    original = [f"query {i}" for i in range(5)]
    monkeypatch.setattr(juris, "build_official_search_queries", lambda question, **kwargs: original)
    monkeypatch.setattr(juris, "build_official_research_axes", lambda question, **kwargs: ["existing axis"])
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
    assert juris._build_versant_fallback_research(
        "Mon employeur a-t-il le droit de me sanctionner ?", "FPT"
    ) == (original, ["existing axis"])


def test_decision_guidance_is_targeted_and_preserves_evidence_requirements():
    from app.ai_provider import _decision_reasoning_guidance

    assert _decision_reasoning_guidance({}) == ""
    assert _decision_reasoning_guidance({"aspects_demandes": ["DEFINITION"]}) == ""
    for facet in ("DROIT_OU_OBLIGATION", "RECOURS"):
        guidance = _decision_reasoning_guidance({"aspects_demandes": [facet]})
        assert "faits encore inconnus" in guidance
        assert "prémisses séparément" in guidance
        assert "conclusion utile si les preuves le permettent" in guidance
        assert "sans ajouter de fait ni de citation" in guidance
        assert "autres propositions valides" in guidance


def test_advisory_completeness_detects_missing_recourse_and_delay():
    claims = [{"text": "La rétrogradation est une sanction disciplinaire du troisième groupe.",
               "quote": "recours gracieux dans un délai de deux mois",
               "source_title": "Tribunal administratif"}]
    original = [dict(claim) for claim in claims]
    assert juris._unconfirmed_answer_facets(["DROIT_OU_OBLIGATION", "RECOURS", "DELAI"], claims) == ["RECOURS", "DELAI"]
    assert claims == original


def test_advisory_completeness_recognizes_supported_claim_text_only():
    claims = [
        {"text": "Un recours gracieux peut être adressé à l'autorité compétente."},
        {"text": "Le délai court à compter de la notification et dure deux mois."},
    ]
    assert juris._unconfirmed_answer_facets(["RECOURS", "DELAI", "DEMARCHE"], claims) == []


def test_advisory_completeness_does_not_infer_legality_from_keywords():
    assert juris._unconfirmed_answer_facets(["DROIT_OU_OBLIGATION", "DEFINITION"], []) == []
    assert juris._unconfirmed_answer_facets(["PREUVE", "PREUVE"], [{"text": "La règle générale est applicable."}]) == ["PREUVE"]


def test_link_expansion_mixed_codes_requires_explicit_cgfp_attribution(monkeypatch):
    prefix = "Code général de la fonction publique — article "
    monkeypatch.setattr(juris, "_source_relevant_for_target", lambda *args: True)
    monkeypatch.setattr(juris, "is_verified_stored_normative_version", lambda row: row.get("verified"))
    for excerpt, expected in [
        ("Article L. 533-1 du code général de la fonction publique et article L123-1 du code du travail.", ["L533-1"]),
        ("Article L123-1 et article L533-1 du code du travail.", []),
        ("Article R822-1 du code général de la fonction publique. Article L123-1 du code du travail.", ["R822-1"]),
        ("Article L123-1 du code du travail. Article L533-1.", []),
    ]:
        source = dict(title=prefix+"L532-5", verified=True, excerpt=excerpt)
        assert juris._linked_cgfp_queries([[source]], ["garanties"], "FPT", []) == [
            prefix+article for article in expected
        ]


def test_advisory_completeness_excludes_structured_condition():
    condition = "vous avez déposé un recours gracieux depuis deux mois"
    claims = [{"condition": condition,
               "text": f"Si {condition}, la décision reste applicable."}]
    original = [dict(claim) for claim in claims]
    assert juris._unconfirmed_answer_facets(["RECOURS", "DELAI", "DEMARCHE"], claims) == ["RECOURS", "DELAI", "DEMARCHE"]
    assert claims == original


def test_advisory_completeness_retains_actual_conditional_conclusion():
    condition = "vous avez reçu une décision"
    claims = [{"condition": condition,
               "text": f"Si {condition}, un recours gracieux peut être adressé à l'autorité compétente."}]
    assert juris._unconfirmed_answer_facets(["RECOURS", "DEMARCHE", "DELAI"], claims) == ["DELAI"]


def test_advisory_completeness_does_not_strip_unmatched_prefix():
    claims = [{"condition": "vous êtes titulaire",
               "text": "Un recours gracieux peut être adressé à l'autorité compétente."}]
    assert juris._unconfirmed_answer_facets(["RECOURS", "DEMARCHE"], claims) == []


def test_semantic_disciplinary_discovery_keeps_exact_leads_for_rephrased_question(monkeypatch):
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
    expected = ["article L532-5", "article L533-1", "article L532-4"]
    for question in (
        "Quelles sont les sanctions disciplinaires applicables aux fonctionnaires territoriaux titulaires ?",
        "Dans la fonction publique territoriale, quelles sont les conditions permettant de contester une sanction disciplinaire ? Distingue les vices de procédure, les erreurs de droit, la matérialité des faits et la disproportion de la sanction. Cite les textes applicables.",
    ):
        assert juris._cgfp_discovery_leads(question, "FPT", semantic_plan_active=True) == expected
        assert juris._cgfp_discovery_leads(question, "FPH", semantic_plan_active=True) == []
        assert juris._build_code_research_queries(
            ["analyse de la question"] * 2, expected, max_queries=8,
        ) == ["analyse de la question", *expected]
    assert juris._cgfp_discovery_leads("C'est quoi la NBI ?", "FPT", semantic_plan_active=True) == []
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", False)
    assert juris._cgfp_discovery_leads("Je conteste une sanction disciplinaire.", "FPT", semantic_plan_active=True) == []
