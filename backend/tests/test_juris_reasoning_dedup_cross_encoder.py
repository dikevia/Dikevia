"""Tests du patch du 09/12/2026 : analyse et réserves, déduplication versionnée,
cross-encoder pour tous (scores réutilisés), plafond de propositions.

Ces tests vérifient des mécanismes déterministes. Ils ne prouvent PAS l'exactitude
juridique des réponses : elle se mesure sur la grille de recette notée par un juriste.
"""
from app.cross_encoder_reranker import (
    CROSS_ENCODER_SCORE_KEY, annotate_cross_encoder_scores,
    order_by_cross_encoder_scores, should_run_cross_encoder,
)
from app.legal_assurance import (
    MAX_GENERATED_CLAIMS, dedupe_versioned_sources, validate_claim_evidence,
    validate_reasoning_section,
)


# ---------- cross-encoder -------------------------------------------------
def test_cross_encoder_stays_founder_only_by_default():
    assert should_run_cross_encoder(globally_enabled=True, founder_entitled=False) is False
    assert should_run_cross_encoder(globally_enabled=True, founder_entitled=True) is True


def test_cross_encoder_open_to_all_needs_explicit_true_and_global_flag():
    assert should_run_cross_encoder(globally_enabled=True, founder_entitled=False, open_to_all_users=True) is True
    assert should_run_cross_encoder(globally_enabled=False, founder_entitled=False, open_to_all_users=True) is False
    assert should_run_cross_encoder(globally_enabled=True, founder_entitled=False, open_to_all_users="yes") is False
    assert should_run_cross_encoder(globally_enabled=True, founder_entitled="yes", open_to_all_users=False) is False


def test_scores_are_recorded_without_protection_when_no_threshold():
    sources = [{"source_id": "a"}, {"source_id": "b"}, {"source_id": "c"}]
    protected = annotate_cross_encoder_scores(sources, {0: 0.1, 2: 5.0}, guard_min_score=None)
    assert protected == 0
    assert sources[2][CROSS_ENCODER_SCORE_KEY] == 5.0 and CROSS_ENCODER_SCORE_KEY not in sources[1]
    assert not any("cross_encoder_guard_protected" in s for s in sources)


def test_protection_needs_top_n_and_threshold():
    sources = [{"source_id": str(i)} for i in range(5)]
    scores = {0: 4.0, 1: 3.0, 2: 2.5, 3: 0.2, 4: -3.0}
    protected = annotate_cross_encoder_scores(sources, scores, guard_min_score=2.0, guard_top_n=2)
    assert protected == 2
    assert [s.get("cross_encoder_guard_protected") for s in sources] == [True, True, None, None, None]
    # sous le seuil : aucun candidat protégé même s'il est premier
    weak = [{"source_id": "x"}, {"source_id": "y"}]
    assert annotate_cross_encoder_scores(weak, {0: -1.0, 1: -2.0}, guard_min_score=0.0, guard_top_n=3) == 0


def test_order_by_scores_reuses_scores_and_keeps_unscored_after():
    sources = [{"source_id": "a", CROSS_ENCODER_SCORE_KEY: 0.1}, {"source_id": "nos"},
               {"source_id": "c", CROSS_ENCODER_SCORE_KEY: 0.9}]
    ordered = order_by_cross_encoder_scores(sources)
    assert [s["source_id"] for s in ordered] == ["c", "a", "nos"]
    assert len(ordered) == len(sources)
    assert order_by_cross_encoder_scores([{"source_id": "only", CROSS_ENCODER_SCORE_KEY: 1.0}]) is None


# ---------- déduplication ---------------------------------------------------
def _src(source_id, source_type, article="L823-1", version="LEGIARTI000000000001", text="Texte A.",
         title="Code général de la fonction publique — article L823-1", **extra):
    return {"source_id": source_id, "source_type": source_type, "article": article,
            "source_version_id": version, "text": text, "title": title, **extra}


def test_same_article_same_version_from_corpus_and_piste_is_merged_keeping_official_record():
    corpus = _src("corpus:1", "LEGIFRANCE_LEGI", citation_integrity={"valid": True})
    piste = _src("piste:1", "LEGIFRANCE_API", citation_integrity={"valid": True},
                 applicability_verified_for_date=True,
                 title="Code général de la fonction publique — article L823-1 — version consultée au 2026-12-01")
    kept = dedupe_versioned_sources([corpus, piste])
    assert len(kept) == 1
    assert kept[0]["source_id"] == "piste:1"
    assert kept[0]["deduplicated_source_ids"] == ["corpus:1"]


def test_distinct_temporal_versions_of_the_same_article_are_all_kept():
    v1 = _src("a", "LEGIFRANCE_LEGI", version="LEGIARTI000000000001", text="Rédaction ancienne.")
    v2 = _src("b", "LEGIFRANCE_API", version="LEGIARTI000000000002", text="Rédaction nouvelle.")
    assert [s["source_id"] for s in dedupe_versioned_sources([v1, v2])] == ["a", "b"]


def test_missing_version_id_merges_only_on_identical_text_and_compatible_periods():
    with_id = _src("a", "LEGIFRANCE_API", text="Même texte.")
    without_id = _src("b", "LEGIFRANCE_LEGI", version=None, text="Même texte.")
    assert len(dedupe_versioned_sources([with_id, without_id])) == 1
    different_text = _src("c", "LEGIFRANCE_LEGI", version=None, text="Texte modifié.")
    assert len(dedupe_versioned_sources([with_id, different_text])) == 2
    old = _src("d", "LEGIFRANCE_LEGI", version=None, text="Même texte.", valid_from="2020-01-01")
    new = _src("e", "LEGIFRANCE_LEGI", version=None, text="Même texte.", valid_from="2024-01-01")
    assert len(dedupe_versioned_sources([old, new])) == 2


def test_different_articles_or_instruments_and_records_without_article_are_never_merged():
    a = _src("a", "LEGIFRANCE_API", article="L823-1")
    b = _src("b", "LEGIFRANCE_API", article="L823-2")
    other_code = _src("c", "LEGIFRANCE_API", article="L823-1", version="LEGIARTI000000000009",
                      title="Code du travail — article L823-1")
    no_article_1 = {"source_id": "n1", "title": "BIP", "text": "x"}
    no_article_2 = {"source_id": "n2", "title": "BIP", "text": "x"}
    kept = dedupe_versioned_sources([a, b, other_code, no_article_1, no_article_2])
    assert [s["source_id"] for s in kept] == ["a", "b", "c", "n1", "n2"]


# ---------- analyse et réserves --------------------------------------------
def _claims():
    return [
        {"claim_index": 0, "text": "Le fonctionnaire peut être autorisé à servir à temps partiel pour raison thérapeutique.",
         "quote": "Le fonctionnaire peut être autorisé à accomplir un service à temps partiel pour raison thérapeutique",
         "source_id": "src-l823-1"},
        {"claim_index": 2, "text": "La durée maximale est de 3 mois renouvelable.",
         "quote": "pour une période de 3 mois renouvelable", "source_id": "src-d87"},
    ]


def _sources():
    return [
        {"source_id": "src-l823-1", "article": "L823-1", "title": "CGFP L823-1",
         "citation_integrity": {"valid": True}, "text": "Article L823-1 du code général de la fonction publique"},
        {"source_id": "src-d87", "article": "34", "official_number": "87-602", "title": "Décret 87-602",
         "citation_integrity": {"valid": True}, "text": "Décret n° 87-602 article 34"},
    ]


def _validate(steps, question="Puis-je être placé à temps partiel thérapeutique sans arrêt préalable ?"):
    return validate_reasoning_section(steps, _claims(), _sources(), question=question)


def test_grounded_application_step_is_kept_with_source_ids():
    out = _validate([{"kind": "APPLICATION", "claim_refs": [0],
                      "text": "Au vu des faits déclarés, la condition médicale visée par l'article L823-1 reste à établir par avis médical."}])
    assert len(out["steps"]) == 1 and out["steps"][0]["source_ids"] == ["src-l823-1"]


def test_step_whose_premise_claim_was_rejected_is_dropped():
    out = _validate([{"kind": "APPLICATION", "claim_refs": [1],
                      "text": "Les faits déclarés relèvent d'une situation que la proposition ne tranche pas entièrement."}])
    assert out["steps"] == [] and "premise_claim_not_retained" in out["dropped"][0]


def test_unverified_reference_figure_and_date_are_dropped():
    steps = [
        {"kind": "APPLICATION", "claim_refs": [0], "text": "Cette situation relève aussi de l'article L999-9 du même code."},
        {"kind": "APPLICATION", "claim_refs": [0], "text": "Le délai pour agir est de 15 jours à compter de la décision."},
        {"kind": "RESERVE", "claim_refs": [0], "text": "Une évolution est intervenue le 12 mars 2019 selon vos informations."},
        {"kind": "APPLICATION", "claim_refs": [0], "text": "La loi n° 2019-828 modifie cette règle dans votre cas particulier."},
    ]
    out = _validate(steps)
    assert out["steps"] == []
    assert len(out["dropped"]) == 4


def test_figure_present_in_premise_or_question_is_accepted():
    out = _validate([
        {"kind": "CONDITION", "claim_refs": [2], "text": "La période de 3 mois renouvelable doit être confrontée à la durée demandée."},
        {"kind": "QUESTION", "claim_refs": [], "text": "Depuis combien de temps votre arrêt de 6 mois a-t-il commencé ?"},
    ], question="Je suis en arrêt depuis 6 mois, puis-je reprendre à temps partiel thérapeutique ?")
    assert len(out["steps"]) == 2


def test_normative_statement_without_premise_is_dropped_but_plain_reserve_kept():
    out = _validate([
        {"kind": "RESERVE", "claim_refs": [], "text": "L'agent doit obligatoirement obtenir l'accord de l'employeur."},
        {"kind": "RESERVE", "claim_refs": [], "text": "Les pièces médicales de votre dossier ne sont pas encore connues."},
        {"kind": "APPLICATION", "claim_refs": [], "text": "Votre situation correspond à la règle examinée plus haut."},
    ])
    assert [s["text"] for s in out["steps"]] == ["Les pièces médicales de votre dossier ne sont pas encore connues."]
    assert len(out["dropped"]) == 2


def test_malformed_input_never_raises_and_returns_nothing():
    for bad in (None, "texte libre", {"a": 1}, [None, 3, {"kind": "X"}, {"kind": "RESERVE", "text": "court"}]):
        assert _validate(bad)["steps"] == []
    assert validate_reasoning_section([{"kind": "RESERVE", "text": "x" * 30, "claim_refs": []}], [], [])["steps"] == []


def test_step_limit_and_duplicates():
    text = "La situation décrite appelle une vérification des pièces du dossier médical."
    steps = [{"kind": "RESERVE", "claim_refs": [], "text": text + f" Point {chr(97 + i)}."} for i in range(12)]
    assert len(_validate(steps)["steps"]) == 8
    assert len(_validate([{"kind": "RESERVE", "claim_refs": [], "text": text}] * 2)["steps"]) == 1


# ---------- plafond de propositions ------------------------------------------
def test_more_than_twelve_claims_no_longer_discards_the_valid_leading_ones():
    quote = "Le fonctionnaire peut être autorisé à accomplir un service à temps partiel pour raison thérapeutique"
    source = {"source_id": "src-l823-1", "article": "L823-1", "title": "CGFP L823-1", "text": quote,
              "excerpt": quote, "citation_integrity": {"valid": True}, "claim_eligible": True,
              "analysis_eligible": True, "source_type": "LEGIFRANCE_API", "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
              "requested_effective_date": "2026-12-01"}
    claim = {"text": "Le fonctionnaire peut être autorisé à servir à temps partiel thérapeutique.",
             "source_id": "src-l823-1", "quote": quote}
    result = validate_claim_evidence({"claims": [dict(claim) for _ in range(MAX_GENERATED_CLAIMS + 3)]}, [source])
    assert "too_many_claims" not in result["invalid_claims"]
    assert result["claim_count"] <= MAX_GENERATED_CLAIMS
    assert any(item.startswith("claims_beyond_limit_ignored:3") for item in result["invalid_claims"])


def test_reasoning_entailment_reuses_existing_budget_and_binds_final_premises():
    from app.legal_assurance import prepare_reasoning_entailment, retain_verified_reasoning

    claims = _claims()
    steps = [
        {"kind": "APPLICATION", "claim_refs": [0],
         "text": "Le temps partiel thérapeutique doit être examiné au regard des faits déclarés."},
        {"kind": "CONDITION", "claim_refs": [2, 0],
         "text": "La période de 3 mois renouvelable doit être confrontée aux conditions du temps partiel thérapeutique."},
        {"kind": "RESERVE", "claim_refs": [],
         "text": "Des pièces complémentaires restent à examiner."},
        {"kind": "APPLICATION", "claim_refs": [1],
         "text": "Cette application repose sur une proposition écartée."},
    ]
    batch = prepare_reasoning_entailment(steps, claims, _sources())
    assert len(batch) == 2
    assert batch[0][1]["claim_index"] == 3
    assert batch[1][1]["claim_index"] == 4
    assert batch[1][1]["depends_on"] == [0, 2]
    assert batch[0][1]["quote"] == claims[0]["quote"]
    assert retain_verified_reasoning(batch, [], 2, claims) == []
    assert retain_verified_reasoning(batch, [0, 2], 2, claims) == [batch[0][0]]
    assert retain_verified_reasoning(batch, [0, 2, 3], 2, claims[:1]) == [batch[0][0]]
    assert retain_verified_reasoning(batch, [2, 3], 2, claims) == [entry[0] for entry in batch]
    full = [{**claims[0], "claim_index": i} for i in range(MAX_GENERATED_CLAIMS)]
    assert prepare_reasoning_entailment(steps, full, _sources()) == []


def test_reasoning_verdict_cannot_use_another_passage_as_support():
    from app.ai_provider import validate_entailment_verdicts

    quote = "Le conseil de discipline rend un avis sur la sanction envisagée."
    other = "La sanction disciplinaire est motivée par l'autorité compétente."
    sources = [{"source_id": "s", "text": quote + " " + other}]
    claims = [
        {"claim_index": 0, "source_id": "s", "text": quote, "quote": quote},
        {"claim_index": 1, "source_id": "s", "text": other, "quote": quote,
         "reasoning_kind": "APPLICATION", "depends_on": [0]},
    ]
    payload = {"verdicts": [
        {"claim_index": 0, "source_id": "s", "verdict": "SUPPORTED", "support_quote": quote},
        {"claim_index": 1, "source_id": "s", "verdict": "SUPPORTED", "support_quote": other},
    ]}
    result = validate_entailment_verdicts(payload, claims, sources)
    assert result["supported_claim_indices"] == [0]
    assert "verdict_1:support_quote_not_in_reasoning_premise" in result["invalid"]


def test_conversational_assembly_does_not_promote_conditions_or_multiply_questions():
    from app.orchestrator import _assemble_conversational_answer, _render_integrated_claims

    claim = {"claim_index": 0, "source_id": "verified",
             "text": "Si cette condition est remplie, le dispositif peut s’appliquer."}
    raw_answer = _render_integrated_claims([claim])[0] + "\n\nRéserve sur la date."
    steps = [
        {"kind": "QUESTION", "text": "Votre demande a-t-elle été notifiée ?", "claim_refs": [0],
         "source_ids": ["verified"]},
        {"kind": "QUESTION", "text": "Quelle pièce avez-vous reçue ?", "claim_refs": [0],
         "source_ids": ["verified"]},
        {"kind": "APPLICATION", "text": "Une conséquence liée à une prémisse absente.", "claim_refs": [7],
         "source_ids": ["foreign"]},
    ]
    text = _assemble_conversational_answer(raw_answer, [claim], steps)
    assert text.startswith("Hypothèse conditionnelle — Si cette condition est remplie")
    assert text.count("?") == 1
    assert "notifiée ? [source:verified]" in text
    assert "foreign" not in text
    assert text.endswith("Réserve sur la date.")


def test_provider_history_excludes_turns_before_the_active_user_topic():
    from app.orchestrator import _scope_provider_history

    records = [
        {"role": "user", "content": "Sujet ancien"},
        {"role": "assistant", "content": "Analyse du sujet ancien"},
        {"role": "user", "content": "Sujet actuel"},
        {"role": "assistant", "content": "Demande de précision"},
        {"role": "user", "content": "Précision"},
    ]
    assert _scope_provider_history(records, 2) == records[2:]
    assert _scope_provider_history(records, 0) == []


def test_partial_early_scores_reorder_only_comparable_sources():
    sources = [{"source_id": "norme non notée"},
               {"source_id": "moins pertinent", CROSS_ENCODER_SCORE_KEY: -1.0},
               {"source_id": "source complémentaire non notée"},
               {"source_id": "plus pertinent", CROSS_ENCODER_SCORE_KEY: 2.0}]
    result = order_by_cross_encoder_scores(sources, preserve_unscored_positions=True)
    assert result == [sources[0], sources[3], sources[2], sources[1]]


def test_conversational_rendering_suppresses_literal_explanation_but_retains_conditions(monkeypatch):
    from app import orchestrator

    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", True)
    claim = {"claim_index": 0, "source_id": "verified",
             "text": "Si cette condition est remplie, le dispositif peut s'appliquer."}
    answer, _ = orchestrator._render_integrated_claims([claim])
    steps = [
        {"kind": "EXPLANATION", "claim_refs": [0], "source_ids": ["verified"],
         "text": "Si cette condition est remplie,  le dispositif peut s'appliquer"},
        {"kind": "RESERVE", "claim_refs": [0], "source_ids": ["verified"],
         "text": "La date d'effet reste à vérifier."},
        {"kind": "ACTION", "claim_refs": [0], "source_ids": ["verified"],
         "text": "Demandez confirmation de la date d'effet."},
    ]
    rendered = orchestrator._assemble_conversational_answer(answer, [claim], steps)
    assert rendered.startswith(answer)
    assert "Concrètement" not in rendered
    assert "La date d'effet reste à vérifier." in rendered
    assert "Demandez confirmation de la date d'effet." in rendered
    assert rendered.count("[source:verified]") == 3
    monkeypatch.setattr(orchestrator.settings, "juris_explicit_coverage_enabled", False)
    assert "Concrètement" in orchestrator._assemble_conversational_answer(answer, [claim], steps)
