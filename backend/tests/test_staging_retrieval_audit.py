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
    assert audit.score_rankings(results, {}, 3)["hybrid"]["recall_at_k"] is None
    labels = {"FPT-001": {("LEGIFRANCE_LODA", "one"), ("LEGIFRANCE_LODA", "two")}}

    scores = audit.score_rankings(results, labels, 3)

    assert scores["hybrid"] == {
        "evaluated_queries": 1, "total_queries": 2, "recall_at_k": 0.5, "mrr_at_k": 0.5,
    }
    assert scores["lexical"]["mrr_at_k"] == 0.0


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
