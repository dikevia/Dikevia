from types import SimpleNamespace

import pytest

from app.solon_explicit import parse_benchmark, public_scope_allowed


QUESTION = "Question publique ?"


@pytest.mark.parametrize("mode", ["ON", "OFF"])
def test_explicit_mode(mode):
    assert parse_benchmark(f"SOLON {mode}: {QUESTION}", (QUESTION,)) == (mode, QUESTION)


def test_normal_question_unchanged():
    assert parse_benchmark(QUESTION, (QUESTION,)) == (None, QUESTION)


@pytest.mark.parametrize("question", ["", "Autre question", QUESTION + " Dossier privé"])
def test_no_arbitrary_text(question):
    with pytest.raises(ValueError):
        parse_benchmark("SOLON ON: " + question, (QUESTION,))


def payload(**overrides):
    return SimpleNamespace(**dict(dict(public_service="FPT", collectivity_id=None,
        conversation_id=None, local_document_ids=[], confirm_local_document_ai_transfer=False,
        facts_date=None, facts_start_date=None, facts_end_date=None, situation_ongoing=False), **overrides))


def test_public_scope():
    assert public_scope_allowed(payload())


@pytest.mark.parametrize("overrides", [dict(public_service="FPE"), dict(collectivity_id="x"),
    dict(conversation_id="x"), dict(local_document_ids=["x"]), dict(confirm_local_document_ai_transfer=True),
    dict(facts_date="2026-01-01"), dict(facts_start_date="2026-01-01"),
    dict(facts_end_date="2026-02-01"), dict(situation_ongoing=True)])
def test_private_or_temporal_context_rejected(overrides):
    assert not public_scope_allowed(payload(**overrides))


def automatic_mode(request_overrides=None, **options):
    from app.gemma_nlu import QUESTIONS
    from app.orchestrator import _automatic_public_model_mode

    request = payload(**dict(
        {"question": QUESTIONS[-1], "employer": "NATIONAL"},
        **(request_overrides or {}),
    ))
    defaults = dict(founder=True, history=[], allow_local_documents=False,
                    additional_local_sources=[], gemma_enabled=True, solon_enabled=True)
    return _automatic_public_model_mode(request, **dict(defaults, **options))


def test_ordinary_question_activates_workers_without_prefix():
    assert automatic_mode() == "AUTO"


@pytest.mark.parametrize("overrides", [
    {"question": "Question nouvelle sur la retraite"},
    {"employer": "Ville de Saint-Étienne"},
    {"collectivity_id": "x"},
    {"conversation_id": "x"},
    {"local_document_ids": ["x"]},
    {"confirm_local_document_ai_transfer": True},
    {"facts_date": "2026-01-01"},
    {"facts_start_date": "2026-01-01"},
    {"facts_end_date": "2026-02-01"},
    {"situation_ongoing": True},
])
def test_automatic_mode_never_blocks_ordinary_fpt_questions(overrides):
    assert automatic_mode(overrides) == "AUTO"


@pytest.mark.parametrize("options", [
    {"founder": False},
    {"history": [{"role": "user", "content": "personal"}]},
    {"allow_local_documents": True},
    {"additional_local_sources": [{"text": "private"}]},
    {"gemma_enabled": False},
    {"solon_enabled": False},
])
def test_automatic_mode_preserves_independent_model_availability(options):
    assert automatic_mode(**options) == "AUTO"


def test_automatic_mode_respects_versant_and_global_switches():
    assert automatic_mode({"public_service": "FPE"}) is None
    assert automatic_mode(gemma_enabled=False, solon_enabled=False) is None
