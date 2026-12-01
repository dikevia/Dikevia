"""Juris must not exhaust the 65s request on optional model-based stages."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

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
    assert "timeout=JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS" in source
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
