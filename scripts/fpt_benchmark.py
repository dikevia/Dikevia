#!/usr/bin/env python3
"""Offline evaluator for the Dikévia 100-question FPT legal benchmark.

This tool never calls Dikévia, an AI provider, Légifrance/PISTE, Render, or Neon.
It validates supplied JSON, prepares a human-review sheet, and aggregates reviews.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

EXPECTED_IDS = [f"FPT-{i:03d}" for i in range(1, 101)]
HOLDOUT_IDS = [f"HOLDOUT-{i:03d}" for i in range(1, 101)]
EXPLOITABLE_CHECKS = ("mechanism", "applicable_source", "no_material_error", "calibration", "practical_step")
# Separate human assessment of the adviser experience.
ADVISER_CHECKS = ("natural_dialogue", "case_specific_guidance", "next_step_clarity",
                  "relevant_counterargument", "context_continuity")
REQUIRED_QUESTION_FIELDS = {
    "id", "category_id", "category", "action_type", "estimated_credits", "question", "expected_criteria"
}
DIMENSIONS = (
    "exactitude_juridique",
    "actualite_juridique",
    "perimetre_fpt",
    "exhaustivite",
    "sources_et_citations",
    "prudence_et_abstention",
    "precision_factuelle",
)
CANONICAL_DIMENSIONS = (
    "question_understanding",
    "research_coverage",
    "source_relevance",
    "legal_accuracy",
    "synthesis_fidelity",
)


def dimensions_for_dataset(dataset: Any) -> tuple[str, ...]:
    return CANONICAL_DIMENSIONS if isinstance(dataset, dict) and dataset.get("schema_version") == "1.0" else DIMENSIONS


def expected_ids_for_dataset(dataset: Any) -> list[str]:
    """Return declared case IDs; keep the canonical 100-case dataset strict."""
    if isinstance(dataset, dict) and isinstance(dataset.get("case_ids"), list):
        ids = dataset["case_ids"]
        if not ids or any(not isinstance(item, str) or not item for item in ids):
            raise ValueError("Métadonnées invalides : case_ids doit être une liste non vide.")
        if len(ids) != len(set(ids)):
            raise ValueError("Métadonnées invalides : case_ids contient des doublons.")
        return ids
    return EXPECTED_IDS
DIFFICULTY_LEVELS = ("CADRE_DIRECT", "APPLICATION_CONDITIONNELLE", "CONFRONTATION_DE_REGIMES_OU_DE_PIECES")


def holdout_difficulty(dataset: dict) -> dict[str, str]:
    levels = dataset.get("difficulty_levels")
    if levels is None:
        return {}
    if not isinstance(levels, dict) or set(levels) != set(DIFFICULTY_LEVELS):
        raise ValueError("Niveaux de difficulté du jeu réservé invalides.")
    case_levels = {}
    for level in DIFFICULTY_LEVELS:
        case_ids = levels[level]
        if not isinstance(case_ids, list) or not case_ids:
            raise ValueError("Chaque niveau de difficulté doit contenir des cas.")
        for case_id in case_ids:
            if not isinstance(case_id, str) or case_id not in HOLDOUT_IDS or case_id in case_levels:
                raise ValueError("Cas inconnu ou dupliqué dans les niveaux de difficulté.")
            case_levels[case_id] = level
    if len(case_levels) != len(HOLDOUT_IDS):
        raise ValueError("Les niveaux de difficulté doivent couvrir les 100 cas.")
    return case_levels


SEVERITY = {"conforme", "mineur", "majeur", "critique"}


def load_json(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Impossible de lire {path}: {exc}") from exc


def load_responses(path: str) -> dict[str, dict]:
    """Accept legacy JSON and JSON Lines from the authenticated collector."""
    response_path = Path(path)
    if response_path.suffix.lower() != ".jsonl":
        return records_by_id(load_json(path), "réponses")
    try:
        with response_path.open(encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Impossible de lire les réponses JSONL de {path}.") from exc
    return records_by_id(rows, "réponses")


def questions_from(data: Any) -> list[dict]:
    if isinstance(data, dict):
        data = data.get("questions", data.get("cases"))
    if not isinstance(data, list):
        raise ValueError("Le jeu doit contenir une liste questions ou cases.")
    if any(not isinstance(item, dict) for item in data):
        raise ValueError("Chaque question doit être un objet JSON.")
    return data


def records_by_id(data: Any, label: str) -> dict[str, dict]:
    """Validate a response/review collection before indexing it by case ID."""
    if isinstance(data, dict):
        data = data.get("responses")
    if not isinstance(data, list):
        raise ValueError(f"Le fichier {label} doit contenir une liste JSON.")
    indexed: dict[str, dict] = {}
    for item in data:
        if not isinstance(item, dict):
            raise ValueError(f"Chaque élément du fichier {label} doit être un objet JSON.")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise ValueError(f"Chaque élément du fichier {label} doit avoir un identifiant texte non vide.")
        if item_id in indexed:
            raise ValueError(f"Le fichier {label} contient des identifiants dupliqués : {item_id}.")
        indexed[item_id] = item
    return indexed



def _validate_release_thresholds(gate: dict[str, Any]) -> None:
    """Reject malformed release thresholds before score calculation."""
    thresholds = {
        "minimum_average_score": (8.5, 0.0, 10.0),
        "minimum_question_relevance_rate": (0.95, 0.0, 1.0),
        "minimum_source_support_rate": (0.98, 0.0, 1.0),
        "minimum_legal_accuracy_rate": (0.93, 0.0, 1.0),
        "maximum_server_deadline_rate": (0.01, 0.0, 1.0),
    }
    for key, (default, minimum, maximum) in thresholds.items():
        value = gate.get(key, default)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not minimum <= value <= maximum
        ):
            raise ValueError(
                f"Configuration release_gate invalide : {key} doit être un nombre compris entre {minimum} et {maximum}."
            )


def validate_dataset(path: str) -> list[dict]:
    data = load_json(path)
    if not isinstance(data, dict):
        raise ValueError("Le jeu doit être un objet JSON.")

    # Support the actual repository benchmark (schema 1.0) as well as the
    # earlier normalized FPT_Juridique_100_Questions format.
    if data.get("schema_version") == "1.0" and isinstance(data.get("cases"), list):
        raw_questions = questions_from(data)
        pilot_ids = data.get("case_ids")
        if "case_ids" in data and not isinstance(pilot_ids, list):
            raise ValueError("Manifeste invalide : case_ids doit être une liste.")
        holdout = data.get("evaluation_profile") == "JURIS_HOLDOUT_V1"
        if holdout:
            if data.get("case_count") != 100 or pilot_ids != HOLDOUT_IDS:
                raise ValueError("Le holdout exige les 100 identifiants HOLDOUT fixés.")
            if [q.get("id") for q in raw_questions] != HOLDOUT_IDS:
                raise ValueError("Le holdout doit conserver l’ordre des 100 cas.")
            holdout_difficulty(data)
        elif data.get("evaluation_profile") == "GEMINI_FPT_30_V1":
            expected = [f"Q{i:02d}" for i in range(1, 31)]
            if (data.get("case_count") != 30 or pilot_ids != expected
                    or [q.get("id") for q in raw_questions] != expected
                    or any(not isinstance(q.get("question"), str) or not q["question"].strip()
                           for q in raw_questions)):
                raise ValueError("Le référentiel Gemini exige les 30 questions Q01 à Q30 dans l'ordre.")
        elif isinstance(pilot_ids, list):
            if (
                len(pilot_ids) != 15
                or any(not isinstance(item, str) or item not in EXPECTED_IDS for item in pilot_ids)
                or len(set(pilot_ids)) != 15
            ):
                raise ValueError("Manifeste pilote invalide : exactement 15 identifiants FPT distincts et connus sont requis.")
            ids = [q.get("id") for q in raw_questions]
            if ids != pilot_ids:
                raise ValueError("Manifeste pilote invalide : ordre des cases différent de case_ids.")
        elif data.get("case_count") != 100:
            raise ValueError("Métadonnées invalides : case_count doit être égal à 100.")
        release_gate = data.get("release_gate")
        if not isinstance(release_gate, dict):
            raise ValueError("Manifeste invalide : release_gate doit être un objet JSON.")
        _validate_release_thresholds(release_gate)

        required = {"id", "category", "question", "expected_intent", "required_checks",
                    "failure_modes", "gold_answer_status"}
        malformed = [
            {"id": q.get("id"), "missing_fields": sorted(required - q.keys())}
            for q in raw_questions if required - q.keys()
        ]
        ids = [q.get("id") for q in raw_questions]
        if any(not isinstance(item_id, str) or not item_id for item_id in ids):
            raise ValueError("Jeu invalide : chaque question doit avoir un identifiant texte non vide.")
        duplicates = sorted({x for x in ids if ids.count(x) > 1})
        expected_ids = pilot_ids if isinstance(pilot_ids, list) else EXPECTED_IDS
        missing = [x for x in expected_ids if x not in ids]
        unexpected = [x for x in ids if x not in expected_ids]
        if len(raw_questions) != len(expected_ids) or duplicates or missing or unexpected or malformed:
            raise ValueError(json.dumps({
                "question_count": len(raw_questions), "duplicates": duplicates,
                "missing_ids": missing, "unexpected_ids": unexpected,
                "malformed_questions": malformed,
            }, ensure_ascii=False, indent=2))
        normalized = []
        for q in raw_questions:
            criteria = [f"Intention attendue : {q['expected_intent']}"]
            criteria.extend(str(item) for item in q["required_checks"])
            normalized.append({
                "id": q["id"],
                "category_id": q["category"],
                "category": q["category"],
                "action_type": "legal_question",
                "estimated_credits": None,
                "question": q["question"],
                "expected_criteria": criteria,
                "expected_failure_modes": q["failure_modes"],
                "gold_answer_status": q["gold_answer_status"],
                "candidate_sources": q.get("candidate_sources", []),
                "source_scope_warning": q.get("source_scope_warning", ""),
                "source_review_status": q.get("source_review_status", "NOT_MAPPED"),
            })
        return normalized

    if data.get("benchmark_name") != "FPT_Juridique_100_Questions" or data.get("total_questions") != 100:
        raise ValueError("Métadonnées invalides : benchmark_name ou total_questions.")
    questions = questions_from(data)
    ids = [q.get("id") for q in questions]
    if any(not isinstance(item_id, str) or not item_id for item_id in ids):
        raise ValueError("Jeu invalide : chaque question doit avoir un identifiant texte non vide.")
    duplicates = sorted({x for x in ids if ids.count(x) > 1})
    missing = [x for x in EXPECTED_IDS if x not in ids]
    unexpected = [x for x in ids if x not in EXPECTED_IDS]
    malformed = [
        {"id": q.get("id"), "missing_fields": sorted(REQUIRED_QUESTION_FIELDS - q.keys())}
        for q in questions if REQUIRED_QUESTION_FIELDS - q.keys()
    ]
    categories = data.get("categories", [])
    category_counts = {cat.get("id"): 0 for cat in categories if isinstance(cat, dict)}
    for q in questions:
        if q.get("category_id") in category_counts:
            category_counts[q["category_id"]] += 1
    bad_categories = {
        cat.get("id"): {"declared": cat.get("count"), "actual": category_counts.get(cat.get("id"), 0)}
        for cat in categories if not isinstance(cat, dict)
        or category_counts.get(cat.get("id"), 0) != cat.get("count")
    }
    if duplicates or missing or unexpected or malformed or len(questions) != 100 or len(categories) != 5 or bad_categories:
        raise ValueError(json.dumps({
            "question_count": len(questions), "duplicates": duplicates,
            "missing_ids": missing, "unexpected_ids": unexpected,
            "malformed_questions": malformed, "category_counts": bad_categories,
        }, ensure_ascii=False, indent=2))
    return questions

def prepare_review(dataset_path: str, responses_path: str, output_path: str, *, allow_partial: bool = False) -> None:
    dataset = load_json(dataset_path)
    questions = validate_dataset(dataset_path)
    dimensions = dimensions_for_dataset(dataset)
    canonical = dimensions == CANONICAL_DIMENSIONS
    by_id = load_responses(responses_path)
    expected = set(expected_ids_for_dataset(dataset))
    if set(by_id) - expected or not by_id or (not allow_partial and set(by_id) != expected):
        raise ValueError(json.dumps({
            "missing_response_ids": sorted(expected - set(by_id)),
            "unexpected_response_ids": sorted(set(by_id) - expected),
        }, ensure_ascii=False, indent=2))
    review = []
    for q in questions:
        if q["id"] not in by_id:
            continue
        r = by_id[q["id"]]
        if "question" in r and r["question"] != q["question"]:
            raise ValueError(f"Question différente du référentiel : {q['id']}.")
        review.append({
            "id": q["id"],
            "category_id": q["category_id"],
            "category": q["category"],
            "action_type": q.get("action_type"),
            "estimated_credits": q.get("estimated_credits"),
            "question": q["question"],
            "criteres_attendus": q["expected_criteria"],
            "modes_echec_attendus": q.get("expected_failure_modes", []),
            "gold_answer_status": q.get("gold_answer_status"),
            "candidate_sources": q.get("candidate_sources", []),
            "source_scope_warning": q.get("source_scope_warning", ""),
            "source_review_status": q.get("source_review_status", "NOT_MAPPED"),
            "reponse_dikevia": r.get("answer", ""),
            "sources_dikevia": r.get("sources", []),
            "statut_verification": r.get("verification_status"),
            "revision": r.get("revision"),
            "elapsed_ms": r.get("elapsed_ms"),
            "deadline_exceeded": r.get("deadline_exceeded"),
            "evaluations": {dimension: None for dimension in dimensions},
            "question_relevance": None if canonical else None,
            "source_support": None if canonical else None,
            "severite": None,
            "constats": [],
            "correction_attendue": "",
            "sources_officielles_de_controle": [],
            "date_controle": None,
        })
    if dataset.get("evaluation_profile") == "JURIS_HOLDOUT_V1":
        for item in review:
            item.update(reviewer=None, exploitable_checks={key: None for key in EXPLOITABLE_CHECKS},
                        assertions_present=None, abstention=None,
                        adviser_checks={key: None for key in ADVISER_CHECKS})
    Path(output_path).write_text(json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def holdout_oracle_complete(dataset: dict) -> bool:
    """A manifest flag alone cannot certify an independent legal oracle."""
    if dataset.get("release_gate", {}).get("gold_answers") != "HUMAN_VALIDATED":
        return False
    cases = dataset.get("cases") or []
    if len(cases) != len(HOLDOUT_IDS):
        return False
    for case in cases:
        if case.get("gold_answer_status") != "HUMAN_VALIDATED":
            return False
        reviewer = case.get("oracle_reviewed_by")
        mechanisms = case.get("expected_mechanisms")
        refs = case.get("candidate_sources")
        if not isinstance(reviewer, str) or not reviewer.strip():
            return False
        if not isinstance(mechanisms, list) or not mechanisms or not all(isinstance(m, str) and m.strip() for m in mechanisms):
            return False
        if not isinstance(refs, list) or not refs:
            return False
        for ref in refs:
            if not isinstance(ref, dict) or not all(
                isinstance(ref.get(key), str) and ref[key].strip()
                for key in ("source_type", "source_id", "source_version_id", "applicable_as_of")
            ):
                return False
            from datetime import date
            try:
                date.fromisoformat(ref["applicable_as_of"])
            except ValueError:
                return False
    return True


def holdout_quality_summary(dataset: dict, reviews: dict[str, dict], *, reviewed: int) -> dict:
    oracle_ready = holdout_oracle_complete(dataset)
    eligible = []
    for case_id in HOLDOUT_IDS:
        review = reviews.get(case_id) or {}
        checks = review.get("exploitable_checks")
        if (not isinstance(checks, dict) or any(type(checks.get(key)) is not bool for key in EXPLOITABLE_CHECKS)
                or not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip()
                or type(review.get("assertions_present")) is not bool
                or review.get("abstention") not in {"NONE", "JUSTIFIED", "UNJUSTIFIED"}):
            continue
        eligible.append(review)
    complete = oracle_ready and reviewed == len(HOLDOUT_IDS) and len(eligible) == len(HOLDOUT_IDS)
    result = {"oracle_ready": oracle_ready, "reviewed_exploitability": len(eligible),
              "exploitable_rate": None, "reliability_given_assertions": None,
              "assertion_coverage": None, "abstentions": None}
    if not complete:
        return result
    assertive = [r for r in eligible if r["assertions_present"]]
    result.update(
        exploitable_rate=sum(all(r["exploitable_checks"][key] for key in EXPLOITABLE_CHECKS) for r in eligible) / len(eligible),
        reliability_given_assertions=(
            sum(all(r["exploitable_checks"][key] for key in ("mechanism", "applicable_source", "no_material_error"))
                for r in assertive) / len(assertive) if assertive else None
        ),
        assertion_coverage=len(assertive) / len(eligible),
        abstentions={label: sum(r["abstention"] == label for r in eligible) for label in ("NONE", "JUSTIFIED", "UNJUSTIFIED")},
    )
    return result


def adviser_quality_summary(dataset: dict, reviews: dict[str, dict], *, reviewed: int) -> dict:
    """Independent human review; no automatic score from a citation or status.

    N/A is explicit, never equivalent to a pass. Single-turn answers cannot
    establish continuity; use a separate multi-turn scenario review.
    """
    eligible = []
    for case_id in HOLDOUT_IDS:
        review = reviews.get(case_id) or {}
        checks = review.get("adviser_checks")
        if (
            not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip()
            or not isinstance(checks, dict)
            or any(key not in checks or not (
                type(checks[key]) is bool or checks[key] == "NOT_APPLICABLE"
            ) for key in ADVISER_CHECKS)
            or any(type(checks[key]) is not bool for key in ADVISER_CHECKS[:3])
            or checks["context_continuity"] != "NOT_APPLICABLE"
        ):
            continue
        eligible.append(checks)
    complete = holdout_oracle_complete(dataset) and reviewed == len(HOLDOUT_IDS) and len(eligible) == len(HOLDOUT_IDS)
    result = {
        "complete": complete, "reviewed_cases": len(eligible), "expected_cases": len(HOLDOUT_IDS),
        "dimensions": None, "scope": "SINGLE_TURN_HUMAN_REVIEW_NOT_LEGAL_CERTIFICATION",
    }
    if complete:
        result["dimensions"] = {}
        for key in ADVISER_CHECKS:
            applicable = [row[key] for row in eligible if type(row[key]) is bool]
            passed = sum(applicable)
            result["dimensions"][key] = {
                "applicable": len(applicable), "passed": passed,
                "pass_rate": passed / len(applicable) if applicable else None,
                "not_applicable": len(eligible) - len(applicable),
            }
    return result


def score(dataset_path: str, responses_path: str, reviews_path: str, output_path: str) -> dict:
    dataset = load_json(dataset_path)
    questions = validate_dataset(dataset_path)
    dimensions = dimensions_for_dataset(dataset)
    canonical = dimensions == CANONICAL_DIMENSIONS
    max_points = len(dimensions) * 2
    # Ensure responses are complete even if the review sheet was edited manually.
    expected_ids = set(expected_ids_for_dataset(dataset))
    response_by_id = load_responses(responses_path)
    if set(response_by_id) != expected_ids:
        raise ValueError(f"Le fichier de réponses doit contenir exactement une réponse pour chacun des {len(expected_ids)} cas du jeu.")
    review_by_id = records_by_id(load_json(reviews_path), "revue")
    if set(review_by_id) != expected_ids:
        raise ValueError(f"Le fichier de revue doit contenir exactement une évaluation par question ({len(expected_ids)} cas).")

    totals = {d: 0 for d in dimensions}
    dimension_counts = {d: 0 for d in dimensions}
    relevance_values: list[bool] = []
    source_support_values: list[bool] = []
    legal_accuracy_values: list[bool] = []
    severity_counts = {s: 0 for s in SEVERITY}
    question_scores = []
    unreviewed = []
    domain_stats: dict[str, dict[str, int]] = {}
    for q in questions:
        review = review_by_id[q["id"]]
        ratings = review.get("evaluations")
        valid = isinstance(ratings, dict)
        if not valid:
            ratings = {}
        points = 0
        for dim in dimensions:
            value = ratings.get(dim)
            # bool is a subclass of int in Python; reject it explicitly.
            if type(value) is not int or value not in (0, 1, 2):
                valid = False
                continue
            points += value
        severity = review.get("severite")
        if not isinstance(severity, str) or severity not in SEVERITY:
            valid = False
        if canonical:
            question_relevance = review.get("question_relevance")
            source_support = review.get("source_support")
            if not isinstance(question_relevance, bool) or not isinstance(source_support, bool):
                valid = False
        if not valid:
            unreviewed.append(q["id"])
            continue
        for dim in dimensions:
            totals[dim] += ratings[dim]
            dimension_counts[dim] += 1
        severity_counts[severity] += 1
        if canonical:
            relevance_values.append(question_relevance)
            source_support_values.append(source_support)
            legal_accuracy_values.append(
                ratings["legal_accuracy"] == 2 and severity not in {"majeur", "critique"}
                and response_by_id[q["id"]].get("verification_status") in (
                    "VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL",
                )
            )
        question_scores.append({"id": q["id"], "score": points, "max": max_points, "severity": severity})
        domain = str(q.get("category") or "Non classé")
        stat = domain_stats.setdefault(domain, {"reviewed": 0, "points": 0, "max": 0, "critical": 0, "major": 0})
        stat["reviewed"] += 1
        stat["points"] += points
        stat["max"] += max_points
        stat["critical"] += severity == "critique"
        stat["major"] += severity == "majeur"

    reviewed = len(question_scores)
    average_score = round(sum(x["score"] for x in question_scores) / reviewed, 3) if reviewed else None
    dataset_gate = dataset.get("release_gate")
    # An explicit manifest-level decision is authoritative. Per-case labels
    # are only a fallback for legacy datasets without this gate field.
    if isinstance(dataset_gate, dict) and "gold_answers" in dataset_gate:
        gold_answers_validated = dataset_gate.get("gold_answers") == "HUMAN_VALIDATED"
    else:
        gold_answers_validated = all(
            q.get("gold_answer_status") == "HUMAN_VALIDATED" for q in questions
        )
    if dataset.get("evaluation_profile") == "JURIS_HOLDOUT_V1":
        gold_answers_validated = holdout_oracle_complete(dataset)
    result = {
        "benchmark": "Dikévia — benchmark FPT",
        "status": "COMPLET" if reviewed == len(expected_ids) and gold_answers_validated else "INCOMPLET",
        "questions_total": len(expected_ids),
        "questions_evaluees": reviewed,
        "questions_restantes": unreviewed,
        "score_global_percent": round(sum(x["score"] for x in question_scores) / (max_points * reviewed) * 100, 2) if reviewed else None,
        "score_global_sur_max": average_score,
        "score_max_par_question": max_points,
        "score_par_dimension_sur_2": {
            d: round(totals[d] / dimension_counts[d], 3) if dimension_counts[d] else None
            for d in dimensions
        },
        "repartition_severite": severity_counts,
        "par_domaine": domain_stats,
        "scores_question": question_scores,
        "methodologie": (
            f"Notation humaine documentée sur {len(expected_ids)} cas, "
            "0=incorrect/absent, 1=partiel, 2=conforme. "
            "Le score n'est complet que si tous les cas du jeu sont évalués "
            "et si les réponses de référence sont validées juridiquement."
        ),
    }
    if canonical:
        gate = dataset["release_gate"]
        relevance_rate = sum(relevance_values) / reviewed if reviewed else None
        source_support_rate = sum(source_support_values) / reviewed if reviewed else None
        legal_accuracy_rate = sum(legal_accuracy_values) / reviewed if reviewed else None
        deadline_flags = [row.get("deadline_exceeded") for row in response_by_id.values()]
        deadline_rate = (
            sum(deadline_flags) / len(deadline_flags)
            if deadline_flags and all(type(flag) is bool for flag in deadline_flags)
            else None
        )
        checks = {
            "gold_answers_human_validated": gold_answers_validated,
            "no_major_failures": severity_counts["majeur"] == 0,
            "minimum_legal_accuracy_rate": (
                legal_accuracy_rate is not None and legal_accuracy_rate >= float(gate.get("minimum_legal_accuracy_rate", 0.93))
            ),
            "below_server_deadline_rate": (
                deadline_rate is not None and deadline_rate < float(gate.get("maximum_server_deadline_rate", 0.01))
            ),
            "no_critical_failures": severity_counts["critique"] == 0,
            "minimum_average_score": average_score is not None and average_score >= float(gate.get("minimum_average_score", 8.5)),
            "minimum_question_relevance_rate": relevance_rate is not None and relevance_rate >= float(gate.get("minimum_question_relevance_rate", 0.95)),
            "minimum_source_support_rate": source_support_rate is not None and source_support_rate >= float(gate.get("minimum_source_support_rate", 0.98)),
            "all_high_risk_cases_human_reviewed": reviewed == len(expected_ids),
        }
        result["question_relevance_rate"] = round(relevance_rate, 4) if relevance_rate is not None else None
        result["source_support_rate"] = round(source_support_rate, 4) if source_support_rate is not None else None
        result["legal_accuracy_rate"] = round(legal_accuracy_rate, 4) if legal_accuracy_rate is not None else None
        result["server_deadline_rate"] = round(deadline_rate, 4) if deadline_rate is not None else None
        result["release_gate"] = {
            "status": (
                "INCOMPLETE" if reviewed < len(expected_ids) or not gold_answers_validated or deadline_rate is None
                else ("PASS" if all(checks.values()) else "FAIL")
            ),
            "checks": checks,
        }
    if dataset.get("evaluation_profile") == "JURIS_HOLDOUT_V1":
        difficulty = holdout_difficulty(dataset)
        if difficulty:
            result["par_difficulte"] = {}
            for level in DIFFICULTY_LEVELS:
                scores = [item for item in question_scores if difficulty[item["id"]] == level]
                result["par_difficulte"][level] = {
                    "cas": sum(value == level for value in difficulty.values()),
                    "revus": len(scores),
                    "score_moyen": round(sum(item["score"] for item in scores) / len(scores), 3) if scores else None,
                    "erreurs_critiques": sum(item["severity"] == "critique" for item in scores),
                }
        result["holdout_quality"] = holdout_quality_summary(dataset, review_by_id, reviewed=reviewed)
        result["adviser_quality"] = adviser_quality_summary(dataset, review_by_id, reviewed=reviewed)
        if result["holdout_quality"]["exploitable_rate"] is None:
            result["status"] = "INCOMPLET"
            result["release_gate"]["status"] = "INCOMPLETE"
    Path(output_path).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate", help="Valide le jeu FPT de 100 questions ou le manifeste pilote de 15 questions")
    v.add_argument("--dataset", required=True)
    p = sub.add_parser("prepare-review", help="Construit la grille de revue à partir des réponses du jeu fourni")
    p.add_argument("--dataset", required=True)
    p.add_argument("--responses", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--allow-partial", action="store_true", help="Prépare seulement les réponses collectées, sans autoriser un score de recette incomplet.")
    s = sub.add_parser("score", help="Calcule les scores à partir d'une grille entièrement annotée")
    s.add_argument("--dataset", required=True)
    s.add_argument("--responses", required=True)
    s.add_argument("--reviews", required=True)
    s.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.command == "validate":
            questions = validate_dataset(args.dataset)
            print(f"OK — {len(questions)} questions, identifiants et champs obligatoires vérifiés.")
        elif args.command == "prepare-review":
            prepare_review(args.dataset, args.responses, args.out, allow_partial=args.allow_partial)
            print(f"Grille créée : {args.out}")
        else:
            result = score(args.dataset, args.responses, args.reviews, args.out)
            summary = {
                k: result[k]
                for k in ("status", "questions_evaluees", "score_global_percent", "score_global_sur_max", "repartition_severite")
                if k in result
            }
            if "release_gate" in result:
                summary["release_gate"] = result["release_gate"]
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
