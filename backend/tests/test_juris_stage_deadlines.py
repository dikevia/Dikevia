"""Juris must leave time for verified answers within the 150s test budget."""

import asyncio
from pathlib import Path
from threading import Event

import pytest

import app.orchestrator as orchestrator


@pytest.mark.asyncio
async def test_slow_cross_encoder_preserves_order_and_does_not_queue_another_inference(monkeypatch):
    started = Event()
    finished = Event()
    release = Event()
    calls = []
    sources = [{"source_id": "deterministic-first"}, {"source_id": "second"}]

    def rerank(records, **kwargs):
        calls.append(records)
        started.set()
        try:
            assert release.wait(2)
            return list(reversed(records))
        finally:
            finished.set()

    monkeypatch.setattr(orchestrator, "rerank_sources_with_cross_encoder", rerank)
    try:
        first = asyncio.create_task(orchestrator._bounded_cross_encoder_rerank(
            sources, question="Une question juridique", budget_seconds=0.15,
        ))
        assert await asyncio.to_thread(started.wait, 1)
        assert await asyncio.wait_for(first, timeout=1) == sources
        assert await orchestrator._bounded_cross_encoder_rerank(
            sources, question="Une question indépendante", budget_seconds=0.15,
        ) == sources
        assert len(calls) == 1
    finally:
        release.set()
        if started.is_set():
            assert await asyncio.to_thread(finished.wait, 1)


@pytest.mark.asyncio
async def test_cross_encoder_uses_completed_ranking_only_with_available_budget(monkeypatch):
    sources = [{"source_id": "first"}, {"source_id": "second"}]
    calls = []

    def rerank(records, **kwargs):
        calls.append(records)
        return list(reversed(records))

    monkeypatch.setattr(orchestrator, "rerank_sources_with_cross_encoder", rerank)
    assert await orchestrator._bounded_cross_encoder_rerank(
        sources, question="Une question juridique", budget_seconds=0,
    ) == sources
    assert not calls
    assert await orchestrator._bounded_cross_encoder_rerank(
        sources, question="Une question juridique", budget_seconds=1,
    ) == list(reversed(sources))


@pytest.mark.asyncio
async def test_semantic_too_slow_preserves_deterministic_relevance(monkeypatch):
    async def stalled_model(**kwargs):
        await asyncio.sleep(0.08)
        return {"source-a": "IRRELEVANT"}

    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", stalled_model)
    monkeypatch.setattr(
        orchestrator, "JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS", 0.01,
    )
    sources = [{
        "source_id": "source-a",
        "source_type": "LEGIFRANCE_API",
        "title": "Article relatif aux accidents de service",
        "content_kind": "FULL_TEXT",
        "text": "L'accident de service, la chute et les fonctions de l'agent.",
        "research_axis_relevant": True,
    }]
    await asyncio.wait_for(
        orchestrator.apply_semantic_source_relevance(
            question="J'ai chuté au travail, que faire ?",
            research_axes=["accident de service"],
            sources=sources,
        ),
        timeout=0.06,
    )
    assert sources[0]["research_axis_relevant"] is True
    assert sources[0].get("semantic_relevance") != "IRRELEVANT"


def test_juris_stage_budgets_leave_time_for_documentary_fallback():
    assert orchestrator.JURIS_PIPELINE_WORK_BUDGET_SECONDS < (
        orchestrator.CHAT_REQUEST_DEADLINE_SECONDS
    )
    assert orchestrator.JURIS_NEON_LEXICAL_JOB_TIMEOUT_SECONDS < (
        orchestrator.JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS
    )
    assert orchestrator.JURIS_NEON_EXACT_JOB_TIMEOUT_SECONDS < (
        orchestrator.JURIS_NEON_LEXICAL_JOB_TIMEOUT_SECONDS
    )
    assert orchestrator.CHAT_REQUEST_DEADLINE_SECONDS == 150.0
    assert orchestrator.JURIS_PIPELINE_WORK_BUDGET_SECONDS == 135.0
    assert orchestrator.JURIS_AI_GENERATION_TIMEOUT_SECONDS == 30.0
    assert orchestrator.JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS == 20.0
    assert orchestrator.JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS == 40.0
    assert orchestrator.JURIS_NEON_LEXICAL_JOB_TIMEOUT_SECONDS == 20.0
    assert orchestrator.JURIS_NEON_EXACT_JOB_TIMEOUT_SECONDS == 12.0
    assert orchestrator.PISTE_SEARCH_TIMEOUT_SECONDS == 30.0
    assert orchestrator.JURIS_CROSS_ENCODER_TIMEOUT_SECONDS == 12.0
    assert (
        orchestrator.JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS
        + orchestrator.PISTE_SEARCH_TIMEOUT_SECONDS
        + orchestrator.JURIS_CROSS_ENCODER_TIMEOUT_SECONDS
        + orchestrator.JURIS_AI_GENERATION_TIMEOUT_SECONDS
        + orchestrator.JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS
        < orchestrator.JURIS_PIPELINE_WORK_BUDGET_SECONDS
    )


def test_concurrent_retrieval_and_ai_boundaries_have_explicit_timeouts():
    source = (
        Path(__file__).resolve().parents[1] / "app" / "orchestrator.py"
    ).read_text(encoding="utf-8")
    assert "bounded_initial_index_search()" in source
    assert "search_official_pillars_with_deadline(snapshot_task=snapshot_task)" in source
    assert "JURIS_NEON_RETRIEVAL_TIMEOUT" in source
    assert "timeout=JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS" in source
    assert "stage_cap=JURIS_NEON_LEXICAL_JOB_TIMEOUT_SECONDS" in source
    assert "stage_cap=JURIS_NEON_EXACT_JOB_TIMEOUT_SECONDS" in source
    assert "optional_ai_budget(JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS)" in source
    assert "remaining_budget=semantic_budget" in source
    assert "timeout=generation_budget" in source
    assert "timeout=entailment_budget" in source
    assert "JURIS_TURN_DURATION" in source


@pytest.mark.asyncio
async def test_semantic_success_still_accepts_direct_verdict(monkeypatch):
    async def fast_model(**kwargs):
        return {"source-b": "DIRECT"}

    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", fast_model)
    sources = [{
        "source_id": "source-b",
        "source_type": "LEGIFRANCE_API",
        "title": "Accident de service",
        "content_kind": "FULL_TEXT",
        "text": "Les accidents de service",
        "research_axis_relevant": True,
    }]
    await orchestrator.apply_semantic_source_relevance(
        question="Un accident de service",
        research_axes=["accident de service"],
        sources=sources,
    )
    assert sources[0]["research_axis_relevant"] is True
    assert sources[0].get("semantic_relevance") == "DIRECT"


def test_generation_source_budget_preserves_each_independent_axis_and_private_facts():
    axes = ["accident de service", "congé maladie", "procédure déclaration"]
    sources = []
    for index in range(24):
        axis = axes[index % len(axes)]
        sources.append({
            "source_id": f"legal-{index}",
            "research_axis_matches": [axis],
            "claim_eligible": True,
        })
    sources.append({
        "source_id": "consented-facts",
        "claim_eligible": False,
        "transfer_status": "TRANSMITTED_FOR_THIS_REQUEST",
    })
    chosen = orchestrator._bound_generation_sources(sources, axes, limit=9)
    assert len(chosen) == 9
    assert {axis for item in chosen for axis in item.get("research_axis_matches", [])} == set(axes)
    assert any(item["source_id"] == "consented-facts" for item in chosen)
    assert len({item["source_id"] for item in chosen}) == len(chosen)


def test_generation_source_budget_is_stable_when_under_limit():
    sources = [
        {"source_id": "one", "claim_eligible": True},
        {"source_id": "two", "claim_eligible": False},
    ]
    assert orchestrator._bound_generation_sources(sources, [], limit=12) == sources


@pytest.mark.asyncio
async def test_exhausted_pipeline_budget_skips_optional_semantic_call(monkeypatch):
    async def forbidden_model(**kwargs):
        pytest.fail("No provider request is needed after the work budget expires")

    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", forbidden_model)
    source = {"source_id": "article", "research_axis_relevant": True}
    await orchestrator.apply_semantic_source_relevance(
        question="Quels sont les droits de cet agent ?",
        research_axes=[],
        sources=[source],
        remaining_budget=0,
    )
    assert source["research_axis_relevant"] is True


@pytest.mark.asyncio
async def test_neon_timeout_preserves_batches_from_completed_queries(monkeypatch, caplog):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    first = {"source_id": "permanent-first"}
    captured = []
    calls = []

    async def plan(**kwargs):
        return LegalResearchPlan(
            queries=["prime de mobilité territoriale", "indemnité de changement de résidence"],
            legal_issues=[],
        )

    async def search(conn, query, *args, **kwargs):
        calls.append(query)
        if len(calls) == 1:
            return [first]
        try:
            await asyncio.Event().wait()
        finally:
            # Simulate a database driver that needs longer than the margin to cancel.
            await asyncio.sleep(0.35)

    def capture_batches(batches, **kwargs):
        captured.extend(item for batch in batches for item in batch)
        return []

    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(orchestrator, "select_multi_source_chunks", capture_batches)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))
    monkeypatch.setattr(orchestrator, "JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS", 0.4)

    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quelles primes existent quand on change de résidence administrative ?"),
        "00000000-0000-0000-0000-000000000001",
        conn=object(),
    )

    assert len(calls) == 2
    assert captured == [first]
    assert response.verification_status == "NON_VERIFIE"
    assert response.retrieval_mode == "LEXICAL"
    assert response.diagnostic_reason == "NO_ADMISSIBLE_SOURCE"
    assert "diagnostic_reason" not in response.model_dump()
    assert "JURIS_NEON_RETRIEVAL_TIMEOUT" in caplog.text
    # A timed-out retrieval still produces numeric stage timings; neither the
    # question nor document contents belong in these diagnostic records.
    stage_records = [
        record.getMessage() for record in caplog.records
        if record.getMessage().startswith("JURIS_STAGE_TIMING ")
    ]
    import re
    phases = [
        "initial_retrieval", "case_law", "local_documents", "personal_documents",
        "corpus_merge", "source_preparation", "deterministic_relevance",
        "semantic_relevance", "source_assessment",
    ]
    assert len(stage_records) == len(phases)
    for phase, record in zip(phases, stage_records):
        assert re.search(
            rf" phase={phase} elapsed_ms=[0-9]+ cumulative_ms=[0-9]+$", record,
        )
        assert "Quelles primes" not in record



@pytest.mark.asyncio
@pytest.mark.parametrize("targeted,covered", [(False, False), (True, False), (True, True)])
async def test_local_snapshot_overlaps_neon_before_optional_piste(monkeypatch, targeted, covered):
    import asyncio

    snapshot_started = asyncio.Event()
    neon_finished = False
    loop = asyncio.get_running_loop()
    calls = []

    def snapshot(*args, **kwargs):
        loop.call_soon_threadsafe(snapshot_started.set)
        return {"results": []}

    async def indexed(*args, **kwargs):
        nonlocal neon_finished
        await asyncio.wait_for(snapshot_started.wait(), timeout=1)
        neon_finished = True
        return []

    async def token(self):
        calls.append(neon_finished)
        return "mock"

    async def empty(*args, **kwargs):
        return []

    monkeypatch.setattr(orchestrator, "classify_question_intent", lambda question: "GENERAL_INFORMATION")
    monkeypatch.setattr(orchestrator, "_is_simple_definition_question", lambda *a, **k: True)
    monkeypatch.setattr(orchestrator, "search_cgfp", snapshot)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", indexed)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", empty)
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", empty)
    monkeypatch.setattr(orchestrator.case_law_connector, "search", empty)
    if targeted:
        monkeypatch.setattr(orchestrator.settings, "juris_targeted_piste_enabled", True)
        monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", True)
        def coverage(rows, axes, target, *, require_passage=False, agent_status=None):
            return covered and require_passage
        monkeypatch.setattr(orchestrator, "_local_normative_coverage", coverage)
    await orchestrator.LegalOrchestrator().ask(
        orchestrator.AskRequest(question="Quel cadre pour les cycles de travail communaux ?"),
        "00000000-0000-0000-0000-000000000001", conn=object(),
    )
    assert calls == ([] if covered else [True])


@pytest.mark.asyncio
async def test_refinement_queries_add_legal_coverage_without_repeating_completed_lookups(monkeypatch):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    initial = "réintégration après disponibilité"
    added = "recours contre le refus de réintégration"
    calls = {"cgfp": [], "code": [], "regulatory": [], "case": []}
    monkeypatch.setattr(orchestrator.settings, "juris_answer_completeness_enabled", True)
    issues = ["Conditions de réintégration", "Garanties et recours"]

    async def plan(**kwargs):
        if kwargs.get("previous_queries"):
            assert kwargs["legal_context"]["questions_juridiques_indicatives"] == issues
            assert not set(issues).intersection(kwargs["legal_context"]["axes_recherche_documentaire"])
        queries = ["RÉINTÉGRATION  APRÈS DISPONIBILITÉ", added] if kwargs.get("previous_queries") else [initial]
        return LegalResearchPlan(queries=queries, legal_issues=issues)

    async def token(self):
        return "mock"

    def snapshot(query, **kwargs):
        calls["cgfp"].append(query)
        return {"results": []}

    def search(kind):
        async def run(query, requested_date, **kwargs):
            calls[kind].append((query, requested_date))
            return []
        return run

    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "search_cgfp", snapshot)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", search("code"))
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", search("regulatory"))
    monkeypatch.setattr(orchestrator.case_law_connector, "search", search("case"))

    await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Mon employeur refuse ma réintégration après disponibilité. Quel recours exercer ?"),
        "00000000-0000-0000-0000-000000000001",
    )

    assert calls["cgfp"].count(initial) == 1
    assert calls["cgfp"].count(added) == 1
    assert any(query == added for query, _ in calls["regulatory"])
    for kind in ("code", "regulatory", "case"):
        assert calls[kind] and len(calls[kind]) == len(set(calls[kind]))



def test_generation_budget_reserves_claim_evidence_ahead_of_context():
    sources = [
        {"source_id": "context", "reference_role": "GENERAL_PUBLIC_SERVICE_CONTEXT_ONLY",
         "research_axis_matches": ["a", "b"]},
        {"source_id": "covers-both", "research_axis_matches": ["a", "b"]},
        {"source_id": "another-a", "research_axis_matches": ["a"]},
        {"source_id": "last-article"},
    ]

    chosen = orchestrator._bound_generation_sources(sources, ["a", "b"], limit=3)

    assert [source["source_id"] for source in chosen] == [
        "covers-both", "another-a", "last-article",
    ]


def test_generation_budget_retains_verified_exact_article_even_when_ranked_last():
    sources = [{"source_id": f"decoy-{index}", "research_axis_matches": ["a"]} for index in range(13)]
    sources.append({"source_id": "official-exact", "research_axis_matches": ["a"]})
    chosen = orchestrator._bound_generation_sources(sources, ["a"], exact_ids=frozenset({"official-exact"}))
    assert len(chosen) == 12
    assert chosen[-1]["source_id"] == "official-exact"


@pytest.mark.asyncio
async def test_scoped_neon_retrieval_overlaps_two_reads_and_preserves_axis_order(monkeypatch):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    class ScopedReader:
        supports_parallel_corpus_reads = True

    started = asyncio.Event()
    active = 0
    peak = 0
    calls = []
    captured = []

    async def plan(**kwargs):
        return LegalResearchPlan(
            queries=["prime de mobilité territoriale", "indemnité de changement de résidence"],
            legal_issues=[],
        )

    async def search(conn, query, *args, **kwargs):
        nonlocal active, peak
        index = len(calls)
        calls.append(query)
        active += 1
        peak = max(peak, active)
        try:
            if index == 0:
                await asyncio.wait_for(started.wait(), timeout=0.5)
            elif index == 1:
                started.set()
            return [{"source_id": str(index)}]
        finally:
            active -= 1

    def capture_batches(batches, **kwargs):
        captured.extend(item["source_id"] for batch in batches for item in batch)
        return []

    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(orchestrator, "select_multi_source_chunks", capture_batches)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))

    await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quelles primes existent quand on change de résidence administrative ?"),
        "00000000-0000-0000-0000-000000000001",
        conn=ScopedReader(),
    )
    assert peak == 2
    assert captured == [str(i) for i in range(len(calls))]


@pytest.mark.asyncio
@pytest.mark.parametrize("vector_succeeds", [True, False])
async def test_reports_completed_vector_branch_for_long_native_question(monkeypatch, vector_succeeds):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    vector = [1.0] + [0.0] * 383
    vector_queries = []

    async def plan(**kwargs):
        return LegalResearchPlan(queries=["évaluation professionnelle territoriale"], legal_issues=[])

    async def search(conn, query, *args, **kwargs):
        if kwargs.get("query_embedding") is not None:
            assert kwargs["query_embedding"] == vector
            vector_queries.append(query)
            if not vector_succeeds:
                raise TimeoutError
        return []

    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator.settings, "vector_search_enabled", True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))
    question = "Comment obtenir une révision du compte rendu de mon évaluation ? " * 9

    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(
            question=question.strip(),
            query_embedding_model="Xenova/paraphrase-multilingual-MiniLM-L12-v2",
            query_embedding=vector,
        ),
        "00000000-0000-0000-0000-000000000001",
        conn=object(),
    )

    assert vector_queries == [question[:500]]
    assert response.retrieval_mode == ("HYBRID" if vector_succeeds else "LEXICAL_FALLBACK")


@pytest.mark.parametrize("question,article", [
    ("a partir de combien de temps en arret je serais a demi traitement ?", "L822-3"),
    ("Quels sont mes droits avec une RQTH ?", "L131-8"),
    ("Comment est fixée mon IFSE ?", "L714-4"),
])
def test_exact_cgfp_leads_precede_broad_neon_axes(question, article):
    axes = ["premier axe", "second axe"]
    result = orchestrator._indexed_research_queries(question, "FPT", axes)
    assert result[0] == f"Code général de la fonction publique — article {article}"
    assert result[-2:] == axes
    assert len(result) <= len(axes) + 3
    assert len(result) == len(set(result))
    assert orchestrator._indexed_research_queries(question, "FPH", axes) == axes


def test_unrecognized_question_keeps_all_general_neon_axes():
    axes = ["premier axe", "second axe"]
    assert orchestrator._indexed_research_queries(
        "Quelle démarche effectuer ?", "FPT", axes,
    ) == axes


@pytest.mark.parametrize("overrides, expected", [
    ({}, True),
    ({"public_service": "FPE"}, False),
    ({"question_intent": "PERSONAL_CASE"}, False),
    ({"standalone": False}, False),
    ({"definition": False}, False),
    ({"fallback_axes": []}, False),
    ({"fallback_axes": ["topic", "second topic"]}, False),
    ({"question": "A? B?"}, False),
    ({"question": "x" * 251}, False),
])
def test_prefer_deterministic_research_only_for_recognized_standalone_definitions(overrides, expected):
    options = dict(public_service="FPT", question_intent="GENERAL_INFORMATION",
                   question="Qu'est-ce que le régime indemnitaire ?",
                   fallback_axes=["topic"], standalone=True, definition=True)
    options.update(overrides)
    assert orchestrator._prefer_deterministic_research(**options) is expected


def test_documentary_fallback_extracts_only_literal_applicable_public_passages():
    passage = "Le texte officiel distingue les deux procédures visées."
    source = {
        "source_id": "LEGIARTI000012345678",
        "source_type": "LEGIFRANCE_API",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True},
        "analysis_eligible": True,
        "claim_eligible": True,
        "research_axis_relevant": True,
        "applicability_verified_for_date": True,
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": "Alinéa précédent.\n" + passage,
        "excerpt": passage,
    }
    rejected = [
        dict(source, source_id="private", private_test_only=True),
        dict(source, source_id="old", applicability_verified_for_date=False),
        dict(source, source_id="other-branch", analysis_eligible=False),
        dict(source, source_id="unrelated", research_axis_relevant=False),
        dict(source, source_id="fabricated", excerpt="Un extrait reformulé est dépourvu de valeur probante."),
        dict(source, source_id="incomplete", temporal_status="TEMPORAL_SCOPE_INCOMPLETE"),
    ]
    cards = orchestrator._verified_documentary_excerpts([*rejected, source], "Quelles procédures ?", [])
    assert [card["source_id"] for card in cards] == [source["source_id"]]
    assert cards[0]["excerpt"] == passage
    assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"
    assert cards[0]["claim_eligible"] is False
    assert "full_text" not in cards[0]


@pytest.mark.asyncio
async def test_cooling_primary_skips_optional_gemini_but_keeps_document_retrieval(monkeypatch):
    from app.schemas import AskRequest

    searches = []

    async def fail_if_called(**kwargs):
        pytest.fail("A call to the cooling primary cannot perform optional work")

    async def search(conn, query, *args, **kwargs):
        searches.append(query)
        return []

    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(orchestrator, "plan_legal_research", fail_if_called)
    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", fail_if_called)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))
    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Puis-je contester cette décision de ma collectivité ?"),
        "00000000-0000-0000-0000-000000000001",
        conn=object(),
    )
    assert searches
    assert response.retrieval_mode == "LEXICAL"
    assert response.verification_status == "NON_VERIFIE"


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["ANSWER_GENERATION_QUOTA", "NO_SUPPORTED_CLAIMS"])
async def test_generation_without_claims_keeps_official_excerpt_without_a_verified_answer(monkeypatch, reason):
    from app.ai_provider import AIProviderQuotaUnavailable
    from app.schemas import AskRequest

    passage = "Les agents territoriaux bénéficient du remboursement des frais visés par le présent texte."

    async def articles(query, effective_date, **kwargs):
        return [{
            "source_type": "LEGIFRANCE_API",
            "source_id": "LEGIARTI000012345678",
            "title": "Dispositions applicables aux agents territoriaux – frais de déplacement",
            "article": "L123-4",
            "text": passage,
            "excerpt": passage,
            "applicability_verified_for_date": True,
            "requested_effective_date": effective_date.isoformat(),
        }]

    async def empty(*args, **kwargs):
        return []

    async def token(self):
        return "mock"

    async def available():
        return {"status": "AVAILABLE"}

    async def generate(**kwargs):
        assert kwargs["legal_context"]["aspects_demandes"] == ["DELAI", "PREUVE"]
        if reason == "ANSWER_GENERATION_QUOTA":
            raise AIProviderQuotaUnavailable()
        return '{"claims": [], "uncovered_axes": []}'

    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", articles)
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", empty)
    monkeypatch.setattr(orchestrator.case_law_connector, "search", empty)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator, "check_provider_availability", available)
    monkeypatch.setattr(orchestrator, "analyze_question", generate)
    monkeypatch.setattr(orchestrator.settings, "juris_simple_pipeline_enabled", True)
    calls = []
    original = orchestrator._documentary_context_leads

    def track_contextual_leads(*args, **kwargs):
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(orchestrator, "_documentary_context_leads", track_contextual_leads)
    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quels sont les frais de déplacement remboursés aux agents territoriaux ?\nQuel délai ?\nQuels justificatifs garder ?"),
        "00000000-0000-0000-0000-000000000001",
    )
    assert calls, "screened contextual leads must be considered after any failed synthesis"
    assert calls[-1]["require_direct"] is (reason != "ANSWER_GENERATION_QUOTA")
    assert response.diagnostic_reason == reason
    assert response.deadline_exceeded is False
    assert response.verification_status == "NON_VERIFIE"
    assert passage in response.answer
    assert response.sources[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"


@pytest.mark.asyncio
@pytest.mark.parametrize("conversational", [False, True])
@pytest.mark.parametrize("include_independent_claim", [True, False])
async def test_final_citation_rejects_bad_reference_without_losing_independent_claim(
    monkeypatch, caplog, include_independent_claim, conversational,
):
    from app.ai_provider import AIAnalysisResult
    from app.schemas import AskRequest
    import json

    source_id = "LEGIARTI000012345678"
    passage = "Les agents territoriaux bénéficient du remboursement des frais de déplacement visés par le présent texte."
    unsupported = passage.rstrip(".") + " en application de l'article L998-3."
    texts = [unsupported, passage] if include_independent_claim else [unsupported]
    explanation = "Les frais visés peuvent être pris en charge."
    application = "Votre déplacement pourrait relever des frais visés par ce texte."
    rejected_step = "Le remboursement est immédiat dans chaque cas."
    question = "Votre déplacement entre-t-il dans les frais visés par ce texte ?"
    rejected_premise = "La conclusion dépend d’une proposition dont la référence est erronée."
    verified = []
    calls = []
    transmitted_ids = []

    async def articles(query, effective_date, **kwargs):
        return [{
            "source_type": "LEGIFRANCE_API",
            "source_id": source_id,
            "title": "Dispositions applicables aux agents territoriaux – frais de déplacement",
            "article": "L123-4",
            "text": "Dispositions générales et définitions. " + passage,
            "excerpt": "Dispositions générales et définitions.",
            "applicability_verified_for_date": True,
            "requested_effective_date": effective_date.isoformat(),
        }]

    async def empty(*args, **kwargs):
        return []

    async def token(self):
        return "mock"

    async def available():
        return {"status": "AVAILABLE"}

    async def generate(**kwargs):
        transmitted_source_id = kwargs["sources"][0]["source_id"]
        transmitted_ids.append(transmitted_source_id)
        calls.append("generation")
        return AIAnalysisResult(content=json.dumps({
            "claims": [{"text": text, "source_id": transmitted_source_id, "quote": passage} for text in texts],
            "analysis": [
                {"kind": "EXPLANATION", "text": explanation, "claim_refs": [1]},
                {"kind": "APPLICATION", "text": application, "claim_refs": [1]},
                {"kind": "ACTION", "text": rejected_step, "claim_refs": [1]},
                {"kind": "QUESTION", "text": question, "claim_refs": [1]},
                {"kind": "RESERVE", "text": rejected_premise, "claim_refs": [0]},
            ],
        }), model="simulated", transmitted_excerpts={transmitted_source_id: passage})

    async def entailment(**kwargs):
        calls.append("verification")
        verified.extend(claim["text"] for claim in kwargs["claims"])
        supported = [index for index, text in enumerate(verified) if text != rejected_step]
        return {"valid": len(supported) == len(verified), "supported_claim_indices": supported}

    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", articles)
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", empty)
    monkeypatch.setattr(orchestrator.case_law_connector, "search", empty)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator.settings, "juris_conversational_answer_enabled", conversational)
    monkeypatch.setattr(orchestrator, "check_provider_availability", available)
    monkeypatch.setattr(orchestrator, "analyze_question", generate)
    monkeypatch.setattr(orchestrator, "verify_claim_entailment", entailment)

    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quels sont les frais de déplacement remboursés aux agents territoriaux ?"),
        "00000000-0000-0000-0000-000000000001",
    )

    expected_batch = [passage] if include_independent_claim else []
    if conversational and include_independent_claim:
        expected_batch += [explanation, application, rejected_step, question]
    assert verified == expected_batch
    assert calls == (["generation", "verification"] if include_independent_claim else ["generation"])
    assert rejected_step not in response.answer
    assert rejected_premise not in response.answer
    if conversational and include_independent_claim:
        assert response.answer.startswith(f"{passage} [source:{transmitted_ids[0]}]\n\nConcrètement — {explanation}")
        assert "Si les faits rapportés sont confirmés — " + application in response.answer
        assert response.answer.count(question) == 1
    else:
        assert explanation not in response.answer
        assert question not in response.answer
    assert "L998-3" not in response.answer
    diagnostic, = [
        record.message for record in caplog.records
        if record.message.startswith("JURIS_CLAIM_CITATION_PRECHECK ")
    ]
    assert "rejected=1" in diagnostic
    assert "reference_missing_from_structured_metadata" in diagnostic
    assert "L998-3" not in diagnostic
    if include_independent_claim:
        assert response.verification_status == ("CONDITIONNEL" if conversational else "PARTIELLEMENT_VERIFIE")
        assert response.ai_usage["outcome"] == "ANSWERED_WITH_PARTIAL_VERIFIED_CLAIMS"
        assert f"{passage} [source:{transmitted_ids[0]}]" in response.answer
        assert response.sources[0]["excerpt"] == passage
        assert any("contrôle des références" in reason for reason in response.missing_information)
    else:
        assert response.verification_status == "NON_VERIFIE"
        assert response.diagnostic_reason == "FINAL_CITATION_REJECTED"
        assert response.ai_usage["outcome"] == "REJECTED_UNGROUNDED"


@pytest.mark.parametrize("article,quote_article,authority,expected", [
    ("2", "2", "2002-60", True),
    ("3", "2", "2002-60", False),
    ("99", "2", "2002-60", False),
    ("2", "2", "91-875", False),
])
def test_numbered_loda_reference_is_recovered_only_from_its_own_quoted_article(
    article, quote_article, authority, expected,
):
    passage = "Les heures supplémentaires peuvent être compensées par un repos."
    another = "Le montant de l'indemnité dépend des conditions réglementaires."
    source = {
        "source_id": "LEGITEXT000005632103_V20261203",
        "source_type": "LEGIFRANCE_LODA",
        "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
        "official_number": "2002-60",
        "official_source_id": "LEGITEXT000005632103",
        "title": "Décret n°2002-60",
        "full_text": f"Article 2\n{passage}\nArticle 3\n{another}",
        "citation_integrity": {
            "valid": True,
            "verification_scope": "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT",
        },
    }
    other = {**source, "source_id": "LEGITEXT000000000001_V20261203",
             "official_source_id": "LEGITEXT000000000001",
             "official_number": "91-875", "title": "Décret n°91-875"}
    claim = {"source_id": source["source_id"], "text":
             f"L'article {article} du décret n°{authority} prévoit un repos compensateur.",
             "quote": passage if quote_article == "2" else another}
    answer = orchestrator._render_integrated_claims([claim])[0]
    assert orchestrator._answer_citations_grounded(
        answer, [source, other], validated_claims=[claim],
    ) is expected


def test_loda_recovered_article_cannot_be_borrowed_by_another_claim():
    quote = "Les heures supplémentaires peuvent être compensées par un repos."
    source = {
        "source_id": "LEGITEXT000005632103_V20261203",
        "source_type": "LEGIFRANCE_LODA",
        "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
        "official_number": "2002-60",
        "official_source_id": "LEGITEXT000005632103",
        "title": "Décret n°2002-60",
        "full_text": f"Article 2\n{quote}",
        "citation_integrity": {
            "valid": True,
            "verification_scope": "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT",
        },
    }
    valid = {"source_id": source["source_id"], "text": "L'article 2 prévoit un repos.",
             "quote": quote}
    invalid = {**valid, "quote": "Une citation absente du texte officiel."}
    answer = orchestrator._render_integrated_claims([valid, invalid])[0]
    assert not orchestrator._answer_citations_grounded(
        answer, [source], validated_claims=[valid, invalid],
    )


@pytest.mark.parametrize("overrides,expected", [
    ({}, True),
    ({"version_status": "REPEALED"}, False),
    ({"requested_effective_date": None}, False),
    ({"citation_integrity": {"valid": True}}, False),
    ({"claim_eligible": False}, False),
    ({"analysis_eligible": False}, False),
    ({"semantic_relevance": "IRRELEVANT"}, False),
])
def test_documentary_fallback_accepts_dated_in_force_loda_without_redundant_flag(overrides, expected):
    passage = "Le texte officiel distingue les deux procédures visées."
    source = {
        "source_id": "LEGITEXT000005632103_V20261203",
        "source_type": "LEGIFRANCE_LODA",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {
            "valid": True,
            "verification_scope": "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT",
        },
        "analysis_eligible": True,
        "claim_eligible": True,
        "research_axis_relevant": True,
        "requested_effective_date": "2026-12-03",
        "version_status": "IN_FORCE",
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": passage,
        "excerpt": passage,
    }
    source.update(overrides)
    cards = orchestrator._verified_documentary_excerpts([source], "Quelles procédures ?", [])
    assert bool(cards) is expected
    if cards:
        assert cards[0]["excerpt"] == passage
        assert cards[0]["claim_eligible"] is False
        assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"


def test_piste_recovery_keeps_completed_dated_consultations_after_failure():
    from datetime import date
    from app.orchestrator import _recover_completed_official_searches
    code, regulatory, case = object(), object(), object()
    day = date(2026, 12, 4)
    previous = date(2025, 12, 4)
    first = {"source_id": "LEGITEXT000005632103", "excerpt": "Precise article."}
    broad = {**first, "excerpt": "Broad result."}
    completed = {
        (regulatory, ("exact instrument", day), ()): [first],
        (regulatory, ("broad question", day), ()): [broad],
        (code, ("article L822-3", day), ()): [{"source_id": "LEGIARTI000000000001"}],
        (regulatory, ("wrong date", previous), ()): [first],
    }
    articles, instruments, cases = _recover_completed_official_searches(
        completed, code_search=code, regulatory_search=regulatory, case_search=case,
        date_roles={day: "CURRENT"},
    )
    assert articles[0]["source_id"] == "LEGIARTI000000000001_V20261204"
    assert len(instruments) == 1
    assert instruments[0]["excerpt"] == "Precise article."
    assert instruments[0]["requested_effective_date"] == "2026-12-04"
    assert not cases


def test_refinement_detects_missing_independent_axis_even_with_initial_hits(monkeypatch):
    monkeypatch.setattr(orchestrator, "_local_normative_coverage",
                        lambda rows, axes, target: False)
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, source, target: axes[0] in source.get("topics", []))
    hits = [{"topics": ["congés"]}]
    assert orchestrator._needs_research_refinement([], ["congés", "discipline"], "FPT", hits)
    assert not orchestrator._needs_research_refinement([], ["congés"], "FPT", hits)
    assert not orchestrator._needs_research_refinement(
        [], ["congés", "discipline"], "FPT", [*hits, {"topics": ["discipline"]}]
    )
    assert orchestrator._needs_research_refinement([], [], "FPT", [])


def test_refinement_does_not_count_private_hits_as_coverage(monkeypatch):
    monkeypatch.setattr(orchestrator, "_local_normative_coverage",
                        lambda rows, axes, target: False)
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, source, target: axes[0] in source.get("topics", []))
    assert orchestrator._needs_research_refinement(
        [], ["congés", "discipline"], "FPT",
        [{"topics": ["congés"]}, {"topics": ["discipline"], "private_test_only": True}],
    )


def test_final_citation_cannot_borrow_article_from_unbound_source():
    source = {"source_id": "LEGIARTI000000000001", "article": "L822-1",
              "source_type": "LEGIFRANCE_API", "citation_integrity": {"valid": True}}
    unrelated = {"source_id": "LEGIARTI000000000002", "article": "L822-3",
                 "source_type": "LEGIFRANCE_API", "citation_integrity": {"valid": True}}
    claim = {"source_id": source["source_id"], "text": "L'article L822-3 prévoit une règle.",
             "quote": "Extrait du texte officiel de la première source."}
    answer = orchestrator._render_integrated_claims([claim])[0]
    assert not orchestrator._answer_citations_grounded(
        answer, [source, unrelated], validated_claims=[claim],
    )
    dependent = {**claim, "premise_source_ids": [unrelated["source_id"]]}
    answer = orchestrator._render_integrated_claims([dependent])[0]
    assert orchestrator._answer_citations_grounded(
        answer, [source, unrelated], validated_claims=[dependent],
    )


def test_documentary_fallback_preserves_longer_contiguous_passage_and_marks_truncation():
    short = "Le texte officiel fixe les conditions de la procédure."
    long = short + " " + ("Une condition complémentaire doit également être examinée. " * 22).strip()
    source = {
        "source_id": "LEGIARTI000012345678",
        "source_type": "LEGIFRANCE_API",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True},
        "analysis_eligible": True,
        "claim_eligible": True,
        "research_axis_relevant": True,
        "applicability_verified_for_date": True,
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": long,
        "analysis_excerpt": long,
        "excerpt": short,
    }
    cards = orchestrator._verified_documentary_excerpts([source], "Conditions de procédure", [])
    assert len(cards) == 1
    assert 400 < len(cards[0]["excerpt"]) <= 900
    assert cards[0]["excerpt"] in long
    assert cards[0]["excerpt_truncated"] is True
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
    assert "analysis_excerpt" not in cards[0] and "full_text" not in cards[0]
    fabricated = dict(source, analysis_excerpt=short + " Une règle inventée.")
    assert orchestrator._verified_documentary_excerpts(
        [fabricated], "Conditions de procédure", [],
    )[0]["excerpt"] == short
    assert orchestrator._verified_documentary_excerpts(
        [dict(source, semantic_relevance="UNRELATED")], "Conditions de procédure", [],
    ) == []


def test_documentary_fallback_covers_multiple_axes_without_relaxing_admission(monkeypatch):
    axes = ["accident de service", "protection fonctionnelle", "recours"]
    passage = "Le texte officiel fixe les conditions de la procédure."
    records = [{
        "source_id": f"article-{index}",
        "source_type": "LEGIFRANCE_API",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True},
        "analysis_eligible": True,
        "claim_eligible": True,
        "research_axis_relevant": True,
        "research_axis_matches": [axis],
        "applicability_verified_for_date": True,
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": passage,
        "excerpt": passage,
    } for index, axis in enumerate([axes[0], axes[0], axes[0], axes[1], axes[2]])]
    monkeypatch.setattr(orchestrator, "rerank_legal_evidence_sources",
                        lambda sources, **kwargs: list(sources))
    cards = orchestrator._verified_documentary_excerpts(records, "Question complexe", axes)
    assert len(cards) == 3
    assert {axis for card in cards for axis in card["research_axis_matches"]} == set(axes)
    assert all(card["claim_eligible"] is False for card in cards)



def test_documentary_fallback_deduplicates_before_display_budget(monkeypatch):
    passage = "Le texte officiel fixe les conditions de la procédure."
    source = {
        "source_id": "article-1",
        "source_type": "LEGIFRANCE_API",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True},
        "analysis_eligible": True,
        "claim_eligible": True,
        "research_axis_relevant": True,
        "applicability_verified_for_date": True,
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": passage,
        "excerpt": passage,
        "research_axis_matches": ["conditions"],
    }
    duplicate = {**source, "research_axis_matches": ["recours"]}
    other = {**source, "source_id": "article-2", "research_axis_matches": ["recours"]}
    third = {**source, "source_id": "article-3", "research_axis_matches": ["délais"]}
    rejected = {**third, "source_id": "invalid", "citation_integrity": {"valid": False}}
    monkeypatch.setattr(orchestrator, "rerank_legal_evidence_sources",
                        lambda sources, **kwargs: list(sources))
    cards = orchestrator._verified_documentary_excerpts(
        [source, duplicate, source, rejected, other, third],
        "Question complexe", ["conditions", "recours", "délais"],
    )
    assert [card["source_id"] for card in cards] == ["article-1", "article-2", "article-3"]
    assert cards[0]["research_axis_matches"] == ["conditions"]
    assert all(card["excerpt"] == passage and card["claim_eligible"] is False for card in cards)


def test_documentary_recovery_preserves_literal_continuous_text_with_gap():
    first = "Le texte prévoit une première condition applicable."
    gap = " Toutefois, une exception doit être examinée. "
    last = "La seconde condition est également prévue par le texte."
    source = {
        "source_id": "LEGITEXT000005632103_V20261207",
        "source_type": "LEGIFRANCE_LODA",
        "citation_integrity": {"valid": True,
                               "verification_scope": "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT"},
        "analysis_eligible": True, "claim_eligible": True, "research_axis_relevant": True,
        "requested_effective_date": "2026-12-07", "version_status": "IN_FORCE",
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": first + gap + last, "excerpt": first + " … " + last,
    }
    cards = orchestrator._verified_documentary_excerpts([source], "Conditions", [])
    assert len(cards) == 1
    assert cards[0]["excerpt"] == source["full_text"]
    assert cards[0]["excerpt_truncated"] is True
    assert cards[0]["claim_eligible"] is False
    assert not orchestrator._verified_documentary_candidates([
        {**source, "excerpt": first + " … Une disposition inventée."}
    ])
    assert not orchestrator._verified_documentary_candidates([
        {**source, "version_status": "UNKNOWN"}
    ])


def test_documentary_context_lead_does_not_promote_unknown_legal_effect():
    passage = "Le texte officiel contient une disposition relative à la procédure."
    source = {
        "source_id": "LEGITEXT000000000001_V20261207",
        "source_type": "LEGIFRANCE_LODA", "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True},
        "research_axis_relevant": True, "analysis_eligible": True,
        "claim_eligible": False, "version_status": "UNKNOWN",
        "full_text": passage, "excerpt": passage,
    }
    cards = orchestrator._documentary_context_leads([source])
    assert len(cards) == 1
    assert cards[0]["excerpt"] == passage
    assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
    assert "full_text" not in cards[0]
    assert not orchestrator._verified_documentary_candidates([source])
    for changes in (
        {"private_test_only": True}, {"research_axis_relevant": False},
        {"analysis_eligible": False}, {"citation_integrity": {"valid": False}},
        {"version_status": "REPEALED"}, {"semantic_relevance": "UNRELATED"},
        {"excerpt": "Passage inventé qui ne figure dans aucun document."},
    ):
        assert not orchestrator._documentary_context_leads([{**source, **changes}])


@pytest.mark.asyncio
@pytest.mark.parametrize("exhausted", [False, True])
async def test_simple_pipeline_keeps_persistent_graph_after_partial_neon_failure(monkeypatch, exhausted):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    class ScopedReader:
        supports_parallel_corpus_reads = True

    first = {"source_id": "permanent-first"}
    searches = []
    origins = []

    async def plan(**kwargs):
        return LegalResearchPlan(
            queries=["prime de mobilité territoriale", "indemnité de changement de résidence"],
            legal_issues=[],
        )

    async def search(conn, query, *args, **kwargs):
        searches.append(query)
        if len(searches) == 1:
            return [first]
        if exhausted:
            await asyncio.sleep(1)
        raise asyncio.TimeoutError()

    async def graph(conn, candidates, **kwargs):
        origins.extend(candidates)
        return [], [], []

    if exhausted:
        # Leave time for the first successful read before the 250 ms cleanup reserve.
        monkeypatch.setattr(orchestrator, "JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS", 0.6)
    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(orchestrator, "select_multi_source_chunks", lambda *a, **k: [])
    monkeypatch.setattr(orchestrator, "_legal_graph_queries", lambda *a, **k: ([], [], []))
    monkeypatch.setattr(orchestrator, "_citation_is_valid", lambda source: True)
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *a, **k: True)
    monkeypatch.setattr(orchestrator, "stored_reference_queries", graph)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator.settings, "juris_simple_pipeline_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_legal_graph_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_persistent_graph_enabled", True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))

    response = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quelles primes existent quand on change de résidence administrative ?"),
        "00000000-0000-0000-0000-000000000001",
        conn=ScopedReader(),
    )

    assert len(searches) >= 2
    assert origins == ([] if exhausted else [first])
    assert response.verification_status == "NON_VERIFIE"
    assert response.retrieval_mode == "LEXICAL"


def test_documentary_recovery_expands_grounded_passage_to_complete_article():
    article = ("Article 4\nLe versement dépend de la condition prévue.\n"
               "Toutefois, une exception est expressément prévue.")
    text = "Article 3\nUne autre disposition.\n\n" + article + "\n\nArticle 5\nDisposition suivante."
    source = {
        "source_type": "LEGIFRANCE_LODA",
        "full_text": text,
        "excerpt": "Le versement dépend de la condition prévue.",
    }
    passage, incomplete = orchestrator._recover_documentary_passage(source)
    assert passage == " ".join(article.split())
    assert incomplete is False
    assert "exception" in passage
    assert "Disposition suivante" not in passage


def test_documentary_recovery_retains_first_ranked_hash_verified_chunk():
    from app.legal_corpus import split_text
    text = "\n".join(f"Paragraphe juridique numéro {i} : " + "condition et exception. " * 12 for i in range(60))
    chunks = split_text(text)
    assert len(chunks) >= 3
    source = {
        "source_type": "LEGIFRANCE_LEGI",
        "full_text": text,
        "excerpt": chunks[-1] + "\n\n" + chunks[0],
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    passage, incomplete = orchestrator._recover_documentary_passage(source)
    assert passage == " ".join(chunks[-1].split())
    assert incomplete is True
    assert passage in " ".join(text.split())
    assert orchestrator._recover_documentary_passage({
        **source, "citation_integrity": {"text_hash_verified": False}
    }) == ("", False)
    assert orchestrator._recover_documentary_passage({
        **source, "excerpt": chunks[-1] + "\n\nPassage entièrement inventé."
    }) == ("", False)


def test_documentary_context_leads_fill_uncovered_axes_without_duplicate_sources():
    passage = "Le texte officiel contient une disposition relative à la procédure."
    def record(identifier, axis, **extra):
        return {
            "source_id": identifier, "source_type": "LEGIFRANCE_LODA",
            "content_kind": "FULL_TEXT", "citation_integrity": {"valid": True},
            "research_axis_relevant": True, "analysis_eligible": True,
            "claim_eligible": True, "version_status": "IN_FORCE",
            "research_axis_matches": [axis], "full_text": passage, "excerpt": passage,
            **extra,
        }
    first = record("article-1", "rémunération")
    second = record("article-2", "rémunération")
    third = record("article-3", "conditions")
    fourth = record("article-4", "recours")
    records = [first, first, second, third, fourth]
    cards = orchestrator._documentary_context_leads(
        records, axes=["rémunération", "conditions", "recours"], limit=2,
        covered_ids={"article-1"}, covered_axes={"rémunération"},
    )
    assert [card["source_id"] for card in cards] == ["article-3", "article-4"]
    assert all(card["claim_eligible"] is False for card in cards)
    assert all(card["reference_role"] == "DOCUMENTARY_LEAD_ONLY" for card in cards)
    assert len(orchestrator._documentary_context_leads([first, first])) == 1
    assert orchestrator._documentary_context_leads(records, limit=0) == []
    truncated = orchestrator._documentary_context_leads([{**first, "excerpt_truncated": True}])
    assert len(truncated) == 1
    assert truncated[0]["excerpt_truncated"] is True
    assert truncated[0]["excerpt"] == passage
    assert truncated[0]["claim_eligible"] is False
    assert orchestrator._documentary_context_leads([first])[0]["excerpt_truncated"] is False
    assert orchestrator._documentary_context_leads([first], require_direct=True) == []
    direct = {**first, "semantic_relevance": "DIRECT"}
    assert orchestrator._documentary_context_leads([direct], require_direct=True)[0]["source_id"] == first["source_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["PERSONAL_CASE", "GENERAL_INFORMATION"])
async def test_mandatory_case_law_overlaps_neon_without_duplicate_queries(monkeypatch, intent):
    import asyncio

    case_started = asyncio.Event()
    calls = {"token": 0, "case": [], "code": [], "regulatory": []}
    index_completed = False

    async def indexed(*args, **kwargs):
        nonlocal index_completed
        await asyncio.wait_for(case_started.wait(), timeout=1)
        index_completed = True
        return []

    async def token(self):
        calls["token"] += 1
        return "mock"

    async def cases(query, requested_date, **kwargs):
        calls["case"].append((query, requested_date))
        case_started.set()
        return []

    def official(kind):
        async def run(query, requested_date, **kwargs):
            calls[kind].append(index_completed)
            return []
        return run

    monkeypatch.setattr(orchestrator, "classify_question_intent", lambda question: intent)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", indexed)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", official("code"))
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", official("regulatory"))
    monkeypatch.setattr(orchestrator.case_law_connector, "search", cases)
    await orchestrator.LegalOrchestrator().ask(
        orchestrator.AskRequest(question="Mon employeur refuse ma réintégration après disponibilité. Quel recours exercer ?"),
        "00000000-0000-0000-0000-000000000001", conn=object(),
    )
    assert index_completed
    assert calls["token"] == 1
    assert calls["case"] and len(calls["case"]) == len(set(calls["case"]))
    assert calls["code"] and all(calls["code"])
    assert calls["regulatory"] and all(calls["regulatory"])


def test_contextual_fallback_ranks_duplicate_hits_before_deduplication():
    general = "Le texte officiel contient des dispositions générales sur le régime."
    specific = "Le texte officiel distingue les deux procédures visées."
    source = {
        "source_id": "LEGIARTI000012345678",
        "source_type": "LEGIFRANCE_API",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True},
        "analysis_eligible": True,
        "claim_eligible": True,
        "research_axis_relevant": True,
        "applicability_verified_for_date": True,
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "full_text": general + "\n" + specific,
        "excerpt": general,
        "semantic_relevance": "DIRECT",
        "research_axis_matches": ["regime"],
    }
    better = dict(source, excerpt=specific, research_axis_matches=["procedure"])
    invalid = dict(better, excerpt="Un passage inventé ne doit jamais être sélectionné.")
    cards = orchestrator._documentary_context_leads(
        [source, invalid, better], axes=["regime", "procedure"], covered_axes=["regime"],
    )
    assert len(cards) == 1
    assert cards[0]["excerpt"] == specific
    assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
    assert orchestrator._documentary_context_leads(
        [source, better], covered_ids=[source["source_id"]],
    ) == []


def test_single_axis_personal_case_refinement_requires_relevant_coverage(monkeypatch):
    monkeypatch.setattr(orchestrator, "_local_normative_coverage",
                        lambda rows, axes, target: any(
                            axes[0] in item.get("topics", [])
                            for batch in rows for item in batch
                        ))
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, source, target: axes[0] in source.get("topics", []))
    axes = ["discipline"]
    unrelated = {"topics": ["congés"]}
    matching = {"topics": ["discipline"]}
    assert orchestrator._needs_research_refinement([[unrelated]], axes, "FPT", [])
    assert orchestrator._needs_research_refinement([], axes, "FPT", [unrelated])
    assert orchestrator._needs_research_refinement(
        [], axes, "FPT", [dict(matching, private_test_only=True)]
    )
    assert not orchestrator._needs_research_refinement([[matching]], axes, "FPT", [])
    assert not orchestrator._needs_research_refinement([], axes, "FPT", [matching])
    assert not orchestrator._needs_research_refinement([[unrelated]], [], "FPT", [])


def test_defense_generation_reserves_admissible_decision_after_complementary_norms():
    axis = "contestation sanction"
    passage = "Le juge examine les faits reprochés et la proportionnalité de la sanction."
    norm = {
        "source_id": "code-1", "source_type": "LEGIFRANCE_API", "document_kind": "CODE",
        "claim_eligible": True, "analysis_eligible": True, "research_axis_relevant": True,
        "citation_integrity": {"valid": True}, "research_axis_matches": [axis],
    }
    decree = dict(norm, source_id="decree-1", source_type="LEGIFRANCE_LODA", document_kind="DECREE")
    decision = {
        "source_id": "CETATEXT000012345678", "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
        "document_kind": "ADMIN_CASELAW", "content_kind": "FULL_TEXT",
        "claim_eligible": True, "analysis_eligible": True, "research_axis_relevant": True,
        "citation_integrity": {"valid": True}, "research_axis_matches": [axis],
        "public_service_scope": "FPT", "temporal_status": "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
        "full_text": passage, "excerpt": passage,
    }
    fillers = [dict(norm, source_id=f"code-{index}") for index in range(2, 8)]
    rejected = [
        dict(decision, source_id="private-decision", private_test_only=True),
        dict(decision, source_id="later-decision", temporal_status="DECISION_POSTERIOR_TO_FACTS"),
        dict(decision, source_id="other-scope", public_service_scope="FPE"),
        dict(decision, source_id="metadata", content_kind="METADATA"),
    ]
    guide = {
        "source_id": "guide", "source_type": "INSTITUTIONAL_GUIDANCE",
        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY", "claim_eligible": False,
        "research_axis_relevant": True, "citation_integrity": {"valid": True},
        "legal_assurance": {"usable_for_interpretation": True},
    }
    sources = [norm, *fillers, *rejected, decree, decision, guide]
    result = orchestrator._bound_generation_sources(
        sources, [axis], limit=3, reserve_defense_case_law=True,
    )
    assert [row["source_id"] for row in result] == ["code-1", "decree-1", decision["source_id"]]
    # A guide is explanatory, never a substitute for complementary legal proof.
    assert guide not in result
    roomy = orchestrator._bound_generation_sources(
        sources, [axis], limit=5, reserve_defense_case_law=True,
    )
    assert all(item in roomy for item in (norm, decree, decision, guide))
    without = orchestrator._bound_generation_sources(sources, [axis], limit=3)
    assert decision not in without
    assert orchestrator._bound_generation_sources(
        sources, [axis], limit=2, reserve_defense_case_law=True,
    ) == [norm, decree]


def test_defense_generation_reserves_distinct_decisions_without_displacing_norms():
    axis = "contestation sanction"
    passage = "Le juge examine les faits reprochés et la proportionnalité de la sanction."
    norm = {
        "source_id": "code", "source_type": "LEGIFRANCE_API", "document_kind": "CODE",
        "claim_eligible": True, "analysis_eligible": True, "research_axis_relevant": True,
        "citation_integrity": {"valid": True}, "research_axis_matches": [axis],
    }
    decree = dict(norm, source_id="decree", source_type="LEGIFRANCE_LODA", document_kind="DECREE")
    first = {
        "source_id": "CETATEXT000012345678", "source_type": "LEGIFRANCE_CETAT_FULL_TEXT",
        "document_kind": "ADMIN_CASELAW", "content_kind": "FULL_TEXT",
        "claim_eligible": True, "analysis_eligible": True, "research_axis_relevant": True,
        "citation_integrity": {"valid": True}, "research_axis_matches": [axis],
        "public_service_scope": "FPT", "temporal_status": "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
        "full_text": passage, "excerpt": passage, "ecli": "ECLI:FR:CE:2025:TEST1",
    }
    duplicate = dict(first, source_id="CETATEXT000012345679", ecli="ecli:fr:ce:2025:test1")
    second = dict(first, source_id="CETATEXT000012345680", ecli="ECLI:FR:CAA:2025:TEST2")
    fillers = [dict(norm, source_id=f"filler-{i}") for i in range(5)]
    sources = [norm, *fillers, decree, first, duplicate, second]
    result = orchestrator._bound_generation_sources(sources, [axis], limit=4, reserve_defense_case_law=True)
    assert result == [norm, decree, first, second]
    assert orchestrator._bound_generation_sources(
        sources, [axis], limit=3, reserve_defense_case_law=True,
    ) == [norm, decree, first]
    assert orchestrator._bound_generation_sources(
        sources, [axis], limit=2, reserve_defense_case_law=True,
    ) == [norm, decree]


@pytest.mark.asyncio
async def test_cross_encoder_skip_trace_is_correlated_and_excludes_question(caplog):
    import logging

    sources = [{"source_id": "first"}, {"source_id": "second"}]
    with caplog.at_level(logging.INFO, logger=orchestrator.__name__):
        assert await orchestrator._bounded_cross_encoder_rerank(
            sources, question="SENSITIVE_TEST_TEXT", budget_seconds=0,
            request_id="synthetic-budget-audit",
        ) is sources
        assert await orchestrator._bounded_cross_encoder_rerank(
            sources[:1], question="SENSITIVE_TEST_TEXT", budget_seconds=1,
            request_id="synthetic-candidate-audit",
        ) == sources[:1]
    assert "request_id=synthetic-budget-audit reason=budget_exhausted" in caplog.text
    assert "request_id=synthetic-candidate-audit reason=insufficient_candidates" in caplog.text
    assert "SENSITIVE_TEST_TEXT" not in caplog.text



def test_refinement_reuses_verified_indexed_sources_without_expanding_public_budget(monkeypatch):
    monkeypatch.setattr(orchestrator, "is_verified_stored_normative_version",
                        lambda item: item.get("verified") is True)
    live = [{"source_type": "LEGIFRANCE_API", "source_id": f"live-{i}"} for i in range(6)]
    a = {"source_type": "LEGIFRANCE_LEGI", "source_id": "a", "verified": True}
    b = dict(a, source_id="b")
    c = dict(a, source_id="c")
    private = dict(a, source_id="private", raw_metadata={"private_test_only": True})
    transferred = dict(a, source_id="transferred", raw_payload={"transfer_status": "APPROVED"})
    rows = [[private, a], [a, transferred, b], [c], [dict(c, source_id="d")]]
    choose = orchestrator._refinement_public_evidence
    assert choose(live, rows, limit=6, include_indexed=False) == live
    assert choose(live, rows, limit=6, include_indexed=True) == [*live[:3], a, b, c]
    assert choose([], rows, limit=2, include_indexed=True) == [a, b]
    assert choose(live, rows, limit=0, include_indexed=True) == []


def test_unified_refinement_checks_the_passage_and_ignores_thematic_candidates(monkeypatch):
    point = "Délai demandé et point de départ — Quel délai pour contester la révocation ?"
    unrelated = "Le mobilier comprend deux tables et une armoire."
    thematic = "La révocation peut faire l'objet d'une contestation par l'intéressé."
    direct = "Le délai pour contester la révocation est de deux mois à compter de sa notification."
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    monkeypatch.setattr(orchestrator, "is_verified_stored_normative_version", lambda source: source["verified"])
    monkeypatch.setattr(orchestrator, "_classify_permanent_source_scope",
                        lambda *args: {"claim_eligible": True})

    def should_refine(text, *, enabled=True, verified=True):
        source = {"source_id": "test-version", "excerpt": text, "full_text": text, "verified": verified}
        return orchestrator._needs_research_refinement([], [point], "FPT", [source], unified_coverage=enabled)

    assert not should_refine(unrelated, enabled=False)
    assert should_refine(unrelated)
    assert should_refine(thematic)
    assert should_refine(direct, verified=False)
    assert not should_refine(direct)


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled, grounded, assign_axis", [
    (False, False, False), (True, False, False), (True, False, True), (True, True, True),
])
async def test_unified_coverage_surfaces_missing_point_without_planner(monkeypatch, enabled, grounded, assign_axis):
    import json
    from app.ai_provider import AIAnalysisResult
    from app.schemas import AskRequest

    passage = "Les agents territoriaux bénéficient du remboursement des frais de déplacement visés par le présent texte."
    async def articles(query, effective_date, **kwargs):
        return [{
            "source_type": "LEGIFRANCE_API", "source_id": "LEGIARTI000012345678",
            "title": "Dispositions applicables aux agents territoriaux – frais de déplacement",
            "article": "L123-4", "text": passage, "excerpt": passage,
            "applicability_verified_for_date": True, "requested_effective_date": effective_date.isoformat(),
        }]

    async def empty(*args, **kwargs):
        return []

    async def token(self):
        return "mock"

    async def available():
        return {"status": "AVAILABLE"}

    calls = []

    async def generate(**kwargs):
        calls.append("synthesis")
        source_id = kwargs["sources"][0]["source_id"]
        axes = kwargs["legal_context"]["axes_recherche_documentaire"]
        axis = next(axis for axis in axes if axis.startswith("Délai demandé")) if assign_axis else ""
        return AIAnalysisResult(content=json.dumps({"claims": [
            {"text": passage, "source_id": source_id, "quote": passage, "axis": axis},
        ]}), model="simulated", transmitted_excerpts={source_id: passage})

    async def entailment(**kwargs):
        calls.append("verification")
        assert [claim["text"] for claim in kwargs["claims"]] == [passage]
        return {"valid": True, "supported_claim_indices": [0]}

    monkeypatch.setattr(orchestrator.settings, "juris_simple_pipeline_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_unified_coverage_enabled", enabled)
    monkeypatch.setattr(orchestrator.settings, "juris_request_grounded_coverage_enabled", grounded)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", articles)
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", empty)
    monkeypatch.setattr(orchestrator.case_law_connector, "search", empty)
    monkeypatch.setattr(orchestrator, "check_provider_availability", available)
    monkeypatch.setattr(orchestrator, "analyze_question", generate)
    monkeypatch.setattr(orchestrator, "verify_claim_entailment", entailment)

    result = await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Dans quel délai dois-je demander le remboursement des frais de déplacement ?"),
        "00000000-0000-0000-0000-000000000001",
    )
    assert calls == ["synthesis", "verification"]
    assert passage in result.answer
    assert ("Délai demandé et point de départ" in result.answer) is (enabled and (not assign_axis or grounded))


def test_requested_point_reservation_requires_a_passage_addressing_that_point():
    axis = "Délai demandé et point de départ — Quel délai pour contester une décision ?"
    clones = [
        {"source_id": f"same-theme-{i}", "research_axis_matches": [axis],
         "research_axis_evidence_matches": []}
        for i in range(12)
    ]
    relevant = {"source_id": "with-deadline", "research_axis_matches": [axis],
                "research_axis_evidence_matches": [axis]}
    sources = [*clones, relevant]
    assert relevant not in orchestrator._bound_generation_sources(sources, [axis])
    assert relevant in orchestrator._bound_generation_sources(sources, [axis], request_grounded=True)


def test_live_loda_refinement_uses_live_scope_without_promoting_indexed_rows():
    passage = "Le délai pour contester le refus est de deux mois à compter de la notification."
    source = {
        "source_type": "LEGIFRANCE_LODA", "source_id": "LEGITEXT000012345678",
        "title": "Décret relatif aux agents de la fonction publique territoriale",
        "excerpt": passage, "full_text": passage + " Dispositions applicables aux collectivités territoriales.",
        "applicability_verified_for_date": True,
    }
    point = "Délai demandé et point de départ — Quel délai pour contester le refus ?"
    assert orchestrator._needs_research_refinement([], [point], "FPT", [source], unified_coverage=True)
    assert not orchestrator._needs_research_refinement(
        [], [point], "FPT", [source], unified_coverage=True, request_grounded=True,
    )
    assert orchestrator._needs_research_refinement(
        [[source]], [point], "FPT", [], unified_coverage=True, request_grounded=True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled, early_failure", [(False, False), (True, False), (True, True)])
async def test_second_regulatory_prefetch_reuses_same_query_and_date(monkeypatch, enabled, early_failure):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    index_started = asyncio.Event()
    release_index = asyncio.Event()
    planned = ["agents territoriaux remboursement du déplacement", "frais de déplacement autorité compétente"]
    regulatory = []
    code = []
    early_regulatory = []

    async def plan(**kwargs):
        return LegalResearchPlan(queries=planned, legal_issues=[])

    async def indexed(*args, **kwargs):
        index_started.set()
        await release_index.wait()
        return []

    async def token(self):
        return "mock"

    async def loda(query, effective_date, **kwargs):
        regulatory.append((query, effective_date, kwargs.get("limit")))
        if not release_index.is_set():
            early_regulatory.append(query)
            if len(early_regulatory) == (2 if enabled else 1):
                release_index.set()
            if early_failure and query == planned[1]:
                raise TimeoutError
        return []

    async def articles(query, effective_date, **kwargs):
        code.append((query, effective_date))
        return []

    async def cases(*args, **kwargs):
        return []

    monkeypatch.setattr(orchestrator.settings, "juris_parallel_regulatory_prefetch_enabled", enabled)
    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "gemini_primary_in_cooldown", lambda: False)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", indexed)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: True))
    monkeypatch.setattr(type(orchestrator.legifrance), "_get_token", token)
    monkeypatch.setattr(orchestrator.legifrance, "search_regulatory_texts", loda)
    monkeypatch.setattr(orchestrator.legifrance, "search_code_articles", articles)
    monkeypatch.setattr(orchestrator.case_law_connector, "search", cases)

    await asyncio.wait_for(orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quelles conditions pour obtenir le remboursement d'un déplacement professionnel ?"),
        "00000000-0000-0000-0000-000000000001", conn=object(),
    ), timeout=3)

    assert index_started.is_set()
    assert early_regulatory == planned[:2 if enabled else 1]
    assert len(regulatory) - len(set(regulatory)) == int(early_failure)
    assert sum(query == planned[1] for query, _, _ in regulatory) == 1 + int(early_failure)
    assert len(code) == len(set(code))
    assert all(query in [item[0] for item in regulatory] for query in planned)
    assert all(limit == 3 for _, _, limit in regulatory)


def test_generation_retains_an_authenticated_dependency_inside_the_existing_source_limit():
    from app.legal_corpus import sha256_text

    def norm(number, identifier, passage, **overrides):
        return {
            "source_id": f"CORPUS_VERSION_{identifier}", "version_id": identifier,
            "source_version_id": f"LEGIARTI{identifier:012}", "source_type": "LEGIFRANCE_LEGI",
            "source_key": "DILA_LEGI_OPEN_DATA", "source_registry_status": "VERIFIED",
            "source_full_text_ingestion_allowed": True, "official_source": True,
            "document_kind": "CODE", "content_kind": "FULL_TEXT",
            "title": f"Code général de la fonction publique — article {number}",
            "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "version_status": "IN_FORCE",
            "requested_effective_date": "2026-12-11", "public_service_scope": "FPT",
            "full_text": passage, "excerpt": passage, "text_sha256": sha256_text(passage),
            "analysis_eligible": True, "claim_eligible": True, "research_axis_relevant": True,
            "citation_integrity": {"valid": True, "text_hash_verified": True,
                                   "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
                                   "dila_legi_provenance_verified": True},
            **overrides,
        }

    axis = "conditions de la procédure territoriale"
    main = norm("L612-1", 1, "La procédure est soumise aux conditions prévues à l'article L612-3 du CGFP.",
                research_axis_matches=[axis])
    generic = norm("L612-2", 2, "Les conditions générales de la procédure sont portées à la connaissance de l'agent.")
    linked = norm("L612-3", 3, "La procédure comporte une formalité préalable auprès du service territorial.")
    assert orchestrator._bound_generation_sources([main, generic, linked], [axis], limit=2) == [main, generic]
    assert orchestrator._bound_generation_sources(
        [main, generic, linked], [axis], limit=2, reserve_linked_norms=True,
    ) == [main, linked]
    for overrides in ({"requested_effective_date": "2025-01-01"}, {"public_service_scope": "FPE"},
                      {"text_sha256": "0" * 64}, {"raw_metadata": {"private_test_only": True}}):
        assert orchestrator._bound_generation_sources(
            [main, generic, {**linked, **overrides}], [axis], limit=2, reserve_linked_norms=True,
        ) == [main, generic]


def test_generation_prefers_passage_evidence_to_repeated_theme_matches():
    axes = ["conditions", "conséquences"]
    candidates = [
        {"source_id": "mentions", "claim_eligible": True, "research_axis_matches": axes},
        {"source_id": "rule", "claim_eligible": True, "research_axis_matches": axes,
         "research_axis_evidence_matches": ["conditions"]},
        {"source_id": "effect", "claim_eligible": True, "research_axis_matches": axes,
         "research_axis_evidence_matches": ["conséquences"]},
    ]
    assert orchestrator._bound_generation_sources(candidates, axes, limit=2) == candidates[:2]
    assert orchestrator._bound_generation_sources(candidates, axes, limit=2, passage_priorities=True) == candidates[1:]


def test_exact_neon_links_precede_thematic_queries_without_increasing_cap():
    official = "LEGIARTI000000000123"
    title = "Code général de la fonction publique — article L123-4"
    broad = "décret 85-603 article 24"
    assert orchestrator._prioritize_neon_links([broad, official, title, official]) == [official, title]
    assert orchestrator._prioritize_neon_links([broad, official]) == [official, broad]
    assert orchestrator._prioritize_neon_links([broad]) == [broad]
    assert not orchestrator._is_exact_neon_link("Voir " + official)


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_exact_neon_link_priority_reallocates_optional_graph_time(monkeypatch, enabled):
    from app.ai_provider import LegalResearchPlan
    from app.schemas import AskRequest

    class ScopedReader:
        supports_parallel_corpus_reads = True

    official = "LEGIARTI000000000123"
    searches, graph_calls = [], []

    async def plan(**kwargs):
        return LegalResearchPlan(
            queries=["prime de mobilité territoriale", "indemnité de changement de résidence"],
            legal_issues=[],
        )

    async def search(conn, query, *args, **kwargs):
        searches.append(query)
        return [{"source_id": "permanent-first"}] if len(searches) == 1 else []

    async def graph(conn, candidates, **kwargs):
        graph_calls.append(True)
        return [], [], []

    monkeypatch.setattr(orchestrator, "plan_legal_research", plan)
    monkeypatch.setattr(orchestrator, "search_legal_corpus", search)
    monkeypatch.setattr(orchestrator, "select_multi_source_chunks", lambda *a, **k: [])
    monkeypatch.setattr(orchestrator, "_legal_graph_queries", lambda *a, **k: ([official], [], []))
    monkeypatch.setattr(orchestrator, "_citation_is_valid", lambda source: True)
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *a, **k: True)
    monkeypatch.setattr(orchestrator, "stored_reference_queries", graph)
    monkeypatch.setattr(orchestrator.settings, "cgfp_enabled", False)
    monkeypatch.setattr(orchestrator.settings, "juris_simple_pipeline_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_legal_graph_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_persistent_graph_enabled", True)
    monkeypatch.setattr(orchestrator.settings, "juris_evidence_continuity_enabled", False)
    monkeypatch.setattr(orchestrator.settings, "juris_article_links_enabled", False)
    monkeypatch.setattr(orchestrator.settings, "juris_neon_exact_priority_enabled", enabled)
    monkeypatch.setattr(type(orchestrator.legifrance), "configured", property(lambda self: False))

    await orchestrator.LegalOrchestrator().ask(
        AskRequest(question="Quelles primes existent quand on change de résidence administrative ?", public_service="FPT"),
        "00000000-0000-0000-0000-000000000001",
        conn=ScopedReader(),
    )

    assert searches.count(official) == 1
    assert graph_calls == ([] if enabled else [True])


def test_early_public_rerank_candidates_are_bounded_and_do_not_admit_excluded_sources(monkeypatch):
    public = [{"source_id": str(i), "analysis_eligible": True, "public": True,
               "citation_integrity": {"valid": True}, "temporal_ok": True} for i in range(14)]
    private = {**public[0], "source_id": "private", "public": False}
    invalid = {**public[0], "source_id": "invalid", "citation_integrity": {"valid": False}}
    wrong_date = {**public[0], "source_id": "date", "temporal_ok": False}
    wrong_scope = {**public[0], "source_id": "scope", "analysis_eligible": False}
    monkeypatch.setattr(orchestrator, "_groq_standard_source", lambda s: s["public"])
    monkeypatch.setattr(orchestrator, "_citation_is_valid", lambda s: s["citation_integrity"]["valid"])
    monkeypatch.setattr(orchestrator, "_ai_source_temporally_eligible", lambda s: s["temporal_ok"])
    monkeypatch.setattr(orchestrator, "rerank_legal_evidence_sources",
                        lambda sources, **kwargs: list(reversed(sources)))
    all_sources = [private, invalid, wrong_date, wrong_scope, *public]
    candidates = orchestrator._early_public_rerank_candidates(all_sources, "question", ["axe"], 30)
    assert candidates == list(reversed(public))[:10]
    assert candidates[0] is public[-1]
    assert orchestrator._early_public_rerank_candidates(all_sources, "question", [], 4) == list(reversed(public))[:4]
    assert len(all_sources) == 18


@pytest.mark.asyncio
async def test_early_scoring_updates_original_candidates_without_reordering_them(monkeypatch):
    sources = [{"source_id": str(i), "excerpt": "Passage officiel"} for i in range(4)]
    candidates = [sources[3], sources[1]]
    monkeypatch.setattr(orchestrator, "score_sources_with_cross_encoder",
                        lambda records, **kwargs: {0: 0.1, 1: 2.0})
    monkeypatch.setattr(orchestrator.settings, "juris_cross_encoder_guard_min_score", None)
    assert await orchestrator._early_cross_encoder_scoring(
        candidates, question="question", budget_seconds=1,
    ) == 0
    assert sources[3]["cross_encoder_score"] == 0.1
    assert sources[1]["cross_encoder_score"] == 2.0
    assert "cross_encoder_score" not in sources[0]
    assert [s["source_id"] for s in sources] == ["0", "1", "2", "3"]
