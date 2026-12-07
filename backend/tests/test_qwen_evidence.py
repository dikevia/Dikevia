"""Synthetic tests of request-local source binding; no legal certification."""
import hashlib

import pytest

from app import qwen_evidence as q


def source(id="CORPUS_VERSION_fixture", axis="temps"):
    text = "Le tribunal examine les conditions de maintien de la prime collective."
    return {
        "source_id": id, "source_type": "OTHER_OFFICIAL",
        "source_key": "JUSTICE_ADMIN_OPEN_DATA", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "document_kind": "ADMIN_CASELAW",
        "official_source": True, "content_kind": "FULL_TEXT",
        "version_id": id, "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "full_text": text, "excerpt": text, "analysis_eligible": True,
        "public_service_scope": "FPT", "signature_date": "2026-11-03",
        "temporal_status": "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "research_axis_matches": [axis],
    }


def test_wire_preserves_exact_source_without_internal_identifiers():
    s = source()
    packet = q.build_packet([s], ["temps"])
    assert packet.wire() == [{"id": "P1", "text": s["excerpt"], "axes": ["A1"]}]
    s["excerpt"] = "modified"
    assert packet.wire()[0]["text"] != s["excerpt"]


@pytest.mark.parametrize("change", [
    {"source_type": "LOCAL_DOCUMENT"}, {"raw_metadata": {"private_test_only": True}},
    {"organization_id": "tenant"}, {"transfer_status": "TRANSMITTED_FOR_THIS_REQUEST"},
    {"public_service_scope": "GENERAL_PUBLIC_SERVICE"}, {"text_sha256": "0" * 64},
    {"excerpt": "A fabricated passage not in the original document."},
    {"reference_role": "PERSONAL_CONTEXT_ONLY"}, {"source_registry_status": "UNVERIFIED"},
])
def test_excludes_ineligible_or_nonpublic_sources(change):
    assert not q.build_packet([{**source(), **change}], ["temps"]).evidence


def test_duplicate_ids_rejected_even_if_other_copy_private():
    s = source()
    assert not q.build_packet([s, {**s, "private_test_only": True}], ["temps"]).evidence


def test_prefers_distinct_axes_and_preserves_input():
    a, b, c = source("source_A", "a"), source("source_B", "a"), source("source_C", "b")
    packet = q.build_packet([a, b, c], ["a", "b"])
    assert [e.source["source_id"] for e in packet.evidence] == ["source_A", "source_C"]
    assert a["research_axis_matches"] == ["a"]


@pytest.mark.parametrize("change", [
    {"preuve": "P3"}, {"axe": "A2"}, {"reponse": "non documente"},
    {"citation": "invented"}, {"reponse": "x"},
])
def test_invalid_candidate_never_reaches_validator(monkeypatch, change):
    packet = q.build_packet([source()], ["temps"])
    def forbidden(*args, **kwargs):
        pytest.fail("Invalid candidate reached validator")
    monkeypatch.setattr(q, "validate_claim_evidence", forbidden)
    result = q.validate_candidate(packet, {
        "reponse": "Le tribunal examine les conditions de maintien de la prime collective.",
        "preuve": "P1", "axe": "A1", **change,
    })
    assert not result["claims"]
    assert result["entailment_status"] == "NOT_RUN"


def test_original_excerpt_is_used_and_entailment_still_pending():
    s = source()
    packet = q.build_packet([s], ["temps"])
    result = q.validate_candidate(packet, {
        "reponse": s["excerpt"], "preuve": "P1", "axe": "A1",
    })
    assert len(result["claims"]) == 1
    assert result["claims"][0]["source_id"] == s["source_id"]
    assert result["claims"][0]["quote"] == s["excerpt"]
    assert result["entailment_status"] == "NOT_RUN"
