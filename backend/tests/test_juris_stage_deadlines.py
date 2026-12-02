"""Juris must not exhaust the 65s request on optional model-based stages."""

import asyncio
from pathlib import Path

import pytest

import app.orchestrator as orchestrator


@pytest.mark.asyncio
async def test_semantic_too_slow_preserves_deterministic_relevance(monkeypatch):
    async def stalled_model(**kwargs):
        await asyncio.sleep(0.08)
        return {"source-a": "IRRELEVANT"}

    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", stalled_model)
    monkeypatch.setattr(
        orchestrator, "JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS", 0.01,
    )
    sources = [{
        "source_id": "source-a",
        "source_type": "LEGIFRANCE_API",
        "title": "Article relatif aux accidents de service",
        "content_kind": "FULL_TEXT",
        "text": "L'accident de service, la chute et les fonctions de l'agent.",
        "research_axis_relevant": True,
    }]
    await asyncio.wait_for(
        orchestrator.apply_semantic_source_relevance(
            question="J'ai chuté au travail, que faire ?",
            research_axes=["accident de service"],
            sources=sources,
        ),
        timeout=0.06,
    )
    assert sources[0]["research_axis_relevant"] is True
    assert sources[0].get("semantic_relevance") != "IRRELEVANT"


def test_juris_stage_budgets_leave_time_for_documentary_fallback():
    assert orchestrator.JURIS_PIPELINE_WORK_BUDGET_SECONDS < (
        orchestrator.CHAT_REQUEST_DEADLINE_SECONDS
    )
    assert orchestrator.JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS < (
        orchestrator.PISTE_SEARCH_TIMEOUT_SECONDS
    )
    assert orchestrator.JURIS_AI_GENERATION_TIMEOUT_SECONDS <= 20
    assert orchestrator.JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS <= 12


def test_concurrent_retrieval_and_ai_boundaries_have_explicit_timeouts():
    source = (
        Path(__file__).resolve().parents[1] / "app" / "orchestrator.py"
    ).read_text(encoding="utf-8")
    assert "bounded_initial_index_search()" in source
    assert "search_official_pillars_with_deadline(cgfp_article_queries)" in source
    assert "JURIS_NEON_RETRIEVAL_TIMEOUT" in source
    assert "timeout=JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS" in source
    assert "remaining_budget=remaining_stage_budget(JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS)" in source
    assert "timeout=generation_budget" in source
    assert "timeout=entailment_budget" in source
    assert "JURIS_TURN_DURATION" in source


@pytest.mark.asyncio
async def test_semantic_success_still_accepts_direct_verdict(monkeypatch):
    async def fast_model(**kwargs):
        return {"source-b": "DIRECT"}

    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", fast_model)
    sources = [{
        "source_id": "source-b",
        "source_type": "LEGIFRANCE_API",
        "title": "Accident de service",
        "content_kind": "FULL_TEXT",
        "text": "Les accidents de service",
        "research_axis_relevant": True,
    }]
    await orchestrator.apply_semantic_source_relevance(
        question="Un accident de service",
        research_axes=["accident de service"],
        sources=sources,
    )
    assert sources[0]["research_axis_relevant"] is True
    assert sources[0].get("semantic_relevance") == "DIRECT"


def test_generation_source_budget_preserves_each_independent_axis_and_private_facts():
    axes = ["accident de service", "congé maladie", "procédure déclaration"]
    sources = []
    for index in range(24):
        axis = axes[index % len(axes)]
        sources.append({
            "source_id": f"legal-{index}",
            "research_axis_matches": [axis],
            "claim_eligible": True,
        })
    sources.append({
        "source_id": "consented-facts",
        "claim_eligible": False,
        "transfer_status": "TRANSMITTED_FOR_THIS_REQUEST",
    })
    chosen = orchestrator._bound_generation_sources(sources, axes, limit=9)
    assert len(chosen) == 9
    assert {axis for item in chosen for axis in item.get("research_axis_matches", [])} == set(axes)
    assert any(item["source_id"] == "consented-facts" for item in chosen)
    assert len({item["source_id"] for item in chosen}) == len(chosen)


def test_generation_source_budget_is_stable_when_under_limit():
    sources = [
        {"source_id": "one", "claim_eligible": True},
        {"source_id": "two", "claim_eligible": False},
    ]
    assert orchestrator._bound_generation_sources(sources, [], limit=12) == sources


@pytest.mark.asyncio
async def test_exhausted_pipeline_budget_skips_optional_semantic_call(monkeypatch):
    async def forbidden_model(**kwargs):
        pytest.fail("No provider request is needed after the work budget expires")

    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", forbidden_model)
    source = {"source_id": "article", "research_axis_relevant": True}
    await orchestrator.apply_semantic_source_relevance(
        question="Quels sont les droits de cet agent ?",
        research_axes=[],
        sources=[source],
        remaining_budget=0,
    )
    assert source["research_axis_relevant"] is True
