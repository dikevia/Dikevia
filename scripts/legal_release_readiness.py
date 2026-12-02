#!/usr/bin/env python3
"""Auditable, offline legal-release readiness report for the Dikévia FPT benchmark.

No calls to live Juris, Gemini, Légifrance or Neon. This report never turns
candidate sources into verified legal evidence; only human legal review can do
that. A missing review or answer fails the release gate, not the CI development.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fpt_benchmark import (
    CANONICAL_DIMENSIONS,
    dimensions_for_dataset,
    expected_ids_for_dataset,
    load_json,
    records_by_id,
    validate_dataset,
)

DEFAULT_DATASET = (
    Path(__file__).resolve().parents[1]
    / "docs" / "quality" / "fpt_chatbot_eval_v1.json"
)

_ALLOWED_VERIFICATION = {"VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE"}
_ALLOWED_SEVERITY = {"conforme", "mineur", "majeur", "critique"}


def _get_records(path: str | None, key: str) -> dict[str, dict]:
    if not path:
        return {}
    raw = load_json(path)
    if isinstance(raw, dict):
        raw = raw.get(key)
    if not isinstance(raw, list):
        raise ValueError(f"{path}: liste {key} absente")
    return records_by_id(raw, key)


def _has_human_gold_reference(case: dict[str, Any]) -> bool:
    # A descriptive placeholder is never legal approval.
    return case.get("gold_answer_status") == "HUMAN_VALIDATED" and bool(
        str(case.get("gold_answer") or "").strip()
    ) and bool(str(case.get("gold_reviewer") or "").strip()) and bool(
        str(case.get("gold_reviewed_at") or "").strip()
    ) and any(
        isinstance(source, dict)
        and source.get("verification_status") == "human_verified"
        and isinstance(source.get("url"), str)
        and source["url"].startswith("https://")
        for source in case.get("gold_sources", [])
    )


def _response_complete(response: dict[str, Any]) -> bool:
    return (
        isinstance(response.get("answer"), str)
        and bool(response["answer"].strip())
        and response.get("verification_status") in _ALLOWED_VERIFICATION
        and isinstance(response.get("sources"), list)
    )


def _human_review_complete(review: dict[str, Any]) -> bool:
    ratings = review.get("evaluations")
    return (
        isinstance(ratings, dict)
        and all(type(ratings.get(key)) is int and ratings[key] in {0, 1, 2}
                for key in CANONICAL_DIMENSIONS)
        and type(review.get("question_relevance")) is bool
        and type(review.get("source_support")) is bool
        and review.get("severite") in _ALLOWED_SEVERITY
        and bool(str(review.get("reviewer") or "").strip())
        and bool(str(review.get("reviewed_at") or "").strip())
        and isinstance(review.get("sources_officielles_de_controle"), list)
        and bool(review["sources_officielles_de_controle"])
    )


def build_readiness(
    dataset_path: str, responses_path: str | None = None,
    reviews_path: str | None = None,
) -> dict[str, Any]:
    cases = validate_dataset(dataset_path)
    manifest = load_json(dataset_path)
    raw_by_id = {case["id"]: case for case in manifest["cases"]}
    if dimensions_for_dataset(manifest) != CANONICAL_DIMENSIONS:
        raise ValueError("Le rapport de recette exige le référentiel canonique FPT schema 1.0")
    expected = set(expected_ids_for_dataset(manifest))
    responses = _get_records(responses_path, "responses")
    reviews = _get_records(reviews_path, "reviews")
    unknown_responses = sorted(set(responses) - expected)
    unknown_reviews = sorted(set(reviews) - expected)
    if unknown_responses or unknown_reviews:
        raise ValueError(
            "Identifiants inconnus : réponses=" + repr(unknown_responses)
            + ", revues=" + repr(unknown_reviews)
        )
    domain_counters: dict[str, Counter] = {}
    detail = []
    for case in cases:
        case_id = case["id"]
        domain = str(case["category"])
        response = responses.get(case_id)
        review = reviews.get(case_id)
        gold = _has_human_gold_reference(raw_by_id[case_id])
        answer = response is not None and _response_complete(response)
        checked = review is not None and _human_review_complete(review)
        critical = checked and review["severite"] == "critique"
        issues = []
        if not gold:
            issues.append("REFERENCE_JURIDIQUE_NON_VALIDEE")
        if not answer:
            issues.append("REPONSE_JURIS_ABSENTE_OU_INCOMPLETE")
        if not checked:
            issues.append("REVUE_HUMAINE_INCOMPLETE")
        if critical:
            issues.append("ERREUR_CRITIQUE")
        if checked and not review["source_support"]:
            issues.append("SOURCES_NON_PROBANTES")
        if checked and not review["question_relevance"]:
            issues.append("REPONSE_HORS_SUJET")
        if not case.get("candidate_sources"):
            issues.append("AUCUNE_SOURCE_CANDIDATE")
        counters = domain_counters.setdefault(domain, Counter())
        counters["total"] += 1
        counters["gold_human_validated"] += int(gold)
        counters["real_answers_collected"] += int(answer)
        counters["human_reviews_completed"] += int(checked)
        counters["critical_failures"] += int(critical)
        detail.append({
            "id": case_id, "category": domain,
            "question": case["question"],
            "gold_validated": gold, "answer_collected": answer,
            "human_review_complete": checked, "critical_failure": critical,
            "candidate_source_count": len(case.get("candidate_sources", [])),
            "blockers": issues,
        })

    totals = {
        "cases": len(cases),
        "gold_human_validated": sum(x["gold_validated"] for x in detail),
        "real_answers_collected": sum(x["answer_collected"] for x in detail),
        "human_reviews_completed": sum(x["human_review_complete"] for x in detail),
        "critical_failures": sum(x["critical_failure"] for x in detail),
    }
    complete = all(
        totals[key] == totals["cases"]
        for key in ("gold_human_validated", "real_answers_collected", "human_reviews_completed")
    )
    # Even with full coverage, a release still needs the existing benchmark
    # scoring gate to confirm the five quality thresholds. Never mark PASS here.
    issues = sorted(set(reason for case in detail for reason in case["blockers"]))
    if complete and not issues:
        issues = ["CALCUL_SEUILS_QUALITE_REQUIS"]
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "FPT_100_CASES_OFFLINE_NO_LIVE_CALLS",
        "release_status": "BLOCKED_PENDING_LEGAL_VALIDATION",
        "quality_metrics": "NOT_MEASURED_BY_THIS_REPORT",
        "counts": totals,
        "categories": {key: dict(value) for key, value in sorted(domain_counters.items())},
        "blocking_reasons": issues,
        "cases": detail,
        "note": (
            "Ni les tests unitaires ni les sources candidates ne valident le fond juridique. "
            "Les réponses réelles et références doivent être revues par un juriste FPT. "
            "Utiliser scripts/fpt_benchmark.py score pour les seuils de la recette."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--responses", help="Export JSON des 100 réponses Juris (sans données personnelles)")
    parser.add_argument("--reviews", help="Export JSON des revues juridiques documentées")
    parser.add_argument("--out", required=True, help="Fichier rapport JSON")
    args = parser.parse_args()
    try:
        report = build_readiness(args.dataset, args.responses, args.reviews)
    except ValueError as exc:
        parser.error(str(exc))
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "release_status": report["release_status"],
        "counts": report["counts"],
        "blocking_reasons": report["blocking_reasons"],
        "output": str(target),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
