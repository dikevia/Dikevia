import hashlib

import pytest

from app.solon_public_evidence import isolation_failures, stored_public_passage


CHECKS = dict(national=True, fpt=True, no_history=True, no_facts_period=True,
              same_question=True, no_collectivity=True, no_document_ids=True,
              no_transfer=True, no_additional_sources=True, no_personal_sources=True)


def test_isolation_all_clear():
    assert isolation_failures(**CHECKS) == ()


@pytest.mark.parametrize("key,label", zip(CHECKS, (
    "EMPLOYER", "VERSANT", "HISTORY", "FACTS_PERIOD", "CONTEXT_CHANGED",
    "COLLECTIVITY", "DOCUMENT_IDS", "TRANSFER_CONSENT", "ADDITIONAL_LOCAL", "PERSONAL_SOURCES",
)))
def test_isolation_individual_failure(key, label):
    assert isolation_failures(**dict(CHECKS, **{key: False})) == (label,)


def test_multiple_failures():
    assert isolation_failures(**dict(CHECKS, no_history=False, no_personal_sources=False)) == ("HISTORY", "PERSONAL_SOURCES")


def public_source():
    text = "Texte réglementaire public vérifié. " * 100
    return dict(source_type="LEGIFRANCE_LODA", raw_metadata={}, full_text=text,
                text_sha256=hashlib.sha256(text.encode()).hexdigest(), excerpt=text[:1800])


def test_public_passage_bounded():
    source = public_source()
    assert stored_public_passage(source, lambda _: True) == source["full_text"][:1200]


def test_reject_unverified():
    assert stored_public_passage(public_source(), lambda _: False) is None


@pytest.mark.parametrize("overrides", [
    {"source_type": "PERSONAL_DOCUMENT"}, {"source_type": "LOCAL_DOCUMENT"},
    {"raw_metadata": {"private_test_only": True}}, {"private_test_only": True},
    {"raw_metadata": {"private_test_only": "true"}}, {"raw_metadata": None},
    {"transfer_status": "TRANSMITTED_FOR_THIS_REQUEST"},
    {"reference_role": "PERSONAL_CONTEXT_ONLY"}, {"reference_role": "FACTUAL_CONTEXT_ONLY"},
    {"text_sha256": "0" * 64}, {"text_sha256": None}, {"full_text": "Texte altéré"},
    {"excerpt": "Texte confidentiel " * 20}, {"excerpt": "Texte"},
])
def test_reject_unsafe_source(overrides):
    assert stored_public_passage(dict(public_source(), **overrides), lambda _: True) is None
