"""Regression: 'C'est quoi une NBI ?' must not wait 65 seconds for PISTE.

The fast definition path verifies a real official article when available and
keeps cached CGFP evidence explicitly unverified when PISTE stalls.
"""
import asyncio
from datetime import date

import pytest

from app import fast_definitions
from app.orchestrator import LegalOrchestrator
from app.schemas import AskRequest, AskResponse
import app.orchestrator as orchestrator_module


SAMPLE_NBI = (
    "Le fonctionnaire occupant un emploi comportant une responsabilité "
    "ou une technicité particulières peut se voir attribuer à ce titre "
    "une nouvelle bonification indiciaire."
)


class HangingPiste:
    configured = True

    def __init__(self):
        self.started = asyncio.Event()
        self.cancelled = False

    async def search_code_articles(self, query, requested_date):
        assert query == "article L712-12"
        self.started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            self.cancelled = True
            raise


class VerifiedPiste:
    configured = True

    async def search_code_articles(self, query, requested_date):
        return [{
            "source_type": "LEGIFRANCE_API",
            "source_id": "LEGIARTI000044424787",
            "article": "L712-12",
            "official_source": True,
            "version_status": "IN_FORCE_ON_REQUESTED_DATE",
            "text": SAMPLE_NBI,
            "title": "CGFP — article L712-12",
        }]


@pytest.mark.parametrize("question", [
    "C'est quoi une NBI ?",
    "Qu'est-ce que la NBI ?",
    "Définition de la nouvelle bonification indiciaire",
    "Que veut dire NBI ?",
    "NBI c'est quoi ?",
    "NBI définition",
    "Quelle est la définition de la NBI ?",
    "Nouvelle bonification indiciaire",
])
def test_short_nbi_general_definition_recognized(question):
    assert fast_definitions.is_short_nbi_definition(question, public_service="FPT")
    assert not fast_definitions.is_short_nbi_definition(question, public_service="FPH")


@pytest.mark.parametrize("question", [
    "Puis-je avoir une NBI sur mon poste ?",
    "Combien de NBI vais-je toucher ?",
    "C'est quoi une NBI dans mon cas ?",
    "Je conteste un refus de NBI",
    "C'est quoi une NBI pour un contractuel ?",
    "Qu'est-ce que la NBI dans mon cas ?",
    "Définition de la NBI si mon employeur refuse de payer",
    "Une NBI dans mon poste est-elle obligatoire ?",
    "C'est quoi la NBI rétroactive ?",
    "Une NBI, qui y a droit ?",
])
def test_personal_case_or_amount_never_uses_generic_definition(question):
    assert not fast_definitions.is_short_nbi_definition(question, public_service="FPT")


@pytest.mark.asyncio
async def test_neon_and_piste_begin_in_parallel_and_neon_survives_timeout(monkeypatch):
    piste = HangingPiste()
    started_neon = asyncio.Event()
    concurrent_with_piste = []

    async def fake_search(conn, question, requested_date, limit=12):
        started_neon.set()
        concurrent_with_piste.append(piste.started.is_set())
        return [{
            "source_type": "CGFP_SNAPSHOT",
            "source_id": "FR-CGFP-2026-10-31:L712-12",
            "version_id": "test-version",
            "title": "CGFP — L712-12",
            "content_kind": "FULL_TEXT",
            "excerpt": SAMPLE_NBI,
            "full_text": SAMPLE_NBI,
            "citation_integrity": {"valid": True},
        }]

    monkeypatch.setattr(fast_definitions, "search_legal_corpus", fake_search)
    monkeypatch.setattr(fast_definitions, "get_cgfp_article", lambda *_: None)
    response = await asyncio.wait_for(fast_definitions.answer_short_nbi_definition(
        question="C'est quoi une NBI ?", public_service="FPT",
        effective_date=date(2026, 12, 1),
        request_id="parallel-nbi-test", conn=object(),
        legifrance_connector=piste, timeout_seconds=0.05,
    ), timeout=1.0)

    assert started_neon.is_set() and piste.started.is_set()
    # Both tasks had a chance to start before either finished.
    assert concurrent_with_piste == [True]
    assert piste.cancelled
    assert response.verification_status == "NON_VERIFIE"
    assert "points d'indice majoré" in response.answer
    assert "non vérifiée en temps réel" in response.answer
    assert len(response.sources) == 1
    assert response.sources[0]["source_type"] == "CGFP_SNAPSHOT"
    assert response.sources[0]["official_source"] is False
    assert response.sources[0]["source_status"] == "IMPORTED_UNVERIFIED"
    assert "[source:CORPUS_VERSION_test-version]" in response.answer


@pytest.mark.asyncio
async def test_live_cgfp_article_eligible_for_verified_short_answer(monkeypatch):
    async def fake_search(*args, **kwargs):
        return []

    monkeypatch.setattr(fast_definitions, "search_legal_corpus", fake_search)
    response = await fast_definitions.answer_short_nbi_definition(
        question="C'est quoi une NBI ?", public_service="FPT",
        effective_date=date(2026, 12, 1),
        request_id="official-nbi", conn=object(),
        legifrance_connector=VerifiedPiste(), timeout_seconds=0.2,
    )
    assert response.verification_status == "VERIFIE"
    assert response.sources[0]["source_type"] == "LEGIFRANCE_API"
    assert response.sources[0]["source_id"] == "LEGIARTI000044424787"
    assert "[source:LEGIARTI000044424787]" in response.answer
    assert "01/12/2026" in response.answer


@pytest.mark.asyncio
async def test_bad_official_article_does_not_promote_cached_text(monkeypatch):
    class WrongPiste:
        configured = True
        async def search_code_articles(self, query, requested_date):
            return [{
                "source_type": "LEGIFRANCE_API",
                "source_id": "wrong-id", "article": "L712-13",
                "official_source": True,
                "version_status": "IN_FORCE_ON_REQUESTED_DATE",
                "text": SAMPLE_NBI,
            }]

    async def fake_search(*args, **kwargs):
        return []

    monkeypatch.setattr(fast_definitions, "search_legal_corpus", fake_search)
    monkeypatch.setattr(fast_definitions, "get_cgfp_article",
                        lambda *_: {"source_id": "CGFP-SNAPSHOT", "text": SAMPLE_NBI})
    response = await fast_definitions.answer_short_nbi_definition(
        question="C'est quoi une NBI ?", public_service="FPT",
        effective_date=date(2026, 12, 1),
        request_id="wrong-article", conn=object(),
        legifrance_connector=WrongPiste(), timeout_seconds=0.2,
    )
    assert response.verification_status == "NON_VERIFIE"
    assert response.sources[0]["official_source"] is False


@pytest.mark.asyncio
async def test_simple_nbi_uses_fast_path_before_expensive_planning(monkeypatch):
    async def fast_answer(**kwargs):
        assert kwargs["question"] == "C'est quoi une NBI ?"
        return AskResponse(
            request_id=kwargs["request_id"],
            verification_status="NON_VERIFIE",
            answer="Une NBI est exprimée en points d'indice majoré (source locale).",
            sources=[],
        )

    async def forbidden_planning(**kwargs):
        pytest.fail("No AI planning should run for an independent short definition")

    monkeypatch.setattr(orchestrator_module, "answer_short_nbi_definition", fast_answer)
    monkeypatch.setattr(orchestrator_module, "plan_legal_research", forbidden_planning)
    response = await LegalOrchestrator().ask(
        AskRequest(employer="NATIONAL", public_service="FPT", question="C'est quoi une NBI ?"),
        "00000000-0000-0000-0000-000000000001",
    )
    assert response.verification_status == "NON_VERIFIE"
    assert "points d'indice majoré" in response.answer


def test_full_rag_executes_dual_retrieval_and_keeps_refined_axes():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "app" / "orchestrator.py").read_text(
        encoding="utf-8"
    )
    assert "initial_document_queries = list(research_queries)" in source
    assert "stored_search_failed = await bounded_initial_index_search()" in source
    snapshot = source.index("snapshot_task = group.create_task(search_cgfp_index())")
    neon = source.index("stored_search_failed = await bounded_initial_index_search()")
    live = source.index("official_result = await search_official_pillars_with_deadline(snapshot_task=snapshot_task)")
    assert snapshot < neon < live
    assert "bounded_initial_index_search()" in source
    assert "initial_document_queries, stored_by_query, include_vector=True" in source
    assert "timeout=JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS" in source
    assert "additional_document_queries = [" in source
    assert "additional_document_queries, stored_by_query, include_vector=False" in source
    assert "refine_official_sources(), refine_indexed_sources()" in source
    assert "select_multi_source_chunks(" in source
