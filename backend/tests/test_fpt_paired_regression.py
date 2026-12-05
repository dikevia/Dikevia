import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from fpt_paired_regression import compare


def row(i=1, status="PARTIELLEMENT_VERIFIE", elapsed=1000, timeout=False):
    return {"id": f"FPT-{i:03d}", "question": f"Question {i}",
            "answer": "Test answer", "verification_status": status,
            "elapsed_ms": elapsed, "deadline_exceeded": timeout}


def report(*rows, fingerprint="same"):
    return {"benchmark": "FPT_Juridique_100_Questions",
            "questions_sha256": fingerprint, "responses": list(rows)}


def test_improvement_is_not_legal_release():
    result = compare(report(row()), report(row(elapsed=900)))
    assert result["technical_gate"] == "PASS"
    assert result["legal_gate"] == "HUMAN_REVIEW_REQUIRED"
    assert result["release_authorized"] is False


def test_new_abstention_not_hidden_by_new_conclusion():
    result = compare(report(row(), row(2, "NON_VERIFIE")),
                     report(row(status="NON_VERIFIE"), row(2)))
    assert result["lost_conclusions"] == ["FPT-001"]
    assert result["gained_conclusions"] == ["FPT-002"]
    assert result["technical_gate"] == "FAIL"


def test_latency_and_timeout():
    result = compare(report(row()), report(row(elapsed=1100, timeout=True)))
    assert not result["checks"]["no_higher_mean_latency"]
    assert not result["checks"]["no_additional_server_timeouts"]


def test_partial_campaign_reports_overlap_but_blocks_gate():
    result = compare(report(row(), row(2)), report(row()))
    assert result["matched_count"] == 1
    assert result["baseline_only"] == ["FPT-002"]
    assert result["technical_gate"] == "FAIL"


def test_missing_deadline_blocks_gate():
    result = compare(report(row()), report(row(timeout=None)))
    assert not result["checks"]["known_deadlines"]


def test_mismatched_fingerprint_rejected():
    with pytest.raises(ValueError, match="Different question sets"):
        compare(report(row()), report(row(), fingerprint="other"))


def test_mismatched_question_rejected():
    changed = row()
    changed["question"] = "Different question"
    with pytest.raises(ValueError, match="Question mismatch"):
        compare(report(row()), report(changed))


def test_duplicate_ids_rejected():
    with pytest.raises(ValueError):
        compare(report(row(), row()), report(row()))


def test_no_overlap_rejected():
    with pytest.raises(ValueError, match="No matching cases"):
        compare(report(row()), report(row(2)))


def test_invalid_latency_rejected():
    with pytest.raises(ValueError, match="Invalid latency"):
        compare(report(row()), report(row(elapsed=-1)))
