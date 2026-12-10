"""Holdout and segment experiment contracts. No live model, database or credentials."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import fpt_benchmark as benchmark  # noqa: E402
import audit_segment_embeddings as segments  # noqa: E402


def test_holdout_has_exactly_100_distinct_cases_and_pending_oracle():
    path = ROOT / "docs" / "quality" / "juris_holdout_v1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = benchmark.validate_dataset(str(path))
    assert [row["id"] for row in rows] == benchmark.HOLDOUT_IDS
    assert len({row["question"] for row in rows}) == 100
    assert not benchmark.holdout_oracle_complete(data)
    assert benchmark.holdout_quality_summary(data, {}, reviewed=0)["exploitable_rate"] is None
    data["release_gate"]["gold_answers"] = "HUMAN_VALIDATED"
    assert not benchmark.holdout_oracle_complete(data)


def test_segment_offsets_reconstruct_original_unicode_and_cover_chunk():
    text = ("Élément en français.\n" * 250) + "Fin de la disposition."
    offsets = segments.segment_positions(text)
    assert len(offsets) > 1
    assert offsets[0][0] == 0 and offsets[-1][1] == len(text)
    assert all(0 <= start < end <= len(text) and end - start <= 500 for start, end in offsets)
    assert all(0 < previous[1] - following[0] <= 60 for previous, following in zip(offsets, offsets[1:]))
    assert text[offsets[-1][0]:offsets[-1][1]].endswith("Fin de la disposition.")


def test_segment_ranking_deduplicates_source_and_limits_result_slots():
    q = [1.0, 0.0]
    hits = segments.top_hits(q, [(("CODE", "one"), [0.6, 0.8]), (("CODE", "one"), [1.0, 0.0]),
                                 (("DECREE", "two"), [0.8, 0.6])], 2)
    assert [hit["source_id"] for hit in hits] == ["one", "two"]
    assert hits[0]["cosine_similarity"] == 1.0


def test_adviser_metrics_do_not_score_unvalidated_or_incomplete_reviews(monkeypatch):
    checks = dict.fromkeys(benchmark.ADVISER_CHECKS, True)
    checks["context_continuity"] = "NOT_APPLICABLE"
    reviews = {case_id: {"reviewer": "Synthetic fixture", "adviser_checks": dict(checks)}
               for case_id in benchmark.HOLDOUT_IDS}
    result = benchmark.adviser_quality_summary({}, reviews, reviewed=100)
    assert not result["complete"]
    assert result["dimensions"] is None
    monkeypatch.setattr(benchmark, "holdout_oracle_complete", lambda dataset: True)
    assert benchmark.adviser_quality_summary({}, reviews, reviewed=99)["dimensions"] is None
    reviews["HOLDOUT-001"]["adviser_checks"]["context_continuity"] = True
    assert benchmark.adviser_quality_summary({}, reviews, reviewed=100)["dimensions"] is None
    reviews["HOLDOUT-001"]["adviser_checks"]["context_continuity"] = "NOT_APPLICABLE"
    reviews["HOLDOUT-001"]["adviser_checks"]["natural_dialogue"] = "NOT_APPLICABLE"
    assert benchmark.adviser_quality_summary({}, reviews, reviewed=100)["dimensions"] is None


def test_adviser_metrics_report_denominators_without_treating_na_as_pass(monkeypatch):
    monkeypatch.setattr(benchmark, "holdout_oracle_complete", lambda dataset: True)
    checks = dict.fromkeys(benchmark.ADVISER_CHECKS, True)
    checks["context_continuity"] = "NOT_APPLICABLE"
    reviews = {case_id: {"reviewer": "Synthetic fixture", "adviser_checks": dict(checks)}
               for case_id in benchmark.HOLDOUT_IDS}
    reviews["HOLDOUT-001"]["adviser_checks"]["relevant_counterargument"] = "NOT_APPLICABLE"
    reviews["HOLDOUT-002"]["adviser_checks"]["relevant_counterargument"] = False
    result = benchmark.adviser_quality_summary({}, reviews, reviewed=100)
    assert result["complete"]
    assert result["dimensions"]["relevant_counterargument"] == {
        "applicable": 99, "passed": 98, "pass_rate": 98 / 99, "not_applicable": 1,
    }
    assert result["dimensions"]["context_continuity"] == {
        "applicable": 0, "passed": 0, "pass_rate": None, "not_applicable": 100,
    }


def test_holdout_difficulties_cover_each_fixed_case_once():
    import copy

    data = benchmark.load_json(str(ROOT / "docs" / "quality" / "juris_holdout_v1.json"))
    levels = benchmark.holdout_difficulty(data)
    assert set(levels) == set(benchmark.HOLDOUT_IDS)
    assert set(levels.values()) == set(benchmark.DIFFICULTY_LEVELS)
    bad = copy.deepcopy(data)
    direct, conditional, _ = benchmark.DIFFICULTY_LEVELS
    bad["difficulty_levels"][conditional].append(bad["difficulty_levels"][direct][0])
    import pytest
    with pytest.raises(ValueError, match="dupliqué"):
        benchmark.holdout_difficulty(bad)
