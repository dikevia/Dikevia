import asyncio

import httpx
import pytest

from app import ai_provider
from app.ai_provider import AIProviderUnavailable
from app.legifrance import LegifranceUnavailable
from app.schemas import AskRequest

from app import orchestrator


def test_local_coverage_requires_verified_normative_version(monkeypatch):
    monkeypatch.setattr(orchestrator, "_classify_permanent_source_scope",
                        lambda *args: {"analysis_eligible": True, "claim_eligible": True})
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, item, target: axes[0] == "covered")
    source = {
        "source_id": "official", "source_type": "LEGIFRANCE_LODA",
        "source_version_id": "LEGITEXT000000000001",
        "source_key": "LEGIFRANCE_PISTE", "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True,
        "document_kind": "DECREE", "official_source": True,
        "version_status": "IN_FORCE", "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "content_kind": "FULL_TEXT", "excerpt": "An exact official passage.",
        "full_text": "An exact official passage.",
        "citation_integrity": {
            "valid": True, "text_hash_verified": True,
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
        },
    }
    assert orchestrator._local_normative_coverage([[source]], ["covered"], "FPT")
    assert not orchestrator._local_normative_coverage([[source]], ["covered", "missing"], "FPT")
    assert not orchestrator._local_normative_coverage([[source]], ["covered"], "FPT", require_passage=True)
    monkeypatch.setattr(orchestrator, "_passage_supports_research_point",
                        lambda point, passage: point == "covered" and passage == source["excerpt"])
    assert orchestrator._local_normative_coverage([[source]], ["covered"], "FPT", require_passage=True)
    assert orchestrator._missing_local_points([source], ["covered", "missing"], "FPT",
                                               require_passage=True) == ["missing"]
    for patch in (
        {"source_type": "INSTITUTIONAL_GUIDANCE"},
        {"version_status": "UNKNOWN"},
        {"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"},
        {"private_test_only": True},
        {"excerpt": "A passage absent from the source."},
        {"citation_integrity": {"valid": True, "text_hash_verified": False}},
    ):
        assert not orchestrator._local_normative_coverage([[{**source, **patch}]], ["covered"], "FPT")


@pytest.mark.asyncio
@pytest.mark.parametrize("piste_failure,crosscheck", [
    (failure, crosscheck)
    for failure in (None, "http_429", "timeout", "network")
    for crosscheck in (False, True)
] + [("triple_outage", True)])
async def test_stored_normative_text_reaches_generation_with_piste_unavailable(monkeypatch, piste_failure, crosscheck):
    passage = "Les agents territoriaux peuvent demander le remboursement des frais de déplacement engagés."
    proof = {
        "source_id": "LEGITEXT000000000001", "source_version_id": "LEGITEXT000000000001",
        "source_type": "LEGIFRANCE_LODA", "source_key": "LEGIFRANCE_PISTE",
        "source_registry_status": "VERIFIED", "source_full_text_ingestion_allowed": True,
        "document_kind": "DECREE", "official_source": True,
        "title": "Dispositions applicables aux agents territoriaux sur les frais de déplacement",
        "version_status": "IN_FORCE", "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "content_kind": "FULL_TEXT", "full_text": passage, "excerpt": passage,
        "citation_integrity": {
            "valid": True, "text_hash_verified": True,
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
        },
    }
    received = []
    code_started, regulatory_started = asyncio.Event(), asyncio.Event()
    parallel_observed = []
    code_calls, regulatory_calls = [], []

    async def local_search(*args, **kwargs):
        if crosscheck:
            await asyncio.wait_for(asyncio.gather(code_started.wait(), regulatory_started.wait()), timeout=2)
            parallel_observed.append(True)
        return [proof]

    async def piste(*args, **kwargs):
        if piste_failure == "timeout":
            raise asyncio.TimeoutError()
        if piste_failure:
            raise LegifranceUnavailable(piste_failure)
        return []

    async def code(*args, **kwargs):
        code_calls.append((args, tuple(kwargs.items())))
        code_started.set()
        return await piste(*args, **kwargs)

    async def regulatory(*args, **kwargs):
        regulatory_calls.append((args, tuple(kwargs.items())))
        regulatory_started.set()
        return await piste(*args, **kwargs)

    async def token(self):
        return "mock"

    async def available():
        return {"status": "AVAILABLE"}

    provider_hosts = []
    triple_outage = piste_failure == "triple_outage"

    async def generate(**kwargs):
        received.extend(kwargs["sources"])
        if triple_outage:
            return await ai_provider.analyze_question(**kwargs)
        raise AIProviderUnavailable("Fournisseur simulé indisponible")

    if triple_outage:
        from unittest.mock import AsyncMock

        proof["valid_from"] = "2026-01-01"
        monkeypatch.setattr(orchestrator, "plan_legal_research", AsyncMock(return_value=None))

        def transport(request):
            provider_hosts.append(request.url.host)
            return httpx.Response(503, json={})

        async_client = httpx.AsyncClient
        monkeypatch.setattr(ai_provider.httpx, "AsyncClient", lambda **kwargs: async_client(
            transport=httpx.MockTransport(transport), **kwargs,
        ))
        monkeypatch.setattr(ai_provider, "_gemini_quota_cooldowns", {})
        monkeypatch.setattr(ai_provider, "_groq_quota_cooldowns", {})
        monkeypatch.setattr(orchestrator.settings, "ai_api_base_url",
                            "https://generativelanguage.googleapis.com/v1beta/openai")
        monkeypatch.setattr(orchestrator.settings, "ai_api_key", "gemini-test")
        monkeypatch.setattr(orchestrator.settings, "ai_model", "gemini-test")
        monkeypatch.setattr(orchestrator.settings, "ai_fallback_models", "")
        monkeypatch.setattr(orchestrator.settings, "groq_api_key", "groq-test")
        monkeypatch.setattr(orchestrator.settings, "groq_public_benchmark_enabled", True)
        monkeypatch.setattr(orchestrator.settings, "ai_public_capacity_failover_enabled", True)
        monkeypatch.setattr(orchestrator.settings, "juris_conversational_answer_enabled", True)

    monkeypatch.setattr(orchestrator, "search_legal_corpus", local_search)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", crosscheck)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", code)
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", regulatory)
    monkeypatch.setattr(orchestrator.case_law_connector, "search", piste)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator, "check_provider_availability", available)
    monkeypatch.setattr(orchestrator, "analyze_question", generate)

    result = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quels sont les frais de déplacement remboursés aux agents territoriaux ?"),
        "00000000-0000-0000-0000-000000000001", conn=object(),
        founder_cross_encoder_access=triple_outage,
    )
    if triple_outage:
        assert provider_hosts == [
            "api.groq.com", "generativelanguage.googleapis.com", "generativelanguage.googleapis.com",
        ]
    if crosscheck:
        assert parallel_observed
        assert code_calls.count(code_calls[0]) == 1
        assert regulatory_calls.count(regulatory_calls[0]) == 1
    assert any(item["source_type"] == "LEGIFRANCE_LODA" and item["claim_eligible"] for item in received)
    assert result.verification_status == "NON_VERIFIE"
    assert any(item["excerpt"] == passage and item["claim_eligible"] is False for item in result.sources)


def test_regulatory_leads_require_matching_admissible_local_instrument(monkeypatch):
    monkeypatch.setattr(orchestrator, "_classify_permanent_source_scope",
                        lambda *args: {"analysis_eligible": True, "claim_eligible": True})
    source = {
        "source_id": "official", "source_type": "LEGIFRANCE_LODA",
        "source_version_id": "LEGITEXT000000000001",
        "source_key": "LEGIFRANCE_PISTE", "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True,
        "document_kind": "DECREE", "official_number": "2002-60", "official_source": True,
        "version_status": "IN_FORCE", "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "content_kind": "FULL_TEXT", "excerpt": "An exact official passage.",
        "full_text": "An exact official passage.",
        "citation_integrity": {
            "valid": True, "text_hash_verified": True,
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
        },
    }
    leads = ["décret 2002-60", "loi 2002-60", "décret 2020-592"]
    assert orchestrator._uncovered_regulatory_leads([[source]], leads, "FPT") == leads[1:]
    for patch in ({"private_test_only": True}, {"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"},
                  {"source_key": "DILA_LEGI_OPEN_DATA"}, {"excerpt": "Different legal content."}):
        assert orchestrator._uncovered_regulatory_leads([[{**source, **patch}]], leads, "FPT") == leads


def test_graph_code_leads_require_exact_verified_local_article(monkeypatch):
    monkeypatch.setattr(orchestrator, "_classify_permanent_source_scope",
                        lambda *args: {"analysis_eligible": True, "claim_eligible": True})
    identifier = "LEGIARTI000000000001"
    source = {
        "source_id": identifier, "source_version_id": identifier,
        "source_type": "LEGIFRANCE_LEGI", "source_key": "LEGIFRANCE_PISTE",
        "source_registry_status": "VERIFIED", "source_full_text_ingestion_allowed": True,
        "document_kind": "CODE", "official_source": True,
        "title": "Code général de la fonction publique — article L612-1",
        "version_status": "IN_FORCE", "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "content_kind": "FULL_TEXT", "excerpt": "Passage officiel exact de cet article.",
        "full_text": "Passage officiel exact de cet article.",
        "citation_integrity": {
            "valid": True, "text_hash_verified": True,
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
        },
    }
    leads = [identifier, "article L612-1", "article L612-2", "LEGIARTI000000000002"]
    assert orchestrator._uncovered_graph_code_leads([[source]], leads, "FPT") == leads[2:]
    for patch in (
        {"private_test_only": True},
        {"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"},
        {"excerpt": "Un autre passage non présent dans le texte."},
        {"citation_integrity": {"valid": True, "text_hash_verified": False}},
        {"source_type": "CGFP_SNAPSHOT"},
    ):
        assert orchestrator._uncovered_graph_code_leads([[{**source, **patch}]], leads, "FPT") == leads
    foreign = {**source, "title": "Code du travail — article L612-1"}
    assert orchestrator._uncovered_graph_code_leads([[foreign]], leads, "FPT") == leads[1:]


def test_verified_display_needs_support_in_visible_part(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_targeted_piste_enabled", True)
    source = {"public_service_scope": "FPT", "research_axis_matches": ["autorisation de formation"]}
    rule = "Une autorisation de formation peut être accordée."
    assert orchestrator._documentary_passage_relevance(source, rule) == "DIRECT"
    assert orchestrator._documentary_passage_relevance(source, "Contexte général. " * 60 + rule) == "CONTEXTUAL"
    assert orchestrator._documentary_passage_relevance({**source, "semantic_relevance": "CONTEXTUAL"}, rule) == "CONTEXTUAL"
