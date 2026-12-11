import pytest

from app.fpt_scope import classify_public_service_scope, is_ihts_relevant_source


def test_territorial_scope_is_eligible():
    result = classify_public_service_scope({
        "title": "Décret relatif aux agents de la fonction publique territoriale",
        "full_text": "Les collectivités territoriales et leurs établissements publics.",
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True


def test_hospital_and_state_scopes_are_excluded():
    hospital = classify_public_service_scope({
        "title": "Dispositions relatives à la fonction publique hospitalière",
        "full_text": "Les établissements publics de santé.",
    })
    state = classify_public_service_scope({
        "title": "Agents de la fonction publique de l'État",
        "full_text": "Les fonctionnaires de l'État.",
    })
    assert hospital["scope"] == "FPH" and hospital["analysis_eligible"] is False
    assert state["scope"] == "FPE" and state["analysis_eligible"] is False


def test_general_public_service_scope_needs_multiple_markers():
    eligible = classify_public_service_scope({
        "title": "Droits et obligations des fonctionnaires",
        "full_text": "Le code général de la fonction publique prévoit les garanties des agents publics.",
    })
    ambiguous = classify_public_service_scope({
        "title": "Modalités d'application d'une mesure",
        "full_text": "Dispositions diverses.",
    })
    assert eligible["scope"] == "GENERAL_PUBLIC_SERVICE"
    assert eligible["analysis_eligible"] is True
    assert eligible["claim_eligible"] is False
    assert ambiguous["scope"] == "OUT_OF_SCOPE_OR_UNCONFIRMED"
    assert ambiguous["analysis_eligible"] is False


def test_ihts_reference_decree_is_eligible():
    result = classify_public_service_scope({
        "title": "Décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires",
        "full_text": "Indemnités horaires pour travaux supplémentaires (IHTS).",
    })
    assert result["scope"] == "FPT_REFERENCE"
    assert result["analysis_eligible"] is True
    assert "délibération locale" in result["evidence"][0].lower()


def test_ihts_filter_rejects_unrelated_hour_credits():
    question = "On ne me paie pas mes heures supplémentaires"
    unrelated = [
        {"title": "CGFP R422-96", "article": "R422-96", "excerpt": "Crédit d'heures supplémentaires pour prévenir une inaptitude."},
        {"title": "CGFP L422-15", "article": "L422-15", "excerpt": "Crédit d'heures supplémentaires pour évolution professionnelle."},
        {"title": "CGFP R214-33", "article": "R214-33", "excerpt": "Crédits d'heures syndicales et compensation financière."},
    ]
    assert all(not is_ihts_relevant_source(question, item) for item in unrelated)


def test_ihts_filter_keeps_specific_regime_sources():
    question = "On ne me paie pas mes heures supplémentaires"
    relevant = [
        {"title": "Décret n° 2002-60", "excerpt": "Indemnités horaires pour travaux supplémentaires (IHTS)."},
        {"title": "Décret n° 91-875", "excerpt": "Indemnités horaires pour travaux supplémentaires."},
        {"title": "Décret n° 2001-623", "excerpt": "Organisation du temps de travail et renvoi au décret n° 2002-60."},
    ]
    assert all(is_ihts_relevant_source(question, item) for item in relevant)


def test_other_topics_are_not_filtered_by_ihts_guard():
    assert is_ihts_relevant_source(
        "Mon chef me menace",
        {"title": "CGFP L134-5", "full_text": "Protection fonctionnelle."},
    )

@pytest.mark.asyncio
async def test_nonexistent_article_abstains_before_any_gemini_call(monkeypatch):
    from app import orchestrator as orchestrator_module
    from app.config import settings
    from app.orchestrator import LegalOrchestrator
    from app.schemas import AskRequest

    async def no_token_refresh():
        return None

    async def no_code_results(query, requested_date, code_name=None):
        assert "L999-999" in query
        return []

    async def no_regulatory_results(query, requested_date, limit=3):
        return []

    async def no_case_results(query, requested_date):
        return []

    async def forbidden_gemini_call(**kwargs):
        raise AssertionError("Gemini ne doit jamais être appelé sans source officielle exploitable.")

    monkeypatch.setattr(settings, "cgfp_enabled", False)
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client-id")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-client-secret")
    monkeypatch.setattr(orchestrator_module.legifrance, "_get_token", no_token_refresh)
    monkeypatch.setattr(orchestrator_module.legifrance, "search_code_articles", no_code_results)
    monkeypatch.setattr(orchestrator_module.legifrance, "search_regulatory_texts", no_regulatory_results)
    monkeypatch.setattr(orchestrator_module.case_law_connector, "search", no_case_results)
    monkeypatch.setattr(orchestrator_module, "analyze_question", forbidden_gemini_call)

    response = await LegalOrchestrator().ask(
        AskRequest(employer="NATIONAL", question="Que prévoit l'article L999-999 ?"),
        organization_id="00000000-0000-0000-0000-000000000001",
        conn=None,
    )

    assert response.verification_status == "NON_VERIFIE"
    assert "Aucune conclusion juridique n'est formulée" in response.answer
    assert "L999-999" in response.answer
    assert "Aucune conclusion juridique n'est formulée" in response.answer
    assert response.sources == []
    assert any("Référence exacte L999-999" in item for item in response.missing_information)


@pytest.mark.asyncio
async def test_hierarchical_report_asks_clarification_before_gemini_or_retrieval(monkeypatch):
    from app import orchestrator as orchestrator_module
    from app.orchestrator import LegalOrchestrator
    from app.schemas import AskRequest

    async def forbidden_gemini_call(**kwargs):
        raise AssertionError("Gemini ne doit pas être appelé avant la clarification.")

    monkeypatch.setattr(orchestrator_module, "plan_legal_research", forbidden_gemini_call)

    response = await LegalOrchestrator().ask(
        AskRequest(
            employer="NATIONAL",
            question="Mon chef m as fait un rapport, puis-je le contester ?",
        ),
        organization_id="00000000-0000-0000-0000-000000000001",
        conn=None,
    )

    expected = (
        "Pour vous répondre correctement, savez-vous si ce rapport est simplement "
        "un document interne, s'il a été versé à votre dossier individuel, ou s'il "
        "s'inscrit dans une enquête administrative ou une procédure disciplinaire ?"
    )
    assert response.verification_status == "NON_VERIFIE"
    assert response.answer == expected
    assert response.clarification_question == expected
    assert response.sources == []
    assert response.ai_usage_events == []


@pytest.mark.asyncio
async def test_chat_request_deadline_returns_explicit_non_verified_response(monkeypatch):
    from app import orchestrator as orchestrator_module
    from app.orchestrator import LegalOrchestrator
    from app.schemas import AskRequest

    async def slow_pipeline(self, request, organization_id, **kwargs):
        await orchestrator_module.asyncio.sleep(0.05)

    monkeypatch.setattr(
        orchestrator_module, "CHAT_REQUEST_DEADLINE_SECONDS", 0.001,
    )
    monkeypatch.setattr(LegalOrchestrator, "_ask_with_deadline", slow_pipeline)

    response = await LegalOrchestrator().ask(
        AskRequest(employer="NATIONAL", question="C'est quoi la NBI ?"),
        organization_id="00000000-0000-0000-0000-000000000001",
    )

    assert response.verification_status == "NON_VERIFIE"
    assert response.sources == []
    assert "dépassé le délai maximal" in response.answer
    assert response.deadline_exceeded is True
    assert "aucune conclusion juridique" in response.answer.lower()
    assert response.missing_information



@pytest.mark.asyncio
async def test_chat_deadline_preserves_documentary_axes_without_verified_conclusion(monkeypatch):
    from app import orchestrator as orchestrator_module
    from app.orchestrator import LegalOrchestrator
    from app.schemas import AskRequest

    async def slow_pipeline(self, request, organization_id, **kwargs):
        kwargs["partial_axes"].extend(["Conditions statutaires", "Voies de recours"])
        await orchestrator_module.asyncio.sleep(0.1)

    monkeypatch.setattr(orchestrator_module, "CHAT_REQUEST_DEADLINE_SECONDS", 0.01)
    monkeypatch.setattr(LegalOrchestrator, "_ask_with_deadline", slow_pipeline)
    response = await LegalOrchestrator().ask(
        AskRequest(employer="NATIONAL", question="Quels sont mes droits ?"),
        organization_id="00000000-0000-0000-0000-000000000001",
    )
    assert response.verification_status == "NON_VERIFIE"
    assert "Conditions statutaires" in response.answer
    assert "Voies de recours" in response.answer
    assert "aucune conclusion juridique" in response.answer.lower()
    assert response.sources == []



def test_municipal_employment_case_law_is_in_scope():
    result = classify_public_service_scope({
        "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
        "title": "Décision concernant un agent de la commune de Valmont",
        "full_text": "La commune de Valmont a pris une mesure disciplinaire concernant cet agent.",
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True


def test_municipal_non_employment_case_law_is_not_admitted_by_locality_alone():
    result = classify_public_service_scope({
        "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
        "title": "Permis de construire délivré par la commune de Valmont",
        "full_text": "Le maire a refusé le permis de construire.",
    })
    assert result["analysis_eligible"] is False


def test_irrelevant_ihts_search_hits_are_hidden_from_user_facing_sources():
    from app.orchestrator import filter_irrelevant_sources_for_display

    sources = [
        {"title": "Décret IHTS", "ihts_relevant": True},
        {"title": "Crédit d'heures CPF", "ihts_relevant": False},
        {"title": "Délibération locale", "source_type": "LOCAL_DOCUMENT"},
    ]
    visible = filter_irrelevant_sources_for_display(sources)
    assert [item["title"] for item in visible] == ["Décret IHTS", "Délibération locale"]



def test_answer_status_note_only_mentions_cgfp_snapshot_when_cited():
    from app.orchestrator import _build_answer_status_note

    ordinary = _build_answer_status_note([
        {"source_type": "LEGIFRANCE_LODA", "title": "Décret n° 2006-779"}
    ])
    assert "snapshot du CGFP" not in ordinary
    assert "traçabilité des citations" in ordinary

    with_snapshot = _build_answer_status_note([
        {"source_type": "CGFP_SNAPSHOT", "title": "CGFP"}
    ])
    assert "snapshot du CGFP" in with_snapshot
    assert "version historique" in with_snapshot


def test_documentary_fallback_prioritizes_direct_relevance_without_promoting_evidence():
    from app.orchestrator import _fallback_sources_for_display

    unknown = {"source_id": "unknown", "title": "Piste documentaire"}
    direct = {
        "source_id": "direct", "title": "Document pertinent",
        "semantic_relevance": "DIRECT",
        "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "claim_eligible": False,
    }
    unrelated = {"source_id": "unrelated", "semantic_relevance": "IRRELEVANT"}
    result = _fallback_sources_for_display([unknown, unrelated, direct], limit=2)
    assert [source["source_id"] for source in result] == ["direct", "unknown"]
    assert result[0]["claim_eligible"] is False
    assert result[0]["temporal_status"] == "TEMPORAL_SCOPE_INCOMPLETE"



def test_conditional_claim_rendering_preserves_citations():
    from app.orchestrator import _render_integrated_claims

    claims = [
        {"text": "Si cette condition est remplie, la règle s'applique.",
         "source_id": "source-1", "source_title": "Texte A", "axis": "Conditions"},
        {"text": "Le texte prévoit une exception.",
         "source_id": "source-2", "source_title": "Texte B", "axis": "Exceptions"},
    ]
    answer, references = _render_integrated_claims(claims)
    assert "Hypothèse conditionnelle — Si cette condition est remplie" in answer
    assert "Le texte prévoit une exception. [source:source-2]" in answer
    assert answer.count("Hypothèse conditionnelle") == 1
    assert "[source:source-1]" in answer
    assert references == {"source-1": "Texte A", "source-2": "Texte B"}


def test_documentary_cards_quote_only_integrity_checked_public_text():
    from app.orchestrator import _documentary_source_cards

    original = {
        "source_id": "official", "source_type": "LEGIFRANCE_API",
        "title": "Article L822-22", "article": "L822-22", "semantic_relevance": "DIRECT",
        "excerpt": "Le traitement\n  est maintenu.",
        "full_text": "Document complet", "citation_integrity": {"valid": True},
        "analysis_eligible": True, "claim_eligible": True,
        "legal_assurance": {"usable_for_conclusion": True},
    }
    sources = [
        original,
        {**original, "source_id": "invalid", "excerpt": "Citation erronée",
         "citation_integrity": {"valid": False}},
        {**original, "source_id": "private", "title": "Titre confidentiel",
         "raw_metadata": {"private_test_only": True}},
        {**original, "source_id": "metadata", "content_kind": "METADATA"},
        {**original, "source_id": "local", "source_type": "LOCAL_DOCUMENT",
         "excerpt": "Contenu local", "text": "Contenu local"},
    ]

    cards = _documentary_source_cards(sources, limit=len(sources))

    assert [card["source_id"] for card in cards] == ["official", "invalid", "metadata", "local"]
    assert cards[0]["excerpt"] == original["excerpt"]
    assert all(card["excerpt"] is None for card in cards[1:])
    assert all(card["reference_role"] == "DOCUMENTARY_LEAD_ONLY" for card in cards)
    assert all(not card["analysis_eligible"] and not card["claim_eligible"] for card in cards)
    assert not any({"full_text", "text", "raw_metadata", "legal_assurance"} & card.keys() for card in cards)
    assert original["claim_eligible"] is True


def test_public_open_corpus_documentary_excerpts_preserve_legal_limits():
    from app.orchestrator import _documentary_excerpt, _documentary_source_cards

    common = {
        "source_id": "F32574", "source_type": "SERVICE_PUBLIC_PART",
        "source_key": "SERVICE_PUBLIC_DATA",
        "source_registry_status": "VERIFIED",
        "source_license_name": "Licence Ouverte / Open Licence",
        "source_full_text_ingestion_allowed": True,
        "title": "Protection fonctionnelle", "content_kind": "FULL_TEXT",
        "semantic_relevance": "DIRECT", "excerpt": "Passage documentaire de test.",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY", "claim_eligible": False,
    }
    decision = {
        **common, "source_id": "decision-test", "source_type": "OTHER_OFFICIAL",
        "source_key": "JUSTICE_ADMIN_OPEN_DATA",
        "source_license_name": "Licence Ouverte 2.0",
        "source_status": "OFFICIAL_XML_IMPORTED", "document_kind": "ADMIN_CASELAW",
    }
    assert _documentary_excerpt(common) == common["excerpt"]
    assert _documentary_excerpt(decision) == decision["excerpt"]
    for source in (
        {**common, "source_registry_status": "CONDITIONAL"},
        {**common, "source_full_text_ingestion_allowed": False},
        {**common, "source_license_name": None},
        {**common, "citation_integrity": {"valid": True}},
        {**common, "raw_metadata": {"private_test_only": True}},
        {**common, "semantic_relevance": "INDIRECT"},
        {**common, "source_type": "LOCAL_DOCUMENT"},
        {**common, "source_type": "INSTITUTIONAL_GUIDANCE"},
        {**decision, "source_status": "IMPORTED_UNVERIFIED"},
    ):
        assert _documentary_excerpt(source) is None
    cards = _documentary_source_cards([common, decision], limit=2)
    assert len(cards) == 2
    assert all(card["excerpt"] for card in cards)
    assert all(card["reference_role"] == "DOCUMENTARY_LEAD_ONLY" for card in cards)
    assert all(card["claim_eligible"] is False for card in cards)
    assert all(card["excerpt_truncated"] is False for card in cards)
    long_excerpt = "Le texte comporte plusieurs conditions et exceptions. " * 20
    long_cards = _documentary_source_cards([{**common, "excerpt": long_excerpt}])
    assert long_cards[0]["excerpt"] == long_excerpt[:400]
    assert long_cards[0]["excerpt_truncated"] is True
    assert long_cards[0]["claim_eligible"] is False
    assert _documentary_source_cards([{**common, "excerpt_truncated": True}])[0]["excerpt_truncated"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("requested_article", ["L822-22", "L999-999"])
async def test_chat_deadline_after_collection_requires_exact_article(monkeypatch, requested_article):
    from app import orchestrator as module
    from app.schemas import AskRequest

    async def collected_then_wait(self, request, organization_id, **kwargs):
        module._save_public_documentary_sources(kwargs["partial_sources"], [
            {"source_id": "verified", "source_type": "LEGIFRANCE_API",
             "title": "Article L822-22", "article": "L822-22", "semantic_relevance": "DIRECT",
             "excerpt": "Le traitement est maintenu.", "excerpt_truncated": True,
             "citation_integrity": {"valid": True}},
            {"source_id": "restricted", "source_type": "LEGIFRANCE_API",
             "title": "Titre confidentiel", "article": "L999-999",
             "excerpt": "Contenu privé", "citation_integrity": {"valid": True},
             "raw_metadata": {"private_test_only": True}},
        ], request.question)
        await module.asyncio.Event().wait()

    monkeypatch.setattr(module, "CHAT_REQUEST_DEADLINE_SECONDS", 0.02)
    monkeypatch.setattr(module.LegalOrchestrator, "_ask_with_deadline", collected_then_wait)
    response = await module.LegalOrchestrator().ask(
        AskRequest(employer="NATIONAL", question=f"Que prévoit l’article {requested_article} ?"),
        "00000000-0000-0000-0000-000000000001",
    )

    assert response.verification_status == "NON_VERIFIE"
    assert "confidentiel" not in response.answer
    assert "Contenu privé" not in response.answer
    if requested_article == "L822-22":
        assert "« Le traitement est maintenu. »" in response.answer
        assert "passage tronqué" in response.answer
        assert response.sources[0]["excerpt_truncated"] is True
        assert [card["source_id"] for card in response.sources] == ["verified"]
        assert response.sources[0]["claim_eligible"] is False
    else:
        assert response.sources == []
        assert "Le traitement est maintenu." not in response.answer


def test_short_piste_article_requires_exact_consultation_and_date():
    from app.orchestrator import _live_code_citation_is_valid

    official_id = "LEGIARTI000044427983"
    requested = "2026-12-02"
    record = {
        "source_id": f"{official_id}_V20261202",
        "official_source_id": official_id,
        "official_source": True,
        "requested_effective_date": requested,
        "text": "La liberté d'opinion est garantie aux agents publics.",
        "raw_version_payload": {
            "api_method": "/consult/getArticle",
            "matching_consulted_id": official_id,
            "requested_date": requested,
        },
    }

    assert _live_code_citation_is_valid(record)
    assert not _live_code_citation_is_valid({**record, "official_source": False})
    assert not _live_code_citation_is_valid({**record, "requested_effective_date": "2026-12-01"})
    assert not _live_code_citation_is_valid({**record, "official_source_id": "LEGIARTI000000000001"})


@pytest.mark.asyncio
async def test_bounded_cgfp_discovery_preserves_completed_results(monkeypatch):
    import asyncio
    import app.orchestrator as module

    calls = []
    expected = {"results": [{"article": "L111-1"}]}

    async def simulated_thread(function, query, **kwargs):
        calls.append(query)
        if query == "first":
            return expected
        await asyncio.sleep(10)

    monkeypatch.setattr(module.asyncio, "to_thread", simulated_thread)
    results = await module._bounded_cgfp_discovery(
        ["first", "slow", "skipped"], budget_seconds=0.1,
    )
    assert results[0] == expected
    assert isinstance(results[1], asyncio.TimeoutError)
    assert isinstance(results[2], asyncio.TimeoutError)
    assert calls == ["first", "slow"]


@pytest.mark.asyncio
async def test_bounded_case_law_consultations_keep_completed(monkeypatch):
    import asyncio
    import app.orchestrator as module

    calls = []
    expected = {"source_id": "fast", "text": "Décision consultée"}

    async def consult(source_id):
        calls.append(source_id)
        if source_id == "fast":
            return expected
        await asyncio.sleep(10)

    monkeypatch.setattr(module.case_law_connector, "consult", consult)
    results = await module._bounded_case_law_consultations(
        ["fast", "slow"], budget_seconds=0.1,
    )
    assert results[0] == expected
    assert isinstance(results[1], asyncio.TimeoutError)
    assert sorted(calls) == ["fast", "slow"]
    calls.clear()
    skipped = await module._bounded_case_law_consultations(["fast"], budget_seconds=0)
    assert isinstance(skipped[0], asyncio.TimeoutError)
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("question", [
    "Deux rapports attribuent des faits incompatibles à mon agent. Il conteste les déclarations. Comment préparer ses observations ?",
    "Je conteste les faits inscrits dans le procès-verbal. Comment préparer mes observations et réunir les pièces ?",
    "Deux comptes rendus se contredisent. Je conteste la mention qui me concerne. Puis-je faire des observations ?",
])
async def test_personal_document_dispute_prepares_review_without_guessing_the_procedure(monkeypatch, question):
    from app import orchestrator
    from app.schemas import AskRequest

    monkeypatch.setattr(orchestrator.settings, "juris_structured_documentary_fallback_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_answer_completeness_enabled", False)

    async def forbidden(*args, **kwargs):
        pytest.fail("Un litige sur une pièce non qualifiée ne doit lancer ni recherche large ni appel IA.")

    monkeypatch.setattr(orchestrator, "plan_legal_research", forbidden)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", forbidden)
    assert orchestrator.classify_question_intent(question) == "PERSONAL_CASE"
    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question=question, public_service="FPT"), "00000000-0000-0000-0000-000000000001",
    )
    assert response.diagnostic_reason == "DOCUMENT_PROCEDURE_UNCLEAR"
    assert response.verification_status == "NON_VERIFIE"
    assert "conservez les deux" in response.answer
    assert "copies intégrales" in response.answer
    assert response.clarification_question.endswith("?")
    assert not response.sources and not response.ai_usage_events


def test_clear_document_use_and_public_definitions_do_not_get_ambiguous_case_review():
    from app.documentary_fallback import ambiguous_document_dispute_review
    from app.orchestrator import classify_question_intent

    assert ambiguous_document_dispute_review("Je conteste le procès-verbal de mon enquête administrative.") is None
    assert classify_question_intent("Qu'est-ce qu'un recours contre un rapport pour un agent territorial ?") == "GENERAL_INFORMATION"


def test_deadline_reserve_keeps_exact_article_ahead_of_unrelated_direct_hits():
    from app.orchestrator import _save_public_documentary_sources

    sources = [
        {"source_type": "LEGIFRANCE_API", "source_id": f"article-{number}",
         "title": f"Article L822-{number}", "article": f"L822-{number}",
         "semantic_relevance": "DIRECT", "research_axis_relevant": True,
         "citation_integrity": {"valid": True}, "excerpt": f"Passage {number}"}
        for number in range(1, 6)
    ]
    checkpoint = []
    _save_public_documentary_sources(checkpoint, sources, "Que prévoit l'article L822-5 ?")
    assert [card["article"] for card in checkpoint] == ["L822-5"]
    assert checkpoint[0]["excerpt"] == "Passage 5"
    assert checkpoint[0]["claim_eligible"] is False
    _save_public_documentary_sources(checkpoint, sources, "Que prévoit l'article L822-9 ?")
    assert checkpoint == []


def test_deadline_reserve_prefers_literal_passages_to_empty_discovery_cards():
    from app.orchestrator import _save_public_documentary_sources

    base = {"source_type": "LEGIFRANCE_API", "semantic_relevance": "DIRECT",
            "research_axis_relevant": True, "citation_integrity": {"valid": True}}
    sources = [{**base, "source_id": str(i), "title": f"Article {i}"} for i in range(4)]
    sources.append({**base, "source_id": "useful", "title": "Article utile",
                    "excerpt": "Passage officiel disponible."})
    checkpoint = []
    _save_public_documentary_sources(checkpoint, sources, "Quels sont mes droits ?")
    assert len(checkpoint) == 3
    assert checkpoint[0]["source_id"] == "useful"
    assert checkpoint[0]["excerpt"] == "Passage officiel disponible."
    assert all(card["claim_eligible"] is False for card in checkpoint)
