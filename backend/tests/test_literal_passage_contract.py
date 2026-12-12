"""Provider-independent literal passage transport, with fail-closed binding."""
import json

import pytest

from app.ai_provider import (
    _passage_packet, _resolve_literal_passage_ids, _literal_quote_repair_candidates,
    _generation_format, _passage_format_correction, _compact_public_synthesis,
    _groq_compact_body_size,
)
from app.config import settings

RULE = "L'agent bénéficie de la mesure sous réserve des conditions prévues."
EXCEPTION = "Toutefois, cette mesure ne s'applique pas aux stagiaires."


def row(source_id, excerpt=RULE, citable=True):
    return {"identifiant_source": source_id, "extrait": excerpt,
            "admissible_pour_citation": citable, "axes_citables": ["AXE_1"]}


def messages(rows):
    return [{"role": "system", "content": "Instructions"},
            {"role": "user", "content": json.dumps({"extraits_documentaires_valides": rows})}]


def wire(msg):
    return json.loads(msg[1]["content"])["extraits_documentaires_valides"]


def claim(source, quote, **kwargs):
    return {"text": "La mesure est soumise à des conditions.", "source_id": source,
            "quote": quote, **kwargs}


def test_resolve_exact_sent_text_preserves_claims_and_dependencies():
    original = messages([row("SOURCE_A", RULE + " " + EXCEPTION), row("SOURCE_B", EXCEPTION)])
    sent = _passage_packet(original, {"SOURCE_A": RULE})
    rows = wire(sent)
    payload = {"claims": [claim("SOURCE_A", rows[0]["passage_id"], axis="AXE_1"),
                          claim("SOURCE_B", rows[1]["passage_id"], depends_on=[0])]}
    assert _resolve_literal_passage_ids(payload, rows) == (2, 0)
    assert payload["claims"] == [claim("SOURCE_A", RULE, axis="AXE_1"),
                                 claim("SOURCE_B", EXCEPTION, depends_on=[0])]
    assert _literal_quote_repair_candidates(payload, rows) == {}
    assert wire(original)[0].get("passage_id") is None


def test_unknown_dropped_and_wrong_source_ids_cannot_be_repaired():
    rows = wire(_passage_packet(messages([row("SOURCE_A"), row("SOURCE_B", EXCEPTION)]), {}))
    a, b = rows
    payload = {"claims": [claim("SOURCE_A", b["passage_id"]),
                          claim("SOURCE_A", "JURIS_PASSAGE_999"),
                          claim("SOURCE_B", b["passage_id"])]}
    assert _resolve_literal_passage_ids(payload, [a]) == (0, 3)
    assert [c["quote"] for c in payload["claims"]] == [None, None, None]
    assert _literal_quote_repair_candidates(payload, [a]) == {}


def test_non_citable_ambiguous_and_long_rows_have_no_passage_id():
    rows = [row("DUPLICATE"), row("DUPLICATE"), row("CONTEXT", citable=False),
            row("LONG", RULE * 40), row("COMPOSITE", RULE + "[Passage non contigu]" + EXCEPTION)]
    assert wire(_passage_packet(messages(rows), {})) == rows


def test_wrong_or_unsent_literal_in_map_rejected():
    rows = wire(_passage_packet(messages([row("SOURCE_A")]), {}))
    rows[0]["passage_litteral"] = EXCEPTION
    payload = {"claims": [claim("SOURCE_A", rows[0]["passage_id"])]}
    assert _resolve_literal_passage_ids(payload, rows) == (0, 1)
    assert payload["claims"][0]["quote"] is None


def test_legacy_quote_unchanged_and_cut_window_not_offered():
    original = messages([row("SOURCE_A")])
    assert _passage_packet(original, {"SOURCE_A": RULE + EXCEPTION}, allow_whole=False) == original
    payload = {"claims": [claim("SOURCE_A", RULE)]}
    assert _resolve_literal_passage_ids(payload, wire(original)) == (0, 0)
    assert payload["claims"][0]["quote"] == RULE


def test_transport_format_recovery_accepts_identifier_without_schema_change(monkeypatch):
    monkeypatch.setattr(settings, "juris_literal_passage_contract_enabled", True)
    sent = _passage_packet(messages([row("SOURCE_A")]), {})
    passage = wire(sent)[0]["passage_id"]
    data = {"choices": [{"message": {"content": json.dumps({"claims": [claim("SOURCE_A", passage)]})}}]}
    parsed, status, _ = _generation_format(data)
    assert status == "OK"
    assert _resolve_literal_passage_ids(json.loads(parsed), wire(sent)) == (1, 0)
    assert "passage_id" in _passage_format_correction(sent)["content"]


@pytest.mark.parametrize("safe", [False, True])
def test_groq_packet_uses_same_contract_and_counts_budget(monkeypatch, safe):
    monkeypatch.setattr(settings, "juris_literal_passage_contract_enabled", True)
    monkeypatch.setattr(settings, "juris_groq_safe_compaction_enabled", safe)
    monkeypatch.setattr(settings, "juris_generation_format_recovery_enabled", True)
    monkeypatch.setattr(settings, "ai_legal_synthesis_json_schema_models", "")
    packet = {"question_actuelle": "Quel est le régime applicable ?",
              "date_de_reference_pour_la_recherche": "2026-12-12",
              "qualification_juridique_pre_recherche": {"axes_recherche_documentaire": ["AXE_1"]},
              "extraits_documentaires_valides": [row("SOURCE_A")]}
    sent = _compact_public_synthesis(packet, {"SOURCE_A": RULE}, standard=True)
    assert sent is not None and _groq_compact_body_size(sent) <= 12000
    rows = wire(sent)
    payload = {"claims": [claim("SOURCE_A", rows[0]["passage_id"])]}
    assert _resolve_literal_passage_ids(payload, rows) == (1, 0)
    assert payload["claims"][0]["quote"] == RULE


def test_preferred_id_does_not_invalidate_literal_quote_from_another_source():
    original = messages([row("SOURCE_A"), row("SOURCE_B", EXCEPTION * 25)])
    sent = _passage_packet(original, {})
    rows = wire(sent)
    assert "utilise en priorité" in sent[0]["content"]
    assert rows[0].get("passage_id") and not rows[1].get("passage_id")
    payload = {"claims": [claim("SOURCE_A", rows[0]["passage_id"]),
                          claim("SOURCE_B", EXCEPTION)]}
    assert _resolve_literal_passage_ids(payload, rows) == (1, 0)
    assert [c["quote"] for c in payload["claims"]] == [RULE, EXCEPTION]


def test_long_wire_excerpt_offers_multiple_continuous_spans_without_replacing_context():
    middle = "Disposition intermédiaire " * 60
    excerpt = RULE + "\n\n" + middle + "\n\n" + EXCEPTION
    original = messages([row("SOURCE_A", excerpt), row("SOURCE_B", citable=False)])
    rows = wire(_passage_packet(original, {"SOURCE_A": excerpt}))
    assert rows[0]["extrait"] == excerpt
    spans = rows[0]["passages_litteraux"]
    assert [part["passage_litteral"] for part in spans] == [RULE, EXCEPTION]
    assert all(part["passage_litteral"] in excerpt for part in spans)
    assert "passages_litteraux" not in rows[1]
    payload = {"claims": [claim("SOURCE_A", part["passage_id"]) for part in spans]}
    assert _resolve_literal_passage_ids(payload, rows) == (2, 0)
    assert [part["quote"] for part in payload["claims"]] == [RULE, EXCEPTION]


def test_segment_id_is_source_bound_and_duplicate_or_tampered_id_fails():
    excerpt = RULE + "\n\n" + "Disposition intermédiaire " * 60 + "\n\n" + EXCEPTION
    rows = wire(_passage_packet(messages([row("SOURCE_A", excerpt), row("SOURCE_B")]), {}))
    first, second = rows[0]["passages_litteraux"]
    payload = {"claims": [claim("SOURCE_B", first["passage_id"])]}
    assert _resolve_literal_passage_ids(payload, rows) == (0, 1)
    first["passage_litteral"] = "Une indemnité supplémentaire est toujours due."
    rows[1]["passage_id"] = second["passage_id"]
    payload = {"claims": [claim("SOURCE_A", first["passage_id"]),
                          claim("SOURCE_A", second["passage_id"])]}
    assert _resolve_literal_passage_ids(payload, rows) == (0, 2)
    assert all(part["quote"] is None for part in payload["claims"])


def test_segments_can_be_disabled_and_do_not_cross_synthetic_gap():
    from app.evidence_text import short_literal_passages
    excerpt = RULE + "\n\n" + "Disposition intermédiaire " * 60 + "\n\n" + EXCEPTION
    original = messages([row("SOURCE_A", excerpt)])
    assert _passage_packet(original, {}, segment_limit=0) == original
    assert _passage_packet(original, {}, allow_whole=False) == original
    assert short_literal_passages(excerpt + "[Passage non contigu]" + RULE) == []
    assert short_literal_passages("mot " * 400) == []


def test_long_flat_excerpt_uses_literal_sentences():
    from app.evidence_text import short_literal_passages
    long_sentence = "Une disposition " + "complémentaire " * 100 + " demeure applicable."
    excerpt = RULE + " " + long_sentence + " " + EXCEPTION
    assert short_literal_passages(excerpt) == [RULE, EXCEPTION]


def test_safe_budget_does_not_evict_sources_for_optional_segments(monkeypatch):
    monkeypatch.setattr(settings, "juris_literal_passage_contract_enabled", True)
    monkeypatch.setattr(settings, "juris_groq_safe_compaction_enabled", True)
    monkeypatch.setattr(settings, "juris_generation_format_recovery_enabled", True)
    monkeypatch.setattr(settings, "ai_legal_synthesis_json_schema_models", "")
    excerpt = RULE + "\n\n" + "Disposition intermédiaire " * 60 + "\n\n" + EXCEPTION
    packet = {"question_actuelle": "Quel est le régime applicable ?",
              "date_de_reference_pour_la_recherche": "2026-12-12",
              "qualification_juridique_pre_recherche": {"axes_recherche_documentaire": ["AXE_1"]},
              "extraits_documentaires_valides": [row("SOURCE_A", excerpt), row("SOURCE_B", excerpt)]}
    # Force the budget boundary to depend on optional segment duplication.
    import app.ai_provider as provider
    actual_size = provider._groq_compact_body_size
    def bounded_size(msg):
        return 12001 if any(r.get("passages_litteraux") for r in wire(msg)) else actual_size(msg)
    monkeypatch.setattr(provider, "_groq_compact_body_size", bounded_size)
    sent = _compact_public_synthesis(packet, {}, standard=True)
    assert sent is not None
    assert [r["identifiant_source"] for r in wire(sent)] == ["SOURCE_A", "SOURCE_B"]
    assert all(r["extrait"] == excerpt for r in wire(sent))
    assert actual_size(sent) <= 12000



def test_strict_packet_separates_context_and_ambiguous_evidence():
    from app.ai_provider import _isolate_citable_wire_sources
    original = messages([row("A"), row("CONTEXT", citable=False), row("DUP"), row("DUP")])
    isolated = _isolate_citable_wire_sources(original)
    packet = json.loads(isolated[1]["content"])
    assert [r["identifiant_source"] for r in packet["extraits_documentaires_valides"]] == ["A"]
    context = packet["documents_de_contexte_non_citables"]
    assert [r["identifiant_contexte"] for r in context] == ["CONTEXT", "DUP", "DUP"]
    assert all(r["admissible_pour_citation"] is False and "identifiant_source" not in r for r in context)
    assert all(r["extrait"] == RULE for r in context)
    assert len(wire(original)) == 4
    sent = _passage_packet(isolated, {})
    assert _literal_quote_repair_candidates({"claims": [claim("CONTEXT", RULE)]}, wire(sent)) == {}
    assert _resolve_literal_passage_ids({"claims": [claim("CONTEXT", wire(sent)[0]["passage_id"])]}, wire(sent)) == (0, 1)


@pytest.mark.parametrize("safe", [False, True])
def test_strict_groq_compaction_separates_context_and_bounds_actual_packet(monkeypatch, safe):
    monkeypatch.setattr(settings, "juris_strict_citable_evidence_enabled", True)
    monkeypatch.setattr(settings, "juris_groq_safe_compaction_enabled", safe)
    monkeypatch.setattr(settings, "juris_literal_passage_contract_enabled", True)
    packet = {"question_actuelle": "Quel est le régime applicable ?",
              "date_de_reference_pour_la_recherche": "2026-12-12",
              "qualification_juridique_pre_recherche": {"axes_recherche_documentaire": ["AXE_1"]},
              "extraits_documentaires_valides": [row("A"), row("CONTEXT", citable=False)]}
    sent = _compact_public_synthesis(packet, {}, standard=True)
    assert sent is not None and _groq_compact_body_size(sent) <= 12000
    payload = json.loads(sent[1]["content"])
    assert [r["identifiant_source"] for r in wire(sent)] == ["A"]
    assert payload["documents_de_contexte_non_citables"][0]["identifiant_contexte"] == "CONTEXT"
    assert all(r["admissible_pour_citation"] is True for r in wire(sent))
    assert len(packet["extraits_documentaires_valides"]) == 2
