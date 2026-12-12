"""Opt-in standard Groq compaction: byte budget and literal provenance."""
import json

import httpx
import pytest

from app.ai_provider import (
    _compact_public_synthesis, _drop_lowest_compaction_contribution,
    _groq_completion_payload, _groq_compact_body_size, _GROQ_FORMAT_CORRECTION,
)
from app.config import settings
from app.evidence_text import compact_literal_excerpt


def source(identifier, quote, axes, citable=True):
    return {"identifiant_source": identifier, "titre": "Décret", "extrait": quote,
            "axes_citables": axes, "admissible_pour_citation": citable,
            "perimetre_fonction_publique": "FPT", "valide_du": "2025-01-01"}


def packet(sources, question="Quels sont les droits de l'agent ?"):
    return {"qualification_juridique_pre_recherche": {
                "axes_recherche_documentaire": ["AXE_1", "AXE_2"]},
            "extraits_documentaires_valides": sources,
            "question_actuelle": question, "date_de_reference_pour_la_recherche": "2026-12-12"}


@pytest.fixture
def safe(monkeypatch):
    monkeypatch.setattr(settings, "juris_groq_safe_compaction_enabled", True)
    monkeypatch.setattr(settings, "juris_generation_format_recovery_enabled", True)
    monkeypatch.setattr(settings, "ai_legal_synthesis_json_schema_models", "")


def test_literal_compaction_never_invents_or_joins():
    first = "L'agent bénéficie du régime sous réserve de la condition prévue."
    last = "Toutefois, cette règle ne s'applique pas aux stagiaires."
    composite = first + "\n\n[Passage non contigu]\n\n" + last
    assert compact_literal_excerpt(composite) == ""
    assert compact_literal_excerpt(composite, first) == first
    assert compact_literal_excerpt(composite, first + " " + last) == ""
    assert compact_literal_excerpt(first + " " + last) == first + " " + last


def test_removal_preserves_unique_citable_axes():
    selected = [source("A", "A" * 50, ["AXE_1"]),
                source("B", "B" * 50, ["AXE_2"]),
                source("C", "C" * 50, ["AXE_1"]),
                source("D", "D" * 50, ["AXE_2"], False)]
    assert _drop_lowest_compaction_contribution(selected)
    assert [s["identifiant_source"] for s in selected] == ["A", "B", "C"]
    assert _drop_lowest_compaction_contribution(selected)
    assert [s["identifiant_source"] for s in selected] == ["A", "B"]
    assert _drop_lowest_compaction_contribution(selected)
    assert not _drop_lowest_compaction_contribution(selected)


def test_safe_budget_and_exact_passage(safe):
    # Synthetic long passages deliberately carry their condition at the end.
    rule = ("Règle générale applicable à l'agent. " * 47
            + " Toutefois, sauf exception, elle ne s'applique pas aux stagiaires.")
    rows = [source("A", rule, ["AXE_1"]), source("B", rule, ["AXE_2"]),
            source("C", rule * 5, ["AXE_1"])]
    messages = _compact_public_synthesis(packet(rows), {}, standard=True)
    assert messages is not None
    wire = json.loads(messages[1]["content"])["extraits_documentaires_valides"]
    assert [s["identifiant_source"] for s in wire] == ["A", "B"]
    assert all(s["extrait"] == rule and s["valide_du"] == "2025-01-01" for s in wire)
    assert set().union(*(set(s["axes_citables"]) for s in wire)) == {"AXE_1", "AXE_2"}
    body = _groq_completion_payload({"messages": messages}, messages + [_GROQ_FORMAT_CORRECTION])
    request = httpx.Request("POST", "https://example.invalid", json=body)
    assert len(request.content) == _groq_compact_body_size(messages) <= 12000


def test_safe_compaction_refuses_oversized_only_evidence(safe):
    rows = [source("A", "Règle et exception. " * 1000, ["AXE_1"])]
    assert _compact_public_synthesis(packet(rows), {}, standard=True) is None


def test_no_context_only_packet(safe):
    rows = [source("A", "Règle et exception. " * 1000, ["AXE_1"]),
            source("B", "Contexte pédagogique. " * 4, [], False)]
    assert _compact_public_synthesis(packet(rows), {}, standard=True) is None


def test_flag_off_retains_legacy_path(monkeypatch):
    monkeypatch.setattr(settings, "juris_groq_safe_compaction_enabled", False)
    rule = "Règle générale. " * 100
    messages = _compact_public_synthesis(packet([source("A", rule, ["AXE_1"])]), {}, standard=True)
    assert messages is not None
    excerpt = json.loads(messages[1]["content"])["extraits_documentaires_valides"][0]["extrait"]
    assert len(excerpt) <= 1100 and excerpt != rule


def test_explicit_empty_passage_axes_do_not_mask_unique_documented_evidence():
    # Earlier thematic hit must not make later documented evidence redundant.
    thematic = {**source("THEMATIC", "A" * 50, ["AXE_1", "AXE_2"]),
                "axes_passage_documentes": []}
    first = {**source("FIRST", "B" * 50, ["AXE_1"]),
             "axes_passage_documentes": ["AXE_1"]}
    second = {**source("SECOND", "C" * 50, ["AXE_2"]),
              "axes_passage_documentes": ["AXE_2"]}
    selected = [thematic, first, second]
    assert _drop_lowest_compaction_contribution(selected)
    assert [s["identifiant_source"] for s in selected] == ["FIRST", "SECOND"]


def test_safe_compaction_preserves_empty_axis_metadata_and_prioritizes_documented_axes(safe):
    text = "L'agent bénéficie d'une mesure sous réserve des conditions. "
    thematic = {**source("THEMATIC", text, ["AXE_1", "AXE_2"]),
                "axes_passage_documentes": []}
    first = {**source("FIRST", text, ["AXE_1"]),
             "axes_passage_documentes": ["AXE_1"]}
    second = {**source("SECOND", text, ["AXE_2"]),
              "axes_passage_documentes": ["AXE_2"]}
    messages = _compact_public_synthesis(packet([thematic, first, second]), {}, standard=True)
    assert messages is not None
    wire = json.loads(messages[1]["content"])["extraits_documentaires_valides"]
    assert [s["identifiant_source"] for s in wire] == ["FIRST", "SECOND", "THEMATIC"]
    assert wire[-1]["axes_passage_documentes"] == []
    assert wire[-1]["axes_citables"] == ["AXE_1", "AXE_2"]


def test_compact_standard_prompt_uses_null_and_concrete_missing_facts(safe, monkeypatch):
    monkeypatch.setattr(settings, "juris_explicit_coverage_enabled", True)
    rule = "Le régime est applicable sous réserve des conditions prévues."
    messages = _compact_public_synthesis(packet([source("A", rule, ["AXE_1"])]), {}, standard=True)
    assert messages is not None
    prompt = messages[0]["content"]
    assert '"condition":null' in prompt
    assert "condition vaut null pour une règle générale ou un fait déclaré" in prompt
    assert "jamais « fait incertain »" in prompt
    assert "analysis peut être vide et ne répète pas claims" in prompt
    assert _groq_compact_body_size(messages) <= 12000
    assert json.loads(messages[1]["content"])["extraits_documentaires_valides"][0]["extrait"] == rule
    monkeypatch.setattr(settings, "juris_explicit_coverage_enabled", False)
    legacy = _compact_public_synthesis(packet([source("A", rule, ["AXE_1"])]), {}, standard=True)
    assert legacy is not None
    assert "Ajoute condition (fait incertain, sinon null)" in legacy[0]["content"]


def test_fragmented_display_can_keep_continuous_regulatory_article_in_groq(safe, monkeypatch):
    from app.legifrance import LegifranceConnector
    from app.evidence_text import selected_legal_evidence_text

    monkeypatch.setattr(settings, "juris_explicit_coverage_enabled", True)
    rule = "Le régime est applicable aux agents concernés."
    exception = "Toutefois, cette règle ne s'applique pas aux stagiaires."
    article = "Article 2\n" + rule + "\n" + ("Disposition intermédiaire.\n" * 75) + exception
    full = "Article 1\nDisposition étrangère.\n" + article
    compact = rule + " … " + exception
    expanded = LegifranceConnector._expanded_regulatory_passage(full, compact, article)
    wire_text = selected_legal_evidence_text(full, expanded)
    messages = _compact_public_synthesis(packet([source("A", wire_text, ["AXE_1"])]),
                                        {"A": expanded}, standard=True)
    assert messages is not None
    wire = json.loads(messages[1]["content"])["extraits_documentaires_valides"][0]["extrait"]
    assert wire == article
    assert exception in wire
    assert "Disposition étrangère." not in wire
    assert _groq_compact_body_size(messages) <= 12000


@pytest.mark.parametrize("standard", [True, False])
def test_strict_packet_preserves_late_exception_even_without_safe_flag(monkeypatch, standard):
    monkeypatch.setattr(settings, "juris_strict_citable_evidence_enabled", True)
    monkeypatch.setattr(settings, "juris_groq_safe_compaction_enabled", False)
    rule = "Le texte prévoit une condition. " * 40 + "Toutefois, une dérogation est prévue."
    rows = [source("A", rule, ["AXE_1", "AXE_2"])]
    messages = _compact_public_synthesis(packet(rows), {}, standard=standard)
    assert json.loads(messages[1]["content"])["extraits_documentaires_valides"][0]["extrait"] == rule
    assert _groq_compact_body_size(messages) <= (12000 if standard else 9000)
    rows[0]["extrait"] = rule * 10
    assert _compact_public_synthesis(packet(rows), {}, standard=standard) is None
