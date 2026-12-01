"""No regression: legal quality and source approvals cannot be fabricated by CI."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
SPEC = importlib.util.spec_from_file_location(
    "legal_release_readiness", SCRIPTS / "legal_release_readiness.py",
)
assert SPEC and SPEC.loader
import sys
sys.path.insert(0, str(SCRIPTS))
readiness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(readiness)
DATASET = ROOT / "docs" / "quality" / "fpt_chatbot_eval_v1.json"


def test_canonical_100_case_legal_recipe_is_explicitly_blocked_without_human_review():
    report = readiness.build_readiness(str(DATASET))
    assert report["release_status"] == "BLOCKED_PENDING_LEGAL_VALIDATION"
    assert report["counts"] == {
        "cases": 100,
        "gold_human_validated": 0,
        "real_answers_collected": 0,
        "human_reviews_completed": 0,
        "critical_failures": 0,
    }
    assert len(report["categories"]) == 10
    assert all(category["total"] == 10 for category in report["categories"].values())
    assert len(report["cases"]) == 100
    assert all(not case["gold_validated"] for case in report["cases"])
    assert "REFERENCE_JURIDIQUE_NON_VALIDEE" in report["blocking_reasons"]


def test_candidate_official_sources_are_not_silently_counted_as_verified_gold():
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    case = dataset["cases"][0]
    assert case["candidate_sources"]
    assert readiness._has_human_gold_reference(case) is False


def test_human_gold_requires_evidence_and_reviewer():
    case = {
        "gold_answer_status": "HUMAN_VALIDATED",
        "gold_answer": "Réponse juridique validée par un professionnel",
        "gold_reviewer": "Référent FPT",
        "gold_reviewed_at": "2026-12-01",
        "gold_sources": [{"url": "https://www.legifrance.gouv.fr/test",
                          "verification_status": "human_verified"}],
    }
    assert readiness._has_human_gold_reference(case) is True
    assert readiness._has_human_gold_reference({**case, "gold_reviewer": ""}) is False
    assert readiness._has_human_gold_reference({**case, "gold_sources": [
        {"url": "https://example.test", "verification_status": "candidate_not_yet_human_validated"}
    ]}) is False


def test_response_has_to_contain_real_answer_status_and_sources_field():
    assert readiness._response_complete({
        "answer": "Réponse", "sources": [], "verification_status": "NON_VERIFIE"
    })
    for malformed in (
        {"answer": " ", "sources": [], "verification_status": "VERIFIE"},
        {"answer": "Réponse", "sources": [], "verification_status": "verified"},
        {"answer": "Réponse", "verification_status": "VERIFIE"},
    ):
        assert readiness._response_complete(malformed) is False


def test_human_review_requires_assessor_date_and_checked_sources():
    review = {
        "evaluations": dict.fromkeys(readiness.CANONICAL_DIMENSIONS, 2),
        "question_relevance": True,
        "source_support": True,
        "severite": "conforme",
        "reviewer": "Juriste FPT",
        "reviewed_at": "2026-12-01",
        "sources_officielles_de_controle": ["Légifrance article vérifié"],
    }
    assert readiness._human_review_complete(review) is True
    assert readiness._human_review_complete({**review, "reviewer": ""}) is False
    assert readiness._human_review_complete({**review, "sources_officielles_de_controle": []}) is False
    assert readiness._human_review_complete({**review, "evaluations": {
        **review["evaluations"], "legal_accuracy": True,
    }}) is False


def test_missing_or_unexpected_response_ids_cannot_pass_recipe(tmp_path):
    p = tmp_path / "responses.json"
    p.write_text(json.dumps({"responses": [
        {"id": "NOT-IN-DATASET", "answer": "Fausses données"}
    ]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Identifiants inconnus"):
        readiness.build_readiness(str(DATASET), str(p))


def test_partial_real_responses_never_claim_release_readiness(tmp_path):
    p = tmp_path / "responses.json"
    p.write_text(json.dumps({"responses": [
        {"id": "FPT-001", "answer": "Réponse de test non validée",
         "verification_status": "NON_VERIFIE", "sources": []},
    ]}), encoding="utf-8")
    report = readiness.build_readiness(str(DATASET), str(p))
    assert report["counts"]["real_answers_collected"] == 1
    assert report["counts"]["human_reviews_completed"] == 0
    assert report["release_status"] == "BLOCKED_PENDING_LEGAL_VALIDATION"
