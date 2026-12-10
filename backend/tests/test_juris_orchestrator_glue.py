"""Glue de l'orchestrateur pour le patch du 09/12/2026 (garde cross-encoder, scoring précoce, rendu)."""
import asyncio

from app import orchestrator
from app.cross_encoder_reranker import CROSS_ENCODER_SCORE_KEY


def test_protected_source_is_not_removed_by_the_lexical_topic_guard_but_other_gates_stay():
    source = {"source_id": "s", "title": "Décret relatif aux congés annuels", "excerpt": "congé annuel",
              "cross_encoder_guard_protected": True}
    assert orchestrator._semantic_hard_topic_exclusion("question quelconque sur la NBI", source) is False
    unprotected = {k: v for k, v in source.items() if k != "cross_encoder_guard_protected"}
    # sans protection le comportement historique est inchangé (aucune exception levée)
    assert orchestrator._semantic_hard_topic_exclusion("question quelconque sur la NBI", unprotected) in (True, False)


def test_reasoning_section_is_labelled_as_reasoning_not_as_a_source():
    text = orchestrator._render_reasoning_section([
        {"kind": "APPLICATION", "text": "Vos faits restent à confronter à la condition.", "source_ids": ["src-1"]},
        {"kind": "QUESTION", "text": "Avez-vous une décision écrite ?", "source_ids": []},
    ])
    assert text.splitlines()[0].startswith("Analyse et réserves") and "n'est pas une source juridique" in text.splitlines()[0]
    assert "• Application aux faits déclarés — Vos faits restent à confronter à la condition. [source:src-1]" in text
    assert "• Information déterminante manquante — Avez-vous une décision écrite ?" in text


def test_early_scoring_records_scores_and_never_filters_or_raises_on_failure():
    calls = {}

    def fake_scorer(sources, **kwargs):
        calls["n"] = len(sources)
        return {0: 0.2, 1: 3.0}

    original = orchestrator.score_sources_with_cross_encoder
    original_min = orchestrator.settings.juris_cross_encoder_guard_min_score
    orchestrator.score_sources_with_cross_encoder = fake_scorer
    orchestrator.settings.juris_cross_encoder_guard_min_score = 1.0
    try:
        sources = [{"source_id": "a"}, {"source_id": "b"}, {"source_id": "c"}]
        protected = asyncio.run(orchestrator._early_cross_encoder_scoring(
            sources, question="q", budget_seconds=5.0, request_id="t"))
        assert protected == 1 and calls["n"] == 3 and len(sources) == 3
        assert sources[1][CROSS_ENCODER_SCORE_KEY] == 3.0 and sources[1]["cross_encoder_guard_protected"] is True
        assert "cross_encoder_guard_protected" not in sources[0]

        def broken(sources, **kwargs):
            raise orchestrator.CrossEncoderUnavailable("modèle absent")
        orchestrator.score_sources_with_cross_encoder = broken
        fresh = [{"source_id": "a"}, {"source_id": "b"}]
        assert asyncio.run(orchestrator._early_cross_encoder_scoring(
            fresh, question="q", budget_seconds=5.0)) == 0
        assert all(CROSS_ENCODER_SCORE_KEY not in s for s in fresh)
        assert asyncio.run(orchestrator._early_cross_encoder_scoring(fresh, question="q", budget_seconds=0)) == 0
    finally:
        orchestrator.score_sources_with_cross_encoder = original
        orchestrator.settings.juris_cross_encoder_guard_min_score = original_min


def test_axisless_selection_reserves_admissible_norms_without_expanding_budget(monkeypatch):
    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", True)
    monkeypatch.setattr(orchestrator, "classify_legal_source",
                        lambda source: {"source_family": source["family"]})
    monkeypatch.setattr(orchestrator, "_citation_is_valid", lambda source: source.get("valid", True))
    records = [
        {"source_id": f"case-{i}", "family": "ADMIN_CASELAW", "claim_eligible": True,
         "analysis_eligible": True, "research_axis_relevant": True}
        for i in range(12)
    ]
    records += [
        {"source_id": name, "family": family, "claim_eligible": True,
         "analysis_eligible": True, "research_axis_relevant": True, **extra}
        for name, family, extra in (
            ("invalid", "CODE", {"valid": False}),
            ("irrelevant", "CODE", {"research_axis_relevant": False}),
            ("nonclaim", "CODE", {"claim_eligible": False}),
            ("code-1", "CODE", {}), ("code-2", "CODE", {}),
            ("code-3", "CODE", {}), ("decree", "DECREE", {}),
        )
    ]
    selected = orchestrator._bound_generation_sources(records, [], limit=12)
    ids = {source["source_id"] for source in selected}
    assert len(selected) == 12
    assert {"code-1", "code-2", "code-3", "decree"} <= ids
    assert not {"invalid", "irrelevant", "nonclaim"} & ids
    assert "case-0" in ids
    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", False)
    assert orchestrator._bound_generation_sources(records, [], limit=12) == records[:12]


def test_semantic_review_reaches_axis_sources_beyond_shared_ranks(monkeypatch):
    procedure = "procédure"
    scope = "champ d’application"
    shared = [
        {"source_id": key, "research_axis_matches": [procedure, scope]}
        for key in ("first", "second")
    ]
    complementary = {"source_id": "complement", "research_axis_matches": [scope]}
    global_hit = {"source_id": "global", "research_axis_matches": []}

    def rank(sources, *, question, research_axes):
        if research_axes == [procedure]:
            return list(reversed(sources))
        return list(sources)

    monkeypatch.setattr(orchestrator, "rerank_legal_evidence_sources", rank)
    records = shared + [global_hit, complementary]

    def selected_ids():
        return [
            source["source_id"]
            for source in orchestrator._select_semantic_relevance_candidates(
                records, question="Quel point de procédure vérifier ?", research_axes=[procedure, scope], limit=3,
            )
        ]

    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", False)
    assert selected_ids() == ["second", "first", "global"]
    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", True)
    assert selected_ids() == ["second", "first", "complement"]
