"""Regression coverage for experimental adapters isolated from the legal pipeline."""
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import gemma_nlu, solon_rag_benchmark


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,mode,founder,private", [
    (False, "GEMMA", True, False),
    (True, None, True, False),
    (True, "GEMMA", False, False),
    (True, "GEMMA", True, True),
])
async def test_gemma_inactive_or_private_never_calls_worker(monkeypatch, enabled, mode, founder, private):
    request = SimpleNamespace(
        employer="NATIONAL", public_service="FPT", collectivity_id=None,
        conversation_id=None, local_document_ids=["private"] if private else [],
        confirm_local_document_ai_transfer=False, facts_date=None, facts_start_date=None,
        facts_end_date=None, situation_ongoing=False,
    )
    worker = AsyncMock()
    monkeypatch.setattr(gemma_nlu, "gemma_queue", worker)
    result = await gemma_nlu.request_research_advice(
        request=request, solon_benchmark_mode=mode, enabled=enabled,
        founder_cross_encoder_access=founder, history=[], allow_local_documents=False,
        additional_local_sources=[], personal_user_id=None, contextual_question="Question",
        current_question="Question", personal_phone_models=False, is_followup=False,
        legal_context={}, optional_ai_budget=lambda cap: cap, solon_metrics={},
        request_id="test", logger=logging.getLogger(__name__), short_budget=lambda: False,
    )
    assert result is None
    assert worker.mock_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,mode,founder", [
    (False, "ON", True), (True, None, True), (True, "ON", False), (True, "OFF", True),
])
async def test_solon_inactive_modes_preserve_sources(monkeypatch, enabled, mode, founder):
    rank = AsyncMock()
    monkeypatch.setattr(solon_rag_benchmark, "rerank_public_benchmark", rank)
    sources = [{"source_id": "public"}]
    result = await solon_rag_benchmark.apply_experimental_ranking(
        sources, enabled=enabled, solon_benchmark_mode=mode, founder_cross_encoder_access=founder,
        request=None, history=[], current_period_provided=False, contextual_question="Question",
        current_question="Question", additional_local_sources=[], personal_sources=[],
        private_bip_cards=[], personal_phone_models=False, is_followup=False, lookup=None,
        pipeline_started_at=0, pipeline_work_limit=120, generation_timeout=30, entailment_timeout=20,
        solon_metrics={}, request_id="test", logger=logging.getLogger(__name__),
    )
    assert result is sources
    rank.assert_not_awaited()
