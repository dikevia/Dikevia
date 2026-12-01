"""Behavioral checks for the FPT source-candidate precision audit."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location(
    "audit_fpt_benchmark_sources", SCRIPTS / "audit_fpt_benchmark_sources.py"
)
assert SPEC and SPEC.loader
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def test_diagnostic_covers_all_fpt_questions_without_claiming_legal_accuracy():
    report = audit.analyze(str(audit.DATASET))
    assert report["summary"]["questions"] == 100
    assert len(report["cases"]) == 100
    assert report["juris_answers_evaluated"] == 0
    assert report["legal_reliability_percent"] is None
    assert report["source_validity_human_certified"] is False
    assert report["audit_kind"] == "CANDIDATE_SOURCE_PRECISION_NOT_LEGAL_RELIABILITY"


def test_repeated_bundles_of_sources_are_flagged_for_human_review():
    report = audit.analyze(str(audit.DATASET))
    assert any(group["number_of_cases"] >= 10 for group in report["repeated_source_bundles"])
    assert report["summary"]["cases_in_repeated_bundles_of_three_or_more"] >= 60
    assert "SAME_SOURCE_BUNDLE_AS_OTHER_DISTINCT_CASES" in report["issue_counts"]


def test_nbi_reference_fix_is_specific_and_not_falsely_human_certified():
    report = audit.analyze(str(audit.DATASET))
    nbi = next(item for item in report["cases"] if item["id"] == "FPT-034")
    assert nbi["candidate_count"] >= 2
    assert any("JORFTEXT000000427162" in url for url in nbi["candidate_urls"])
    assert "CANDIDATE_SOURCES_NOT_HUMAN_VALIDATED" in nbi["issues"]


def test_diagnostic_flags_duplicates_and_generic_cgfp_references_without_deleting_them():
    report = audit.analyze(str(audit.DATASET))
    assert report["summary"]["distinct_urls"] < report["summary"]["candidate_references"]
    assert report["issue_counts"].get("GENERAL_CGFP_URL_ONLY_ONE_OF_THE_REFERENCES", 0) >= 30
    assert all(c["status"] == "HUMAN_REVIEW_REQUIRED" for c in report["cases"])
