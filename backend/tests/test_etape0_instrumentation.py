"""Étape 0 — observabilité des rejets documentaires.

Ces tests vérifient que l'instrumentation (codes, classes, compteurs) n'altère aucune
décision d'admission et qu'elle ne contient que des codes machine et des entiers.
"""
import hashlib
import json
import re
from pathlib import Path

import pytest

import app.legal_assurance as la

TEXT = (
    "L'autorité territoriale organise le service et veille à la protection "
    "de la santé et de la sécurité des agents dans les conditions prévues par les textes."
)
CLAIM = "L'autorité territoriale veille à la santé et à la sécurité des agents."


def _doc(**overrides):
    source = {
        "source_type": "LEGIFRANCE_API", "source_id": "LEGIARTI000000000123",
        "article": "L123-4", "title": "Titre public de test",
        "text": TEXT, "excerpt": TEXT, "content_kind": "FULL_TEXT",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "public_service_scope": "FPT",
        "analysis_eligible": True, "official_source": True,
        "citation_integrity": {"valid": True},
    }
    source.update(overrides)
    return source


def _decision(**overrides):
    source = {
        "source_type": "LEGIFRANCE_CETAT_FULL_TEXT", "source_id": "CETATEXT000000000001",
        "document_kind": "ADMIN_CASELAW", "title": "Décision de test",
        "text": TEXT, "excerpt": TEXT, "content_kind": "FULL_TEXT",
        "temporal_status": "DECISION_AVAILABLE_BY_REQUESTED_DATE",
        "public_service_scope": "COMMON_PUBLIC_SERVICE",
        "analysis_eligible": True, "official_source": True,
        "citation_integrity": {"valid": True},
    }
    source.update(overrides)
    return source


def _versioned(**overrides):
    source = _doc(
        source_type="LEGIFRANCE_LODA", source_id="CORPUS_VERSION_12345678",
        version_id="12345678-1234-4234-8234-123456789012",
        source_version_id="LEGIARTI000000000123", version_key="2024-01-01",
        text_sha256=hashlib.sha256(TEXT.encode("utf-8")).hexdigest(), full_text=TEXT,
        citation_integrity={"valid": True, "text_hash_verified": True},
    )
    source.update(overrides)
    return source


def _local(**overrides):
    source = {
        "source_type": "LOCAL_DOCUMENT", "source_id": "LOCAL-DOC-0001",
        "title": "Document local de test", "text": TEXT, "excerpt": TEXT,
        "content_kind": "FULL_TEXT", "temporal_status": "VERIFIED_APPLICABLE",
        "validation_status": "VERIFIED_APPLICABLE",
        "citation_integrity": {"valid": True},
    }
    source.update(overrides)
    return source


BASES = [_doc, _decision, _versioned, _local]

REJECTION_CASES = [
    ("source_not_a_record", lambda: None),
    ("source_id_missing", lambda: _doc(source_id="")),
    ("citation_integrity_invalid", lambda: _doc(citation_integrity={"valid": False})),
    ("version_hash_malformed", lambda: _versioned(text_sha256="zz")),
    ("version_full_text_missing", lambda: _versioned(full_text="")),
    ("version_hash_mismatch", lambda: _versioned(text_sha256="0" * 64)),
    ("version_hash_flag_not_set",
     lambda: _versioned(citation_integrity={"valid": True, "text_hash_verified": False})),
    ("version_excerpt_not_in_full_text",
     lambda: _versioned(excerpt="Extrait fabriqué qui ne figure pas dans le texte haché.")),
    ("search_result_not_full_text", lambda: _doc(source_type="LEGIFRANCE_CETAT_SEARCH")),
    ("snapshot_not_fallback_evidence", lambda: _doc(source_type="CGFP_SNAPSHOT")),
    ("metadata_only", lambda: _doc(content_kind="METADATA")),
    ("context_only_not_citable", lambda: _doc(reference_role="BASELINE_CONTEXT_ONLY")),
    ("context_only_not_citable", lambda: _doc(claim_eligible=False)),
    ("analysis_excluded", lambda: _doc(analysis_eligible=False)),
    ("analysis_eligibility_unconfirmed", lambda: _doc(analysis_eligible=None)),
    ("public_service_scope_missing", lambda: _doc(public_service_scope="")),
    ("public_service_scope_unconfirmed", lambda: _doc(public_service_scope="SCOPE_TO_VERIFY")),
    ("public_service_scope_excluded", lambda: _doc(public_service_scope="FPE")),
    ("decision_posterior_to_facts",
     lambda: _decision(temporal_status="DECISION_POSTERIOR_TO_FACTS")),
    ("temporal_scope_incomplete", lambda: _decision(temporal_status="TEMPORAL_SCOPE_INCOMPLETE")),
    ("temporal_status_not_eligible", lambda: _decision(temporal_status="STATUT_INCONNU")),
    ("local_document_not_validated", lambda: _local(validation_status="COLLECTED_UNVERIFIED")),
    ("official_source_not_registered", lambda: _decision(source_type="OTHER_OFFICIAL")),
    ("source_not_official",
     lambda: _decision(source_type="SOURCE_INCONNUE", official_source=False)),
    ("evidence_text_too_short", lambda: _decision(text="court", excerpt="court")),
]


@pytest.mark.parametrize("make", BASES, ids=lambda make: make.__name__)
def test_reference_sources_are_admitted_and_counted(make):
    trace = {}
    eligible, reservations = la.prepare_claim_sources([make()], "FPT", trace=trace)
    assert len(eligible) == 1 and reservations == []
    assert (trace["offered"], trace["eligible"]) == (1, 1)
    assert dict(trace["rejections"]) == {}


@pytest.mark.parametrize(
    ("code", "make"), REJECTION_CASES,
    ids=[f"{code}-{index}" for index, (code, _) in enumerate(REJECTION_CASES)],
)
def test_each_rejection_carries_exactly_one_explicit_code(code, make):
    trace = {}
    eligible, _ = la.prepare_claim_sources([make()], "FPT", trace=trace)
    assert eligible == {}
    assert dict(trace["rejections"]) == {code: 1}
    assert (trace["offered"], trace["eligible"]) == (1, 0)
    assert code in la.REJECTION_CLASS_BY_CODE


def test_temporal_reservation_is_kept_and_counted(monkeypatch):
    monkeypatch.setattr(la, "assess_temporal_applicability",
                        lambda source: {"required": True, "applicable": False, "reason": "non démontrée"})
    trace = {}
    eligible, reservations = la.prepare_claim_sources([_doc()], "FPT", trace=trace)
    assert eligible == {}
    assert [item["reason"] for item in reservations] == ["non démontrée"]
    assert dict(trace["rejections"]) == {"temporal_applicability_unproven": 1}


def test_unverified_stored_normative_version_is_counted(monkeypatch):
    monkeypatch.setattr(la, "is_verified_stored_normative_version", lambda source: False)
    trace = {}
    eligible, _ = la.prepare_claim_sources([_doc(source_type="LEGIFRANCE_LEGI")], "FPT", trace=trace)
    assert eligible == {}
    assert dict(trace["rejections"]) == {"normative_version_not_verified": 1}


def test_trace_never_changes_the_admission_decision_and_accounts_for_every_source():
    batch = [make() for _, make in REJECTION_CASES] + [make() for make in BASES]
    # Un générateur est consommé une seule fois : le comptage ne doit pas le vider.
    plain = la.prepare_claim_sources(list(batch), "FPT")
    trace = {}
    traced = la.prepare_claim_sources(iter(batch), "FPT", trace=trace)
    def summary(result):
        return (
            {key: [entry["normalized_evidence"] for entry in entries] for key, entries in result[0].items()},
            result[1],
        )
    assert summary(plain) == summary(traced)
    assert trace["offered"] == len(batch)
    assert trace["offered"] == trace["eligible"] + sum(trace["rejections"].values())
    assert set(trace["rejections"]) <= set(la.REJECTION_CLASS_BY_CODE)


def test_relevance_signal_separates_potential_losses_from_expected_guards():
    relevant = _doc(public_service_scope="", research_axis_matches=["A1"])
    irrelevant = _doc(public_service_scope="")
    guarded = _doc(content_kind="METADATA", research_axis_relevant=True)
    trace = {}
    la.prepare_claim_sources([relevant, irrelevant, guarded], "FPT", trace=trace)
    assert dict(trace["rejections"]) == {"public_service_scope_missing": 2, "metadata_only": 1}
    # Seule une preuve incomplète portant un signal de pertinence est une perte potentielle ;
    # une garde (metadata_only) n'en est pas une, même pertinente.
    assert dict(trace["relevant_rejections"]) == {"public_service_scope_missing": 1}


def test_rejection_code_never_returns_a_free_text_suffix():
    assert la.rejection_code("claim_3:quote_not_exactly_found_in_source") == "quote_not_exactly_found_in_source"
    assert la.rejection_code("research_axis_marked_both_covered_and_uncovered:Libellé sensible") == (
        "research_axis_marked_both_covered_and_uncovered"
    )
    assert la.rejection_code("claims_beyond_limit_ignored:2") == "claims_beyond_limit_ignored"
    assert la.rejection_code("claim_0:Code Invalide") is None
    assert la.rejection_code("Libellé libre") is None


def test_summary_counts_classes_and_ignores_non_integer_counts():
    summary = la.summarize_rejection_codes({
        "metadata_only": 2, "invalid_quote": 1, "code_inconnu": 3, "scope": 0, "bad": True,
    })
    assert summary == {
        "by_class": {"DEFAUT_MECANIQUE": 1, "GARDE": 2, "INCONNU": 3},
        "potential_loss": 1,
    }


def test_every_emitted_rejection_code_is_classified():
    source = Path(la.__file__).read_text(encoding="utf-8")
    emitted = set(re.findall(r'claim_\{index\}:([a-z_]+)', source))
    emitted |= set(re.findall(r'reject\("([a-z_]+)"', source))
    emitted |= set(re.findall(r'scope_code = "([a-z_]+)"', source))
    emitted |= set(re.findall(r'return "(version_[a-z_]+)"', source))
    emitted |= set(re.findall(r'invalid\.append\("([a-z_]+)"\)', source))
    emitted |= set(re.findall(r'f"(research_axis_marked_both_covered_and_uncovered|claims_beyond_limit_ignored):\{', source))
    emitted |= set(re.findall(r'\["(structured_claims_missing_or_invalid)"\]', source))
    assert emitted, "aucun code de rejet détecté : motif de recherche à revoir"
    assert emitted <= set(la.REJECTION_CLASS_BY_CODE), sorted(emitted - set(la.REJECTION_CLASS_BY_CODE))
    assert set(la.REJECTION_CLASS_BY_CODE.values()) <= {"GARDE", "PREUVE_INCOMPLETE", "DEFAUT_MECANIQUE"}


# --- Niveau validate_claim_evidence (nécessite le module complet du dépôt) -------------

def _claim_payload(source_id="LEGIARTI000000000123"):
    return {"claims": [{"text": CLAIM, "source_id": source_id, "quote": TEXT}]}


def test_claim_validation_exposes_source_admission_without_changing_validity():
    result = la.validate_claim_evidence(_claim_payload(), [_doc()], audit_sources=True)
    assert result["valid"] is True and result["claim_count"] == 1
    assert result["source_admission"] == {
        "offered": 1, "eligible": 1, "rejections": {}, "by_class": {},
        "relevant_rejections": {}, "relevant_potential_loss": 0,
    }


def test_claim_validation_reports_the_source_rejection_behind_a_rejected_claim():
    source = _doc(public_service_scope="SCOPE_TO_VERIFY", research_axis_relevant=True)
    result = la.validate_claim_evidence(_claim_payload(), [source], audit_sources=True)
    assert result["valid"] is False
    assert result["invalid_claims"] == ["claim_0:source_missing_ineligible_or_ambiguous"]
    assert result["source_admission"]["rejections"] == {"public_service_scope_unconfirmed": 1}
    assert result["source_admission"]["relevant_potential_loss"] == 1


def test_source_admission_contains_only_codes_and_integers():
    secret = "TITRE-ET-AXE-A-NE-JAMAIS-JOURNALISER"
    source = _doc(
        title=secret, text=secret + " " + TEXT, excerpt=secret + " " + TEXT,
        public_service_scope="", research_axis_matches=[secret],
    )
    result = la.validate_claim_evidence(_claim_payload(), [source], required_axes=[secret], audit_sources=True)
    audit = result["source_admission"]
    assert secret not in json.dumps(audit, ensure_ascii=False)
    for key in (*audit["rejections"], *audit["by_class"], *audit["relevant_rejections"]):
        assert re.fullmatch(r"[A-Za-z_]+", key)
    for key in ("offered", "eligible", "relevant_potential_loss"):
        assert type(audit[key]) is int


def test_admission_audit_is_opt_in_and_preserves_claim_result():
    payload = _claim_payload()
    sources = [_doc()]
    baseline = la.validate_claim_evidence(payload, sources)
    traced = la.validate_claim_evidence(payload, sources, audit_sources=True)
    assert "source_admission" not in baseline
    assert traced.pop("source_admission")["eligible"] == 1
    assert traced == baseline
