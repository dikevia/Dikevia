"""Exercise the local comparer against representative native benchmark exports."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "compare_native_fpt_runs.py"


def _row(case_id, elapsed_ms, mode, *, question=None, status="NON_VERIFIE", **extra):
    return {
        "id": case_id,
        "question": question if question is not None else f"Private question {case_id}",
        "answer": "Private answer",
        "request_id": "private-request-id",
        "verification_status": status,
        "sources": [{"title": "Private source"}],
        "elapsed_ms": elapsed_ms,
        "benchmark_retrieval_mode": mode,
        **extra,
    }


def _export(path, rows):
    path.write_text(json.dumps({
        "benchmark": "FPT_Juridique_100_Questions",
        "schema_version": "1.0",
        "questions_total": 100,
        "responses_collected": len(rows),
        "legal_validation": "HUMAN_REVIEW_NOT_PERFORMED",
        "reliability_percent": None,
        "responses": rows,
    }), encoding="utf-8")
    return path


def _compare(*paths):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, paths)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_legacy_client_tags_are_reported_without_claiming_server_execution(tmp_path):
    baseline = _export(tmp_path / "baseline.json", [
        _row("FPT-001", 10_000, "LEXICAL_FALLBACK"),
        _row("FPT-002", 30_000, "HYBRID_REQUESTED", status="PARTIELLEMENT_VERIFIE"),
        _row("FPT-003", 9_000, "NOT_RECORDED", sources=[]),
    ])

    result = _compare(baseline)

    assert result.returncode == 0, result.stderr
    assert "private" not in result.stdout.lower()
    report = json.loads(result.stdout)["baseline"]
    assert report["server_mode_counts"] == {"UNREPORTED": 3}
    assert report["legacy_client_tag_counts"] == {"HYBRID_REQUESTED": 1, "LEXICAL_FALLBACK": 1}
    assert report["responses_collected"] == 3
    assert report["questions_total"] == 100
    assert report["with_source_cards"] == 2
    assert report["verification_status_counts"]["NON_VERIFIE"] == 2
    assert report["verification_status_counts"]["PARTIELLEMENT_VERIFIE"] == 1
    assert report["latency_ms"] == {
        "samples": 3, "min": 9_000, "mean": 49_000 / 3, "p50": 10_000,
        "p95": 28_000, "max": 30_000, "under_10s": 1, "under_30s": 2,
    }


def test_pairs_identical_questions_and_reports_server_mode_transitions(tmp_path):
    baseline = _export(tmp_path / "baseline.json", [
        _row("FPT-001", 20_000, "LEXICAL", retrieval_mode="LEXICAL"),
        _row("FPT-002", 22_000, "LEXICAL", retrieval_mode="LEXICAL"),
        _row("FPT-003", 10_000, "LEXICAL_FALLBACK"),
        _row("FPT-004", 1_000, "LEXICAL", retrieval_mode="LEXICAL"),
        _row("FPT-006", 4_000, "LEXICAL"),
    ])
    candidate = _export(tmp_path / "candidate.json", [
        _row("FPT-002", 12_000, "HYBRID", status="CONDITIONNEL", revision="1234567", deadline_exceeded=True),
        _row("FPT-001", 15_000, "HYBRID", retrieval_mode="HYBRID", status="PARTIELLEMENT_VERIFIE", deadline_exceeded=False),
        _row("FPT-003", 19_000, "LEXICAL_FALLBACK", retrieval_mode="LEXICAL_FALLBACK"),
        _row("FPT-004", 60_000, "HYBRID", question="Different private question"),
        _row("FPT-005", 1_000, "NOT_RUN", retrieval_mode="NOT_RUN"),
    ])
    result = _compare(baseline, candidate)

    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["candidate"]["server_mode_counts"] == {
        "HYBRID": 3, "LEXICAL_FALLBACK": 1, "NOT_RUN": 1,
    }
    assert report["candidate"]["legacy_client_tag_counts"] == {}
    assert report["candidate"]["revision_counts"] == {"1234567": 1, "UNREPORTED": 4}
    assert report["candidate"]["server_deadline_known_count"] == 2
    assert report["candidate"]["server_deadline_exceeded_count"] == 1
    assert report["candidate"]["server_deadline_rate"] is None
    assert report["candidate"]["by_server_mode"]["LEXICAL_FALLBACK"]["latency_ms"]["p95"] == 19_000
    paired = report["paired"]
    assert paired["same_question"] == 3
    assert paired["changed_question"] == 1
    assert paired["baseline_only"] == paired["candidate_only"] == 1
    lexical_to_hybrid, legacy_to_confirmed = paired["by_server_mode_transition"]
    assert lexical_to_hybrid["baseline_mode"] == "LEXICAL"
    assert lexical_to_hybrid["candidate_mode"] == "HYBRID"
    assert lexical_to_hybrid["pairs"] == 2
    assert lexical_to_hybrid["baseline_latency_ms"]["p50"] == 21_000
    assert lexical_to_hybrid["candidate_latency_ms"]["p50"] == 13_500
    assert lexical_to_hybrid["latency_delta_ms"]["p50"] == -7_500
    assert lexical_to_hybrid["verification_status_transitions"] == [
        {"baseline": "NON_VERIFIE", "candidate": "CONDITIONNEL", "count": 1},
        {"baseline": "NON_VERIFIE", "candidate": "PARTIELLEMENT_VERIFIE", "count": 1},
    ]
    assert legacy_to_confirmed["baseline_mode"] == "UNREPORTED"
    assert legacy_to_confirmed["candidate_mode"] == "LEXICAL_FALLBACK"


@pytest.mark.parametrize(("corruption", "reason"), [
    ("duplicate", "duplicate case ID"),
    ("invalid latency", "invalid elapsed_ms"),
    ("count mismatch", "responses_collected"),
])
def test_rejects_malformed_exports_without_exposing_record_content(tmp_path, corruption, reason):
    row = _row("FPT-001", -1 if corruption == "invalid latency" else 1, "LEXICAL")
    path = _export(tmp_path / "bad.json", [row, row] if corruption == "duplicate" else [row])
    if corruption == "count mismatch":
        doc = json.loads(path.read_text())
        doc["responses_collected"] = 2
        path.write_text(json.dumps(doc))

    result = _compare(path)

    assert result.returncode == 2
    assert result.stdout == ""
    assert reason in result.stderr
    assert "private" not in result.stderr.lower()


def test_unseen_cases_are_disjoint_from_the_native_100_question_pack():
    native = json.loads((ROOT / "android/app/src/main/assets/fpt_questions_100.json").read_text())
    holdout = json.loads((ROOT / "docs/quality/juris_unseen_eval_v1.json").read_text())

    def questions(dataset):
        return {" ".join(case["question"].casefold().split()) for case in dataset["cases"]}

    assert len(questions(holdout)) == len(holdout["cases"]) > 0
    assert {case["id"] for case in native["cases"]}.isdisjoint(case["id"] for case in holdout["cases"])
    assert questions(holdout).isdisjoint(questions(native))
