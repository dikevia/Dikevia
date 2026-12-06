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
