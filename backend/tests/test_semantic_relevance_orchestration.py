import pytest

from app import orchestrator as orchestrator_module
from app.ai_provider import AIProviderUnavailable
from app.orchestrator import apply_semantic_source_relevance


@pytest.mark.asyncio
async def test_semantic_verdicts_exclude_irrelevant_and_keep_contextual_sources(monkeypatch):
    async def fake_evaluator(**kwargs):
        assert kwargs["question"] == "Question juridique"
        assert kwargs["research_axes"] == ["axe juridique"]
        return {"source-irrelevant": "IRRELEVANT", "source-contextual": "CONTEXTUAL"}

    monkeypatch.setattr(orchestrator_module, "_source_relevant_to_any_research_axis",
                        lambda axes, source: source["lexical"])
    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", fake_evaluator)
    sources = [
        {"source_id": "source-irrelevant", "lexical": True},
        {"source_id": "source-contextual", "lexical": False},
    ]

    await apply_semantic_source_relevance(
        question="Question juridique", research_axes=["axe juridique"], sources=sources,
    )

    # A model's negative semantic opinion cannot erase a positive
    # deterministic lexical match.
    assert sources[0]["research_axis_relevant"] is True
    assert sources[0]["semantic_relevance"] == "IRRELEVANT"
    assert sources[1]["research_axis_relevant"] is True
    assert sources[1]["semantic_relevance"] == "CONTEXTUAL"


@pytest.mark.asyncio
async def test_semantic_provider_failure_preserves_lexical_fallback(monkeypatch):
    async def unavailable(**kwargs):
        raise AIProviderUnavailable("provider unavailable")

    monkeypatch.setattr(orchestrator_module, "_source_relevant_to_any_research_axis",
                        lambda axes, source: source["lexical"])
    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", unavailable)
    sources = [
        {"source_id": "lexically-relevant", "lexical": True},
        {"source_id": "lexically-unrelated", "lexical": False},
    ]

    await apply_semantic_source_relevance(
        question="Question juridique", research_axes=["axe juridique"], sources=sources,
    )

    assert [item["research_axis_relevant"] for item in sources] == [True, False]
    assert all("semantic_relevance" not in item for item in sources)



@pytest.mark.asyncio
async def test_uncertain_semantic_verdict_does_not_override_lexical_exclusion(monkeypatch):
    async def fake_evaluator(**kwargs):
        return {"source-uncertain": "UNCERTAIN"}

    monkeypatch.setattr(orchestrator_module, "_source_relevant_to_any_research_axis",
                        lambda axes, source: source["lexical"])
    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", fake_evaluator)
    sources = [{"source_id": "source-uncertain", "lexical": False}]

    await apply_semantic_source_relevance(
        question="Question juridique", research_axes=["axe juridique"], sources=sources,
    )

    assert sources[0]["research_axis_relevant"] is False
    assert sources[0]["semantic_relevance"] == "UNCERTAIN"


def test_targeted_regulatory_queries_include_current_fpt_citis_and_tpt_texts():
    from app.orchestrator import _build_targeted_regulatory_queries

    citis = _build_targeted_regulatory_queries(
        "Je suis fonctionnaire territorial et je suis en CITIS après un accident de service."
    )
    assert any("87-602" in query and "37-2" in query for query in citis)
    assert any("2026-705" in query for query in citis)

    tpt = _build_targeted_regulatory_queries(
        "Je souhaite demander un temps partiel thérapeutique."
    )
    assert any("87-602" in query and "13-2" in query for query in tpt)
    assert any("2026-705" in query for query in tpt)
    assert any("88-145" in query and "9-1" in query for query in tpt)

    assert _build_targeted_regulatory_queries("Je souhaite un temps partiel à 80 %.") == []


def test_followup_questions_keep_citis_context_for_targeted_regulatory_search():
    from app.legal_qualification import build_contextual_research_question
    from app.orchestrator import _build_targeted_regulatory_queries

    contextual = build_contextual_research_question(
        "Et pour les contractuels ?",
        ["Je suis fonctionnaire territorial et je suis en CITIS après un accident de service."],
    )
    queries = _build_targeted_regulatory_queries(contextual)
    assert any("87-602" in query and "37-2" in query for query in queries)
    assert any("2026-705" in query for query in queries)


def test_targeted_regulatory_queries_name_the_exact_modified_articles():
    from app.orchestrator import _build_targeted_regulatory_queries

    citis = _build_targeted_regulatory_queries("Je suis en CITIS après un accident de service.")
    assert any("article 3 modifie articles 37-2 et 37-9-1" in query for query in citis)

    tpt = _build_targeted_regulatory_queries("Je demande un temps partiel thérapeutique.")
    assert any("article 3 modifie articles 13-2 et 13-5" in query for query in tpt)


def test_targeted_citis_and_therapeutic_part_time_queries_are_branch_specific():
    from app.orchestrator import _build_targeted_regulatory_queries

    fpe_citis = _build_targeted_regulatory_queries(
        "Je demande un CITIS après un accident de service imputable au service.",
        "FPE",
    )
    assert any("86-442" in query and "47-1" in query and "CITIS" in query for query in fpe_citis)
    assert not any("87-602" in query or "88-386" in query for query in fpe_citis)

    fpe_tpt = _build_targeted_regulatory_queries(
        "Je souhaite un temps partiel thérapeutique.",
        "FPE",
    )
    assert any("86-442" in query and "23-1" in query and "23-14" in query for query in fpe_tpt)
    assert not any("87-602" in query or "88-386" in query for query in fpe_tpt)

    fph_citis = _build_targeted_regulatory_queries(
        "Je demande un CITIS après un accident de service imputable au service.",
        "FPH",
    )
    assert any("88-386" in query and "35-2" in query and "35-3" in query for query in fph_citis)
    assert not any("87-602" in query or "86-442" in query for query in fph_citis)

    fph_tpt = _build_targeted_regulatory_queries(
        "Je souhaite un temps partiel thérapeutique.",
        "FPH",
    )
    assert any("88-386" in query and "13-1" in query and "13-14" in query for query in fph_tpt)
    assert not any("87-602" in query or "86-442" in query for query in fph_tpt)


def test_targeted_fpt_health_queries_do_not_inherit_fpe_or_fph_decrees():
    from app.orchestrator import _build_targeted_regulatory_queries

    fpt_citis = _build_targeted_regulatory_queries(
        "Je demande un CITIS après un accident de service imputable au service.",
        "FPT",
    )
    assert any("87-602" in query for query in fpt_citis)
    assert not any("86-442" in query or "88-386" in query for query in fpt_citis)

    fpt_tpt = _build_targeted_regulatory_queries(
        "Je souhaite un temps partiel thérapeutique.",
        "FPT",
    )
    assert any("87-602" in query and "13-2" in query for query in fpt_tpt)
    assert not any("86-442" in query or "88-386" in query for query in fpt_tpt)


@pytest.mark.asyncio
async def test_semantic_verdicts_preserve_positive_lexical_baseline(monkeypatch):
    captured = {}

    async def fake_evaluator(**kwargs):
        captured["sources"] = kwargs["sources"]
        return {
            "lexically-missed-official": "DIRECT",
            "lexically-misleading-official": "IRRELEVANT",
        }

    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", fake_evaluator)
    sources = [
        {
            "source_id": "lexically-missed-official",
            "source_type": "LEGIFRANCE_LODA",
            "research_axis_relevant": False,
            "text": "Texte officiel utile sur le mécanisme demandé.",
        },
        {
            "source_id": "lexically-misleading-official",
            "source_type": "LEGIFRANCE_API",
            "research_axis_relevant": True,
            "text": "Texte officiel sans rapport avec le mécanisme demandé.",
        },
        {
            "source_id": "private-local",
            "source_type": "LOCAL_COLLECTIVITY_DOCUMENT",
            "research_axis_relevant": True,
            "text": "Document local confidentiel.",
        },
    ]

    await apply_semantic_source_relevance(
        question="Question juridique",
        research_axes=["axe juridique"],
        sources=sources,
        allow_local_documents=False,
    )

    assert [item["source_id"] for item in captured["sources"]] == [
        "lexically-missed-official",
        "lexically-misleading-official",
    ]
    assert sources[0]["research_axis_relevant"] is True
    assert sources[0]["semantic_relevance"] == "DIRECT"
    # Even a misleading lexical hit remains available for downstream
    # deterministic/legal validation; the semantic verdict is diagnostic only.
    assert sources[1]["research_axis_relevant"] is True
    assert sources[1]["semantic_relevance"] == "IRRELEVANT"
    assert sources[2]["research_axis_relevant"] is True
    assert "semantic_relevance" not in sources[2]


@pytest.mark.asyncio
async def test_irrelevant_verdict_keeps_negative_lexical_baseline_and_unknown_verdict(monkeypatch):
    async def fake_evaluator(**kwargs):
        return {
            "lexically-unrelated": "IRRELEVANT",
            "unknown-verdict": "UNRECOGNIZED",
        }

    monkeypatch.setattr(orchestrator_module, "_source_relevant_to_any_research_axis",
                        lambda axes, source: source["lexical"])
    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", fake_evaluator)
    sources = [
        {"source_id": "lexically-unrelated", "lexical": False},
        {"source_id": "unknown-verdict", "lexical": False},
    ]

    await apply_semantic_source_relevance(
        question="Question juridique", research_axes=["axe juridique"], sources=sources,
    )

    assert sources[0]["research_axis_relevant"] is False
    assert sources[0]["semantic_relevance"] == "IRRELEVANT"
    assert sources[1]["research_axis_relevant"] is False
    assert "semantic_relevance" not in sources[1]


@pytest.mark.asyncio
async def test_semantic_relevance_candidates_are_round_robin_across_research_axes(monkeypatch):
    captured = {}

    async def fake_evaluator(**kwargs):
        captured["sources"] = kwargs["sources"]
        return {}

    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", fake_evaluator)
    sources = [
        {
            "source_id": f"axis-a-{index}",
            "source_type": "LEGIFRANCE_LODA",
            "title": f"Texte relatif au premier axe {index}",
            "research_axis_relevant": True,
            "research_axis_matches": ["axe A"],
        }
        for index in range(34)
    ] + [
        {
            "source_id": f"axis-b-{index}",
            "source_type": "LEGIFRANCE_API",
            "title": f"Texte relatif au second axe {index}",
            "research_axis_relevant": True,
            "research_axis_matches": ["axe B"],
        }
        for index in range(4)
    ]

    await apply_semantic_source_relevance(
        question="Question juridique composée",
        research_axes=["axe A", "axe B"],
        sources=sources,
    )

    candidate_ids = [item["source_id"] for item in captured["sources"]]
    assert len(candidate_ids) == 30
    assert len(set(candidate_ids)) == 30
    assert all(f"axis-b-{index}" in candidate_ids for index in range(4))
    # Candidate selection must not discard the other admissible records.
    assert len(sources) == 38
    assert all(source["research_axis_relevant"] is True for source in sources)


@pytest.mark.asyncio
async def test_semantic_relevance_candidates_diversify_legal_families_within_each_axis(monkeypatch):
    captured = {}

    async def fake_evaluator(**kwargs):
        captured["sources"] = kwargs["sources"]
        return {}

    monkeypatch.setattr(orchestrator_module, "evaluate_source_relevance", fake_evaluator)
    sources = [
        {
            "source_id": f"code-{index}",
            "source_type": "LEGIFRANCE_API",
            "document_kind": "CODE",
            "content_kind": "FULL_TEXT",
            "title": f"Code juridique {index}",
            "excerpt": "Dispositions légales applicables aux agents publics.",
            "research_axis_matches": ["axe"],
        }
        for index in range(34)
    ] + [
        {
            "source_id": f"decree-{index}",
            "source_type": "LEGIFRANCE_LODA",
            "document_kind": "DECREE",
            "content_kind": "FULL_TEXT",
            "title": f"Décret d'application {index}",
            "excerpt": "Modalités réglementaires d'application des dispositions.",
            "research_axis_matches": ["axe"],
        }
        for index in range(3)
    ] + [
        {
            "source_id": f"case-{index}",
            "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
            "document_kind": "LEGIFRANCE_CETAT_FULL_TEXT",
            "content_kind": "FULL_TEXT",
            "title": f"Décision administrative {index}",
            "excerpt": "Interprétation juridictionnelle des règles applicables.",
            "research_axis_matches": ["axe"],
        }
        for index in range(3)
    ]

    await apply_semantic_source_relevance(
        question="Question juridique composée",
        research_axes=["axe"],
        sources=sources,
    )

    candidate_ids = {item["source_id"] for item in captured["sources"]}
    assert len(candidate_ids) == 30
    assert any(item.startswith("code-") for item in candidate_ids)
    assert all(f"decree-{index}" in candidate_ids for index in range(3))
    assert all(f"case-{index}" in candidate_ids for index in range(3))
    # Diversifying the semantic review must not delete any source from the dossier.
    assert len(sources) == 40


def test_public_relevance_trial_reopens_only_ranked_intact_public_candidates():
    from app.orchestrator import (
        _public_relevance_trial_candidates, _reopen_ranked_public_candidates,
    )

    public = {
        "source_id": "public", "source_type": "LEGIFRANCE_API",
        "content_kind": "FULL_TEXT", "analysis_eligible": True,
        "claim_eligible": True, "citation_integrity": {"valid": True},
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "text": "Un passage officiel complet sur un sujet juridique.",
        "research_axis_relevant": False, "research_axis_matches": [],
        "semantic_relevance": "BLOCKED_BY_TOPIC_GUARD",
    }
    private = {**public, "source_id": "private", "private_test_only": True}
    out_of_scope = {**public, "source_id": "scope", "analysis_eligible": False}
    bad_citation = {**public, "source_id": "citation", "citation_integrity": {"valid": False}}
    wrong_date = {**public, "source_id": "date", "temporal_status": "REPEALED"}
    metadata = {**public, "source_id": "metadata", "content_kind": "METADATA"}
    no_claim = {**public, "source_id": "claim", "claim_eligible": False}
    unranked = {**public, "source_id": "unranked"}
    records = [public, private, out_of_scope, bad_citation, wrong_date, metadata, no_claim, unranked]
    assert _public_relevance_trial_candidates(records) == [public, unranked]
    result = _reopen_ranked_public_candidates(records, [public])
    restored = result[0]
    assert restored["research_axis_relevant"] is True
    assert restored["relevance_trial_candidate"] is True
    assert restored["semantic_relevance"] == "UNASSESSED"
    assert "research_axis_matches" not in restored
    assert restored["citation_integrity"] == public["citation_integrity"]
    assert restored["temporal_status"] == public["temporal_status"]
    assert restored["claim_eligible"] is public["claim_eligible"]
    assert result[1:] == records[1:]
    assert public["research_axis_relevant"] is False
    assert public["research_axis_matches"] == []


def test_public_relevance_trial_preserves_context_only_role():
    from app.orchestrator import (
        _public_relevance_trial_candidates, _reopen_ranked_public_candidates,
        _can_ground_claim,
    )

    context = {
        "source_id": "decision", "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
        "content_kind": "FULL_TEXT", "analysis_eligible": True,
        "claim_eligible": False, "citation_integrity": {"valid": True},
        "temporal_status": "DECISION_POSTERIOR_TO_FACTS",
        "reference_role": "INTERPRETIVE_CONTEXT_ONLY",
        "text": "Un passage officiel qui éclaire une question de droit.",
        "research_axis_relevant": False,
    }
    candidates = _public_relevance_trial_candidates([context])
    assert candidates == [context]
    restored = _reopen_ranked_public_candidates([context], candidates)[0]
    assert restored["reference_role"] == "INTERPRETIVE_CONTEXT_ONLY"
    assert not _can_ground_claim(restored)


def test_public_relevance_trial_shortlist_reserves_slots_for_rejected_documents(monkeypatch):
    from app.orchestrator import _public_relevance_trial_shortlist

    monkeypatch.setattr(orchestrator_module, "rerank_legal_evidence_sources",
                        lambda sources, **kwargs: list(sources))
    kept = [{"source_id": f"k{i}", "research_axis_relevant": True} for i in range(5)]
    rejected = [{"source_id": f"r{i}", "research_axis_relevant": False} for i in range(5)]
    result = _public_relevance_trial_shortlist(
        kept + rejected, question="question", research_axes=[], limit=4,
    )
    assert result == [kept[0], rejected[0], kept[1], rejected[1]]
    assert _public_relevance_trial_shortlist(
        kept, question="question", research_axes=[], limit=4,
    ) == kept[:4]



def test_corpus_review_preserves_approved_guidance_as_context_only():
    from app.orchestrator import _corpus_review_candidates, _reopen_ranked_public_candidates, _can_ground_claim

    guide = {
        "source_id": "guide", "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT", "analysis_eligible": True, "claim_eligible": False,
        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY", "general_info_eligible": True,
        "source_full_text_ingestion_allowed": True,
        "raw_metadata": {"source_registry_status": "REUSE_APPROVED", "reuse_status": "REUSE_APPROVED"},
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "legal_assurance": {"usable_for_interpretation": True, "claim_eligible": False},
        "research_axis_relevant": False, "excerpt": "Passage documentaire autorisé.",
    }
    private = {**guide, "source_id": "private", "private_test_only": True}
    unapproved = {**guide, "source_id": "unapproved", "raw_metadata": {}}
    wrong_scope = {**guide, "source_id": "scope", "analysis_eligible": False}
    records = [guide, private, unapproved, wrong_scope]
    candidates = _corpus_review_candidates(records)
    assert candidates == [guide]
    reviewed = _reopen_ranked_public_candidates(records, candidates)
    assert reviewed[0]["research_axis_relevant"] is True
    assert not _can_ground_claim(reviewed[0])
    assert reviewed[1:] == records[1:]


def test_local_corpus_review_restores_only_approved_passages_without_transfer(monkeypatch):
    from app.orchestrator import _restore_local_review_candidates, _approved_local_documentary_cards, _can_ground_claim
    monkeypatch.setattr(orchestrator_module.settings, "juris_explicit_coverage_enabled", False)
    monkeypatch.setattr(orchestrator_module, "_passage_supports_research_point",
                        lambda point, passage: "congé annuel" in passage)
    local = {
        "source_id": "LOCAL-DOC:test", "source_type": "LOCAL_DOCUMENT",
        "founder_approved_text": True, "reference_role": "FACTUAL_CONTEXT_ONLY",
        "claim_eligible": False, "analysis_eligible": False,
        "research_axis_relevant": False, "semantic_relevance": "BLOCKED_BY_TOPIC_GUARD",
        "citation_integrity": {"valid": True, "verification_scope":
                               "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND"},
        "excerpt": "Le règlement précise les modalités du congé annuel.",
    }
    wrong = {**local, "source_id": "wrong", "excerpt": "Règlement du stationnement."}
    unapproved = {**local, "source_id": "unapproved", "founder_approved_text": False}
    bad_hash = {**local, "source_id": "bad_hash", "citation_integrity": {"valid": False}}
    repealed = {**local, "source_id": "repealed", "validation_status": "REPEALED"}
    records = [local, wrong, unapproved, bad_hash, repealed]
    reviewed = _restore_local_review_candidates(records, ["congé annuel"])
    assert reviewed[0]["research_axis_relevant"] is True
    assert reviewed[0]["analysis_eligible"] is False
    assert not _can_ground_claim(reviewed[0])
    assert "transfer_status" not in reviewed[0]
    assert reviewed[1:] == records[1:]
    assert [card["source_id"] for card in _approved_local_documentary_cards(reviewed)] == ["LOCAL-DOC:test"]
