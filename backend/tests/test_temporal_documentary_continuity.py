"""Temporal uncertainty must not hide an authenticated, relevant legal quotation."""
import pytest

from app.legal_corpus import (
    is_verified_stored_normative_text,
    is_verified_stored_normative_version,
)
from app.orchestrator import _temporal_documentary_cards
from app.article_lookup import exact_temporal_cgfp_candidates, missing_direct_article_reference

PASSAGE = "Texte synthétique de test contenant une disposition à consulter sans en déduire une application individuelle."


def source(**overrides):
    record = {
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "CORPUS_VERSION_fixture",
        "source_version_id": "LEGIARTI000006207442",
        "source_key": "DILA_LEGI_OPEN_DATA",
        "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True,
        "official_source": True,
        "document_kind": "DECREE",
        "content_kind": "FULL_TEXT",
        "version_status": "IN_FORCE",
        "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "analysis_eligible": True,
        "claim_eligible": False,
        "research_axis_relevant": True,
        "semantic_relevance": "DIRECT",
        "title": "Disposition officielle — fixture",
        "full_text": PASSAGE,
        "excerpt": PASSAGE,
        "citation_integrity": {
            "valid": True,
            "text_hash_verified": True,
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
            "dila_legi_provenance_verified": True,
        },
    }
    record.update(overrides)
    return record


def test_temporal_uncertainty_preserves_text_but_not_legal_applicability():
    record = source()
    assert is_verified_stored_normative_text(record)
    assert not is_verified_stored_normative_version(record)
    cards = _temporal_documentary_cards([record], [])
    assert len(cards) == 1
    assert cards[0]["excerpt"] == PASSAGE
    assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
    assert cards[0]["temporal_status"] == "TEMPORAL_SCOPE_INCOMPLETE"
    assert "reste à confirmer" in cards[0]["temporal_explanation"]


def test_confirmed_version_keeps_existing_strict_path():
    record = source(temporal_status="IN_FORCE_ON_REQUESTED_DATE")
    assert is_verified_stored_normative_version(record)
    assert _temporal_documentary_cards([record], []) == []


@pytest.mark.parametrize("changes", [
    {"version_status": "REPEALED"},
    {"temporal_status": "NO_LONGER_IN_FORCE"},
    {"temporal_status": "NOT_YET_EFFECTIVE"},
    {"analysis_eligible": False},
    {"research_axis_relevant": False},
    {"semantic_relevance": "IRRELEVANT"},
    {"private_test_only": True},
    {"content_kind": "METADATA"},
    {"citation_integrity": {"valid": False}},
    {"citation_integrity": {"valid": True, "text_hash_verified": False,
                            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
                            "dila_legi_provenance_verified": True}},
    {"excerpt": "Passage inventé qui ne correspond pas au texte officiel."},
])
def test_temporal_reserve_does_not_bypass_other_guards(changes):
    assert _temporal_documentary_cards([source(**changes)], []) == []


def test_unknown_version_status_remains_a_documentary_lead():
    cards = _temporal_documentary_cards([source(version_status="UNKNOWN")], [])
    assert len(cards) == 1
    assert cards[0]["claim_eligible"] is False


def test_temporal_cards_respect_budget_and_already_covered_references():
    record = source()
    assert _temporal_documentary_cards([record], [], limit=0) == []
    assert _temporal_documentary_cards([record], [], covered_ids={record["source_id"]}) == []
    assert len(_temporal_documentary_cards([record, record], [])) == 1


DIRECT_QUESTION = "Que prévoit l'article L. 123-4 du CGFP ?"


def exact_cgfp(**overrides):
    record = source(document_kind="CODE", article="L123-4",
                    title="Code général de la fonction publique — article L123-4")
    record.update(overrides)
    return record


def test_exact_temporal_lookup_remains_unverified_but_can_show_literal_passage():
    record = exact_cgfp()
    missing = missing_direct_article_reference(DIRECT_QUESTION, [record])
    assert missing == "L123-4"
    cards = _temporal_documentary_cards(
        exact_temporal_cgfp_candidates(DIRECT_QUESTION, [record], missing), [],
    )
    assert len(cards) == 1
    assert cards[0]["excerpt"] == PASSAGE
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
    assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"


@pytest.mark.parametrize("changes", [
    {"article": "L123-40"},
    {"article": "L123-4 et L124-1"},
    {"title": "Code du travail — article L123-4"},
    {"document_kind": "DECREE"},
    {"source_type": "CGFP_SNAPSHOT"},
    {"version_status": "REPEALED"},
    {"temporal_status": "NOT_YET_EFFECTIVE"},
    {"private_test_only": True},
    {"citation_integrity": {"valid": False}},
    {"excerpt": "Passage inventé absent du texte authentifié."},
    {"research_axis_relevant": False},
])
def test_exact_temporal_lookup_preserves_identity_and_documentary_guards(changes):
    candidates = exact_temporal_cgfp_candidates(DIRECT_QUESTION, [exact_cgfp(**changes)], "L123-4")
    assert _temporal_documentary_cards(candidates, []) == []


@pytest.mark.parametrize("question", [
    "Que prévoit l'article L123-4 du code du travail ?",
    "Que prévoit l'article L123-4 du CGFP et l'article L124-1 ?",
    "Mon employeur enfreint l'article L123-4 du CGFP : quel recours ?",
    "Que prévoit l'article L123-4 ?",
])
def test_no_temporal_exact_lookup_when_code_or_intent_is_ambiguous(question):
    assert exact_temporal_cgfp_candidates(question, [exact_cgfp()], "L123-4") == []
