"""Oracle harness contract: tests use synthetic versions, never legal certification."""
import hashlib
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def diagnostic(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("juris_oracle_diagnostic")


@pytest.fixture
def case_record():
    # Synthetic text digest, expressly not a stored decision or a legal ruling.
    case = json.loads((ROOT / "docs/quality/jurisprudence_oracle_pilot_v1.json").read_text(
        encoding="utf-8"
    ))["cases"][0]
    excerpt = "Le tribunal examine le régime indemnitaire et les conditions de maintien de la prime collective."
    full_text = "Motifs de test. " + excerpt + " Fin du texte de test."
    case = {**case, "judicial_reasoning_excerpt": excerpt,
            "text_sha256": hashlib.sha256(full_text.encode()).hexdigest()}
    record = {
        "source_id": case["source_id"], "official_number": case["official_number"],
        "text_sha256": case["text_sha256"], "version_id": case["version_id"],
        "source_key": "JUSTICE_ADMIN_OPEN_DATA", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "document_kind": "ADMIN_CASELAW",
        "signature_date": case["signature_date"], "stored_scope": case["scope"],
        "full_text": full_text,
    }
    return case, record


def test_replay_preserves_scope_and_accepts_literal_evidence(diagnostic, case_record):
    case, record = case_record
    source = diagnostic.build_source(case, record)
    replay = diagnostic.fixed_replay(case, source)
    assert replay["citable"] is True
    assert replay["accepted"] == 1
    assert not replay["rejections"]


def test_scope_oracle_does_not_modify_original_metadata(diagnostic, case_record):
    case, record = case_record
    case = {**case, "scope": "GENERAL_PUBLIC_SERVICE"}
    record = {**record, "stored_scope": "GENERAL_PUBLIC_SERVICE"}
    stored = diagnostic.build_source(case, record)
    corrected = diagnostic.build_source(case, record, qualify_oracle=True)
    assert diagnostic.fixed_replay(case, stored)["accepted"] == 0
    assert diagnostic.fixed_replay(case, corrected)["accepted"] == 1
    assert record["stored_scope"] == "GENERAL_PUBLIC_SERVICE"


@pytest.mark.parametrize("change", ["full_text", "version_id", "source_registry_status", "stored_scope"])
def test_changed_provenance_refuses_oracle(diagnostic, case_record, change):
    case, record = case_record
    with pytest.raises(ValueError):
        diagnostic.build_source(case, {**record, change: "changed"})


@pytest.mark.asyncio
async def test_live_synthesis_without_provider_is_not_success(diagnostic, case_record, monkeypatch):
    case, record = case_record

    async def unavailable(**kwargs):
        return None

    monkeypatch.setattr(diagnostic, "analyze_question", unavailable)
    trace = await diagnostic.live_trial(case, diagnostic.build_source(case, record),
                                        stage="SYNTHESIS", trial=1)
    assert trace["status"] == "PROVIDER_NOT_CONFIGURED"
    assert "evidence_validation" not in trace

@pytest.fixture
def regulatory_records(diagnostic):
    # Synthetic records exercise the harness only; not source verification.
    rows = []
    for identifier, number, kind, anchor, _ in diagnostic.REGULATORY_SPECS:
        text = ("Le comité social territorial est saisi pour avis : 17° " + anchor + "."
                if kind == "LEGIFRANCE_API" else
                "L'organe délibérant de la collectivité " + anchor + ".")
        rows.append({
            "source_id": identifier, "source_type": kind, "article": number,
            "official_number": number, "title": "Texte synthétique de test",
            "full_text": text, "version_status": "IN_FORCE",
            "applicability_verified_for_date": True,
            "raw_version_payload": {
                "requested_date": diagnostic.REGULATORY_DATE.isoformat(),
                "matching_consulted_id": identifier,
                "api_method": "/consult/getArticle" if kind == "LEGIFRANCE_API" else "/consult/legiPart",
            },
        })
    return rows


def test_multisource_fixed_replay_retains_both_independent_rules(diagnostic, regulatory_records):
    sources = [diagnostic.regulatory_source(spec, row)[0]
               for spec, row in zip(diagnostic.REGULATORY_SPECS, regulatory_records)]
    claims = diagnostic.regulatory_claims(sources)
    payload = {"claims": claims, "uncovered_axes": []}
    transmitted = {s["source_id"]: s["full_text"] for s in sources}
    checked = diagnostic.check_regulatory_claims(payload, sources, transmitted)
    assert len(checked["claims"]) == 2, checked["invalid_claims"]
    assert checked["uncovered_axes"] == []
    # Swapping the first source cannot be rescued by the presence of the right text elsewhere.
    swapped = {**claims[0], "source_id": sources[1]["source_id"]}
    rejected = diagnostic.check_regulatory_claims(
        {"claims": [swapped, claims[1]]}, sources, transmitted)
    assert len(rejected["claims"]) == 1
    assert rejected["claims"][0]["source_id"] == sources[1]["source_id"]


def test_regulatory_source_requires_identity_date_status_and_frozen_digest(diagnostic, regulatory_records):
    spec, row = diagnostic.REGULATORY_SPECS[0], regulatory_records[0]
    _, digest = diagnostic.regulatory_source(spec, row)
    for altered in (
        {**row, "source_id": "wrong"},
        {**row, "version_status": "UNKNOWN", "applicability_verified_for_date": False},
        {**row, "raw_version_payload": {**row["raw_version_payload"], "requested_date": "2025-01-01"}},
        {**row, "full_text": row["full_text"] + " Tampered."},
    ):
        with pytest.raises(ValueError):
            diagnostic.regulatory_source(spec, altered, expected_digest=digest)


@pytest.mark.parametrize("marker", ["[...]", "(...)", "[…]", "(…)"])
def test_ellipsis_candidate_only_uses_literal_ordered_unique_spans(marker):
    from app.ai_provider import _ellipsis_quote_candidate

    prefix = "Le comité compétent est saisi pour avis :"
    suffix = "Des projets de décision relatifs au temps de travail des agents territoriaux."
    quote = f"{prefix} {marker} {suffix}"
    short = prefix + " Autre disposition. " + suffix
    assert _ellipsis_quote_candidate(quote, short) == short
    long = prefix + " " + "Disposition intermédiaire. " * 60 + suffix
    assert _ellipsis_quote_candidate(quote, long) == suffix
    assert _ellipsis_quote_candidate(quote, suffix + " " + prefix) is None
    assert _ellipsis_quote_candidate(quote, short + " " + suffix) is None
    assert _ellipsis_quote_candidate(quote, prefix + " [Passage intermédiaire non transmis] " + suffix) is None
    assert _ellipsis_quote_candidate(quote, short.replace("territoriaux", "hospitaliers")) is None
    assert _ellipsis_quote_candidate(short, short) is None


def test_paired_ellipsis_replay_preserves_previously_accepted_claim(diagnostic, regulatory_records):
    sources = [diagnostic.regulatory_source(spec, row)[0]
               for spec, row in zip(diagnostic.REGULATORY_SPECS, regulatory_records)]
    claims = diagnostic.regulatory_claims(sources)
    prefix = "Le comité social territorial est saisi pour avis :"
    claims[0]["quote"] = prefix + " [...] " + claims[0]["quote"]
    payload = {"claims": claims, "uncovered_axes": []}
    transmitted = {s["source_id"]: s["full_text"] for s in sources}
    old, new, repaired = diagnostic.compare_ellipsis_candidates(payload, sources, transmitted)
    assert len(old["claims"]) == 1
    assert len(new["claims"]) == 2, new["invalid_claims"]
    assert repaired == [0]
    assert "[...]" in payload["claims"][0]["quote"]
    assert old["claims"][0] == new["claims"][1]


def test_runtime_ellipsis_fallback_preserves_valid_citations_and_claim_fields():
    from copy import deepcopy
    from app.ai_provider import _recover_unrepaired_ellipses

    head = "L'autorité territoriale consulte le comité :"
    tail = "Les projets relatifs à la durée du travail sont examinés."
    text = head + " Une disposition intermédiaire. " + tail
    wire = [{"identifiant_source": "D1", "admissible_pour_citation": True, "extrait": text}]
    payload = {"claims": [
        {"text": "Une règle à vérifier.", "source_id": "D1", "quote": head + " [...] " + tail,
         "condition": "le projet est soumis au comité", "axis": "AXE_1", "depends_on": []},
        {"text": "Une autre règle.", "source_id": "D1", "quote": tail},
        {"text": "Une règle non citable.", "source_id": "D2", "quote": head + " (...) " + tail},
    ], "uncovered_axes": []}
    original = deepcopy(payload)
    assert _recover_unrepaired_ellipses(payload, wire) == 1
    assert payload["claims"][0] == {**original["claims"][0], "quote": text}
    assert payload["claims"][1:] == original["claims"][1:]
    assert payload["uncovered_axes"] == original["uncovered_axes"]
    assert _recover_unrepaired_ellipses(payload, wire) == 0
    assert _recover_unrepaired_ellipses(original, wire * 2) == 0


def test_runtime_ellipsis_fallback_disabled_by_default():
    from app.config import Settings

    assert Settings.model_fields["juris_literal_ellipsis_repair_enabled"].default is False


def test_groq_compact_pilot_preserves_all_wire_values(diagnostic):
    import copy

    compact = importlib.import_module("juris_groq_compact_diagnostic")
    wire = {
        "question_actuelle": diagnostic.REGULATORY_QUESTION,
        "employeur": "NATIONAL",
        "contexte_questions_utilisateur": [],
        "qualification_juridique_pre_recherche": {"axes_recherche_documentaire": ["AXE_1", "AXE_2"]},
        "extraits_documentaires_valides": [
            {"type_source": "LEGIFRANCE_API", "extrait": "Texte A. Exception : sauf disposition contraire.",
             "identifiant_source": "A", "admissible_pour_citation": True, "valide_du": "2026-01-01"},
            {"type_source": "LEGIFRANCE_LODA", "extrait": "Texte B. Disposition complémentaire.",
             "identifiant_source": "B", "admissible_pour_citation": True, "valide_au": None},
        ],
    }
    payload = {"model": "configured", "messages": [
        {"role": "system", "content": "Instruction initiale." * 300},
        {"role": "user", "content": json.dumps(wire, ensure_ascii=False)},
    ]}
    original = copy.deepcopy(payload)
    result = compact.compact_payload(payload)
    assert payload == original
    assert json.loads(result["messages"][1]["content"]) == wire
    assert result["model"] == payload["model"]
    assert len(result["messages"][0]["content"]) < len(payload["messages"][0]["content"])
    for changed in (
        {**wire, "question_actuelle": "Dossier individuel"},
        {**wire, "employeur": "LOCAL"},
        {**wire, "contexte_questions_utilisateur": [{"content": "Historique"}]},
        {**wire, "extraits_documentaires_valides": [
            wire["extraits_documentaires_valides"][0], {"type_source": "PERSONAL_DOCUMENT"},
        ]},
    ):
        with pytest.raises(ValueError):
            compact.compact_payload({**payload, "messages": [
                payload["messages"][0], {"role": "user", "content": json.dumps(changed)},
            ]})
