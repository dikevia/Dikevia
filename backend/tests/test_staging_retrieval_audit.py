import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import audit_staging_vector_retrieval as audit


def ref(identifier, source_type="LEGIFRANCE_LODA"):
    return {"source_type": source_type, "source_id": identifier}


def test_rankings_require_judgments_and_count_unique_relevant_sources():
    results = [
        {"case_id": "FPT-001", "method": "hybrid", "top_hits": [ref("noise"), ref("one"), ref("one")]},
        {"case_id": "FPT-002", "method": "hybrid", "top_hits": [ref("two")]},
        {"case_id": "FPT-001", "method": "lexical", "top_hits": [ref("one", "CGFP_SNAPSHOT")]},
    ]
    no_judgments = audit.score_rankings(results, {}, 3)["hybrid"]
    assert no_judgments["recall_at_k"] is None
    assert no_judgments["ndcg_at_k"] is None
    labels = {"FPT-001": {("LEGIFRANCE_LODA", "one"), ("LEGIFRANCE_LODA", "two")}}

    scores = audit.score_rankings(results, labels, 3)

    assert scores["hybrid"] == {
        "evaluated_queries": 1, "total_queries": 2, "recall_at_k": 0.5, "mrr_at_k": 0.5,
        "ndcg_at_k": 0.386853,
    }
    assert scores["lexical"]["mrr_at_k"] == 0.0
    assert scores["lexical"]["ndcg_at_k"] == 0.0


def test_ndcg_is_normalized_at_the_rank_cutoff():
    result = {"case_id": "FPT-001", "method": "hybrid", "top_hits": [ref("one"), ref("two")]}
    labels = {"FPT-001": {("LEGIFRANCE_LODA", "one"), ("LEGIFRANCE_LODA", "two")}}
    assert audit.score_rankings([result], labels, 1)["hybrid"]["ndcg_at_k"] == 1.0


def test_candidate_labels_are_rejected_until_human_review_is_declared(tmp_path):
    path = tmp_path / "judgments.json"
    as_of = date(2026, 12, 2)
    payload = {"status": "NOT_EVALUATED", "as_of": as_of.isoformat(), "cases": {"FPT-001": [ref("one")]}}
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="revue humaine"):
        audit.load_judgments(path, {"FPT-001"}, as_of)

    payload["status"] = "HUMAN_VALIDATED"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert audit.load_judgments(path, {"FPT-001"}, as_of) == {"FPT-001": {("LEGIFRANCE_LODA", "one")}}
    with pytest.raises(ValueError, match="identifiants"):
        audit.load_judgments(path, {"FPT-002"}, as_of)
    with pytest.raises(ValueError, match="date documentaire"):
        audit.load_judgments(path, {"FPT-001"}, date(2026, 12, 1))


@pytest.mark.asyncio
async def test_vector_query_excludes_private_passages_and_projects_references_only():
    class Connection:
        async def fetch(self, query, *args):
            assert "coalesce(d.raw_metadata ->> 'private_test_only', 'false') != 'true'" in query
            assert "left(c.content" not in query
            return [{**ref("one"), "title": "Public", "cosine_distance": 0.25}]

    rows = await audit._vector_hits(Connection(), [1.0], date(2026, 12, 2), 5)
    result = audit.public_reference({**rows[0], "full_text": "must not be exported"})

    assert result["cosine_similarity"] == 0.75
    assert "full_text" not in result


def test_pilot_audit_uses_the_manifest_selection():
    cases = audit.load_evaluation_cases(pilot=True)
    assert len(cases) == 15
    assert cases[0]["id"] == "FPT-001"
    assert cases[1]["id"] == "FPT-007"


def test_source_mix_separates_jurisprudence_and_counts_occurrences_without_relevance():
    decision = ref("OPEN_DATA_JA_fixture", "OTHER_OFFICIAL")
    results = [
        {"case_id": "FPT-001", "method": "hybrid", "top_hits": [decision, decision, ref("other", "OTHER_OFFICIAL")]},
        {"case_id": "FPT-002", "method": "hybrid", "top_hits": [decision, ref("law")]},
        {"case_id": "FPT-001", "method": "lexical", "top_hits": [ref("law"), ref("other", "OTHER_OFFICIAL"), decision]},
    ]
    report = audit.source_mix_metrics(results, 2)
    assert report["hybrid"]["total_ranked_occurrences"] == 4
    assert report["hybrid"]["by_family"]["JUSTICE_ADMIN_OPEN_DATA"] == {
        "ranked_occurrences": 3, "queries_with_family": 2, "distinct_source_ids": 1,
    }
    assert "JUSTICE_ADMIN_OPEN_DATA" not in report["lexical"]["by_family"]
    assert report["lexical"]["by_family"]["OTHER_OFFICIAL"]["ranked_occurrences"] == 1
    assert "recall_at_k" not in report["hybrid"]


@pytest.mark.parametrize("title,expected", [
    ("Heures supplémentaires dans la fonction publique territoriale", "FPT"),
    ("Évaluation professionnelle dans la fonction publique d’État (FPE)", "FPE"),
    ("Formation dans la fonction publique de l'État", "FPE"),
    ("Heures supplémentaires dans la fonction publique hospitalière", "FPH"),
    ("Fonction publique hospitalière et fonction publique territoriale", None),
    ("Les agents publics", None),
])
def test_explicit_guidance_title_scope_does_not_infer_ambiguous_titles(title, expected):
    assert audit.explicit_guidance_title_scope({
        "title": title, "source_type": "SERVICE_PUBLIC_PART",
    }) == expected
    assert audit.explicit_guidance_title_scope({
        "title": title, "source_type": "LEGIFRANCE_LEGI",
    }) is None


def test_guidance_scope_metrics_respects_rank_and_case_denominators():
    hospital = {**ref("F595", "SERVICE_PUBLIC_PART"),
                "title": "Heures supplémentaires dans la fonction publique hospitalière"}
    territorial = {**ref("F32390", "SERVICE_PUBLIC_PART"),
                   "title": "Heures supplémentaires dans la fonction publique territoriale"}
    results = [
        {"case_id": "FPT-001", "method": "hybrid", "top_hits": [hospital, territorial]},
        {"case_id": "FPT-002", "method": "hybrid", "top_hits": [territorial, hospital]},
        {"case_id": "FPT-003", "method": "hybrid", "top_hits": []},
        {"case_id": "FPT-001", "method": "lexical", "top_hits": [territorial, hospital]},
    ]
    report = audit.guidance_scope_metrics(results, 1)
    assert report["hybrid"] == {
        "target": "FPT", "total_queries": 3,
        "different_branch_title_occurrences": 1,
        "queries_with_different_branch_title": 1,
        "queries_with_different_branch_title_at_rank_1": 1,
    }
    assert report["lexical"]["different_branch_title_occurrences"] == 0
    assert audit.guidance_scope_metrics(results, 2)["hybrid"]["different_branch_title_occurrences"] == 2


def test_baseline_uses_three_comparable_production_search_modes():
    assert audit.retrieval_methods("baseline") == ("lexical", "semantic", "hybrid")
    assert audit.retrieval_methods("comparison") == ("lexical", "hybrid")
    assert audit.retrieval_methods("vector_only") == ("vector_only",)


@pytest.mark.asyncio
@pytest.mark.parametrize("name,expected_vector,semantic_only", [
    ("lexical", False, False), ("semantic", True, True), ("hybrid", True, False),
])
async def test_baseline_keeps_common_corpus_search_and_only_switches_mode(monkeypatch, name, expected_vector, semantic_only):
    from app import legal_corpus

    vector = [0.0] * 383 + [1.0]
    as_of = date(2026, 12, 11)
    conn = object()
    async def search(actual_conn, query, requested_date, **kwargs):
        assert (actual_conn, query, requested_date) == (conn, "question", as_of)
        assert kwargs == {"limit": 12, "query_embedding": vector if expected_vector else None,
                          "semantic_only": semantic_only}
        return [ref("one")]
    monkeypatch.setattr(legal_corpus, "search_legal_corpus", search)
    assert await audit._ranked_hits(conn, "question", as_of, 12, name, vector) == [ref("one")]


def test_literal_graph_ablation_reports_counts_on_identical_passages():
    start = "Une première disposition décrit la procédure territoriale."
    end = "La demande répond aux conditions de l'article L612-1 du CGFP."
    public = {
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    origin = {**public, "source_id": "origin", "excerpt": start + "\n\n" + end,
              "full_text": start + " Cette section est omise. " + end}
    target = {**public, "source_id": "target", "title": "Code général de la fonction publique — article L612-1",
              "excerpt": start, "full_text": start}
    assert audit.reference_lead_counts([origin, target]) == {
        "contiguous": {"leads": 0, "leads_with_matching_candidate": 0},
        "literal_fragments": {"leads": 1, "leads_with_matching_candidate": 1},
    }
