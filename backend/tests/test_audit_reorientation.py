"""Opt-in audit improvements: synthetic fixtures, no real users or external services."""
from datetime import date

import pytest

from app.case_facts import extract_case_facts, institutional_scope_candidate, semantic_plan_should_degrade
from app.documentary_fallback import render_documentary_evidence
from app.mechanism_cards import MODEL, match_validated_cards


@pytest.mark.parametrize("question", [
    "Une collègue est en arrêt maladie depuis 22 mois. J'assure ses fonctions sans dépasser mes horaires habituels.",
    "Je remplace un collègue absent, sans faire d'heures en plus.",
    "Je reprends ses tâches dans mes horaires normaux.",
    "Je ne dépasse pas mes horaires, mais les missions ont changé.",
])
def test_negation_evidence_is_literal_not_a_legal_conclusion(question):
    facts = extract_case_facts(question)
    assert facts["negations"]
    assert all(item["evidence_quote"] in question for item in facts["negations"])
    assert all(item["period"] is None for item in facts["negations"])


def test_third_party_duration_is_not_requester_period():
    text = "Une collègue est en arrêt maladie depuis 22 mois.\nJe reprends ses missions sans dépasser mes horaires."
    facts = extract_case_facts(text)
    assert facts["third_parties"][0]["subject"] == "THIRD_PARTY"
    assert facts["third_parties"][0]["period"] == "depuis 22 mois"
    assert facts["negations"][0]["subject"] == "REQUESTER"
    assert facts["negations"][0]["period"] is None
    assert facts["own_absence"] == []


def test_ambiguous_subject_is_not_assigned_to_requester():
    facts = extract_case_facts("Le service travaille sans dépasser les horaires. Je suis moi-même en arrêt.")
    assert facts["negations"][0]["subject"] == "UNKNOWN"
    assert facts["own_absence"][0]["subject"] == "REQUESTER"


def test_overtime_actually_performed_is_not_a_negation():
    assert not extract_case_facts("J'ai travaillé 12 heures en plus ce mois-ci.")["negations"]


def test_institutional_observation_distinguishes_individual_and_explicit_institution():
    text = "La compensation financière entre le centre de gestion et le CNFPT est définie par convention."
    assert institutional_scope_candidate("Puis-je demander une prime pour mes fonctions ?", text)
    assert not institutional_scope_candidate("Notre centre de gestion demande une compensation au CNFPT.", text)
    assert not institutional_scope_candidate("Je demande une prime.", "L'agent exerce effectivement ses fonctions.")


@pytest.mark.parametrize("semantic,enabled,model,axes,expected", [
    (True, True, False, False, True),
    (True, True, True, True, True),
    (True, True, True, False, False),
    (True, False, False, True, False),
    (False, True, False, True, False),
])
def test_semantic_plan_policy(semantic, enabled, model, axes, expected):
    assert semantic_plan_should_degrade(semantic_first=semantic, enabled=enabled,
                                        has_model_queries=model, has_deterministic_axes=axes) is expected


def test_documentary_status_distinguishes_text_and_personal_application():
    card = {"title": "Article synthétique", "article": "7", "source_id": "CORPUS_VERSION_fixture",
            "requested_effective_date": "2026-12-07", "valid_from": "2026-01-01",
            "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "version_status": "IN_FORCE",
            "citation_integrity": {"valid": True}, "excerpt": "Passage synthétique."}
    answer = render_documentary_evidence(card, verified_version=True)
    assert "ÉTABLI — passage et version contrôlés" in answer
    assert "CONDITIONNEL" in answer
    assert "2026-12-07" in answer and "2026-01-01" in answer
    assert "[source:CORPUS_VERSION_fixture]" in answer
    for changes in ({"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"}, {"version_status": "REPEALED"},
                    {"citation_integrity": {"valid": False}}):
        reserve = render_documentary_evidence({**card, **changes}, verified_version=True)
        assert "À VÉRIFIER" in reserve
        assert "[source:" not in reserve


def test_mechanism_cards_require_review_current_date_exact_source_and_embedding():
    vector = [1.0] + [0.0] * 383
    source = "LEGIARTI000000000001"  # synthetic identifier
    card = {"id": "test", "version": "2026-12-07", "a_reverifier_le": "2027-01-01",
            "valide_par": "Synthetic reviewer fixture", "description_routage": "Test",
            "conditions": [], "exclusions": [], "pieces": [], "delais": [], "demarches": [],
            "sources_a_verifier": [{"source_version_id": source}],
            "embedding_model": MODEL, "embedding_384": vector}
    today = date(2026, 12, 7)
    assert match_validated_cards([card], vector, MODEL, {source}, today=today)
    for changes in ({"valide_par": None}, {"a_reverifier_le": "2026-12-06"},
                    {"embedding_384": None}, {"sources_a_verifier": []}):
        assert not match_validated_cards([{**card, **changes}], vector, MODEL, {source}, today=today)
    assert not match_validated_cards([card], vector, MODEL, set(), today=today)
    assert not match_validated_cards([card], vector, "different-model", {source}, today=today)
    assert not match_validated_cards([card], [-x for x in vector], MODEL, {source}, today=today)


@pytest.mark.asyncio
@pytest.mark.parametrize("simple,degrade,hybrid,expected_mode,expect_axes", [
    (False, False, False, "SEMANTIC_VECTOR", False),
    (False, False, True, "HYBRID", False),
    (False, True, False, "HYBRID", True),
    (True, False, False, "HYBRID", True),
])
async def test_real_orchestration_research_modes_without_provider(monkeypatch, simple, degrade, hybrid,
                                                                 expected_mode, expect_axes):
    from app import orchestrator
    from app.schemas import AskRequest
    from app.ai_provider import AIProviderUnavailable

    class ScopedReader:
        supports_parallel_corpus_reads = True

    searches = []

    async def unavailable(**kwargs):
        raise AIProviderUnavailable("synthetic outage")

    async def search(conn, query, *args, **kwargs):
        searches.append((query, kwargs))
        return []

    for key, value in {
        "juris_simple_pipeline_enabled": simple,
        "juris_semantic_degrades_to_deterministic": degrade,
        "juris_hybrid_with_semantic_plan": hybrid,
        "juris_personal_phone_models_enabled": True,
        "juris_personal_phone_user_id": "synthetic-founder",
        "juris_gemma_nlu_benchmark_enabled": False,
        "juris_solon_rag_benchmark_enabled": False,
        "juris_legal_graph_enabled": False,
        "juris_article_links_enabled": False,
        "cgfp_enabled": False,
        "vector_search_enabled": True,
    }.items():
        monkeypatch.setattr(orchestrator.settings, key, value)
    monkeypatch.setattr(orchestrator, "plan_legal_research", unavailable)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: False)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))
    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Je reprends les missions d'un collègue en plus des miennes, sans dépasser mes horaires. Quelle prime ?",
                   query_embedding=[1.0] + [0.0] * 383, query_embedding_model=MODEL),
        "00000000-0000-0000-0000-000000000001",
        conn=ScopedReader(), personal_user_id="synthetic-founder", founder_cross_encoder_access=True,
        founder_semantic_mode=True,
    )
    assert response.verification_status == "NON_VERIFIE"
    assert response.retrieval_mode == expected_mode
    assert searches
    has_axes = any("IFSE" in query or "L714-4" in query for query, _ in searches)
    assert has_axes is expect_axes
    vector_jobs = [kwargs for _, kwargs in searches if kwargs.get("query_embedding") is not None]
    assert len(vector_jobs) == 1
    assert bool(vector_jobs[0].get("semantic_only")) is (expected_mode == "SEMANTIC_VECTOR")


def test_defense_documentary_support_preserves_literal_limits_without_new_legal_claims():
    from app.documentary_fallback import render_defense_documentary_support

    context = {"versant_fonction_publique": "FPT", "topic": "REMUNERATION", "aspects_demandes": ["RECOURS"]}
    question = "Une collègue est en arrêt maladie depuis 22 mois. Je reprends ses missions sans dépasser mes horaires. Comment me défendre ?"
    answer = render_defense_documentary_support(context, current_question=question)
    assert "« sans dépasser mes horaires »" in answer
    assert "« Une collègue est en arrêt maladie depuis 22 mois »" in answer
    assert "restent à confirmer" in answer
    assert "la fiche de poste" in answer
    assert "Je n'ai pas établi ici" in answer
    assert "favorable ou défavorable" in answer
    assert "Si des références sont affichées" in answer
    assert "[source:" not in answer
    assert "?" not in answer
    for changes in ({"topic": "UNCLASSIFIED"}, {"versant_fonction_publique": "FPE"},
                    {"aspects_demandes": []}, {"requested_response_mode": "GENERAL_DEFINITION"}):
        assert render_defense_documentary_support({**context, **changes}, current_question=question) == ""
    assert render_defense_documentary_support(context, current_question=question + "\nPIÈCES JOINTES TRANSMISES") == ""


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("question", [
    "Comment axer sa défense ?",
    "Comment orienter notre défense ?",
    "Comment organiser ma défense ?",
    "Comment bâtir un argumentaire de défense ?",
])
def test_explicit_defense_action_vocabulary_respects_pilot_flag(monkeypatch, enabled, question):
    from app.config import settings
    from app.legal_qualification import _requested_answer_facets

    monkeypatch.setattr(settings, "juris_structured_documentary_fallback_enabled", enabled)
    assert ("RECOURS" in _requested_answer_facets(question)) is enabled
    assert "RECOURS" not in _requested_answer_facets("Sa défense a été présentée hier.")
    assert "RECOURS" in _requested_answer_facets("Comment préparer sa défense ?")


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("question", [
    "Ma collectivité a refusé la révision de mon IFSE, comment contester ce refus ?",
    "Ma collectivité a refusé la révision de mon IFSE, comment axer ma défense ?",
])
async def test_defense_documentary_fallback_survives_provider_outage_without_sources(monkeypatch, enabled, question):
    from app import orchestrator
    from app.schemas import AskRequest
    from app.ai_provider import AIProviderUnavailable

    class ScopedReader:
        supports_parallel_corpus_reads = True

    async def unavailable(**kwargs):
        raise AIProviderUnavailable("synthetic outage")

    async def search(*args, **kwargs):
        return []

    for key, value in {
        "juris_simple_pipeline_enabled": True,
        "juris_structured_documentary_fallback_enabled": enabled,
        "juris_personal_phone_models_enabled": False,
        "juris_gemma_nlu_benchmark_enabled": False,
        "juris_solon_rag_benchmark_enabled": False,
        "juris_legal_graph_enabled": False,
        "juris_article_links_enabled": False,
        "cgfp_enabled": False,
        "vector_search_enabled": False,
    }.items():
        monkeypatch.setattr(orchestrator.settings, key, value)
    monkeypatch.setattr(orchestrator, "plan_legal_research", unavailable)
    monkeypatch.setattr(orchestrator, "analyze_question", unavailable)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: False)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))
    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question=question),
        "00000000-0000-0000-0000-000000000001",
        conn=ScopedReader(),
    )
    assert response.verification_status == "NON_VERIFIE"
    assert not response.sources
    assert ("Pour préparer votre défense" in response.answer) is enabled
    assert "[source:" not in response.answer


def test_defense_refinement_reuses_public_decisions_within_existing_budget(monkeypatch):
    from app import orchestrator

    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, item, target: item.get("topic_relevant") is not False)
    context = {"versant_fonction_publique": "FPT", "aspects_demandes": ["RECOURS"]}
    decision = {
        "source_type": "OTHER_OFFICIAL", "source_key": "JUSTICE_ADMIN_OPEN_DATA",
        "document_kind": "ADMIN_CASELAW", "source_status": "OFFICIAL_XML_IMPORTED",
        "content_kind": "FULL_TEXT", "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True, "source_license_name": "Licence Ouverte 2.0",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "raw_metadata": {"import_method": "JUSTICE_ADMINISTRATIVE_OPEN_DATA_XML",
                         "public_service_scope": "FPT"},
        "source_id": "fixture-decision-1", "source_version_id": "fixture-version-1",
        "excerpt": "Passage synthétique.",
    }
    second = {**decision, "source_id": "fixture-decision-2", "source_version_id": "fixture-version-2"}
    third = {**decision, "source_id": "fixture-decision-3", "source_version_id": "fixture-version-3"}
    private = {**decision, "raw_payload": {"private_test_only": True}}
    wrong_scope = {**decision, "raw_metadata": {**decision["raw_metadata"], "public_service_scope": "FPH"}}
    invalid = {**decision, "citation_integrity": {"valid": False, "text_hash_verified": True}}
    unrelated = {**decision, "topic_relevant": False}
    selected = orchestrator._defense_refinement_case_law(
        [], [[private, wrong_scope, invalid, unrelated, decision, decision, second, third]],
        ["synthetic axis"], context=context,
    )
    assert selected == [decision, second]
    # A second judgment on the same issue must not crowd out a judgment
    # covering another legal issue already present in the retrieved pool.
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, item, target: bool(set(axes) & set(item.get("covered_axes", axes))))
    first_axis = {**decision, "covered_axes": ["procedure"]}
    duplicate_axis = {**second, "covered_axes": ["procedure"]}
    other_axis = {**third, "covered_axes": ["fond"]}
    assert orchestrator._defense_refinement_case_law(
        [first_axis, duplicate_axis], [[other_axis]], ["procedure", "fond"], context=context,
    ) == [first_axis, other_axis]
    assert orchestrator._defense_refinement_case_law(
        [first_axis, duplicate_axis], [], ["procedure", "fond"], context=context,
    ) == [first_axis, duplicate_axis]
    for changes in ({"aspects_demandes": []}, {"versant_fonction_publique": "FPE"},
                    {"requested_response_mode": "GENERAL_DEFINITION"}):
        assert not orchestrator._defense_refinement_case_law(
            [], [[decision]], ["synthetic axis"], context={**context, **changes},
        )
    for patch in ({"source_type": "PERSONAL_DOCUMENT"}, {"source_key": "OTHER"},
                  {"content_kind": "METADATA"}, {"excerpt": ""},
                  {"source_license_name": "unknown"}, {"private_test_only": True}):
        assert not orchestrator._defense_refinement_case_law(
            [], [[{**decision, **patch}]], ["synthetic axis"], context=context,
        )
