#!/usr/bin/env python3
"""Audit the precision of source *candidates* in the 100 FPT legal cases.

This is NOT a legal truthfulness or Juris answer benchmark: generic titles and
identical source lists are flagged for a qualified reviewer, never auto-rejected.
No network, authentication, AI, production database or legal source changes.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from fpt_benchmark import validate_dataset, load_json

DATASET = Path(__file__).resolve().parents[1] / "docs/quality/fpt_chatbot_eval_v1.json"
GENERAL_CGFP_URL = "https://www.legifrance.gouv.fr/codes/id/LEGITEXT000044416551/"


def analyze(dataset_path: str) -> dict:
    cases = validate_dataset(dataset_path)
    raw = load_json(dataset_path)
    raw_cases = {c["id"]: c for c in raw["cases"]}
    by_bundle: dict[tuple[str, ...], list[str]] = defaultdict(list)
    entries = []
    total_candidates = 0
    urls = set()
    duplicates_within_case = 0

    for case in cases:
        original = raw_cases[case["id"]]
        candidates = original.get("candidate_sources", [])
        candidate_urls = [str(x.get("url") or "").strip() for x in candidates]
        canonical = tuple(sorted(set(candidate_urls)))
        by_bundle[canonical].append(case["id"])
        total_candidates += len(candidate_urls)
        urls.update(candidate_urls)
        duplicate_urls = len(candidate_urls) - len(set(candidate_urls))
        duplicates_within_case += duplicate_urls
        broad = GENERAL_CGFP_URL in candidate_urls
        unvalidated = sum(
            isinstance(src, dict)
            and src.get("verification_status") != "human_verified"
            for src in candidates
        )
        invalid_urls = [
            url for url in candidate_urls
            if urlsplit(url).scheme != "https"
            or urlsplit(url).hostname not in {
                "www.legifrance.gouv.fr", "www.service-public.gouv.fr",
                "www.cig929394.fr", "www.conseil-etat.fr", "www.cnil.fr",
                "www.fonction-publique.gouv.fr", "www.collectivites-locales.gouv.fr",
            }
        ]
        reasons = []
        if broad:
            reasons.append("GENERAL_CGFP_URL_ONLY_ONE_OF_THE_REFERENCES")
        if duplicate_urls:
            reasons.append("DUPLICATE_URL_WITHIN_CASE")
        if invalid_urls:
            reasons.append("NON_ALLOWLISTED_SOURCE_HOST_OR_SCHEME")
        if unvalidated:
            reasons.append("CANDIDATE_SOURCES_NOT_HUMAN_VALIDATED")
        if not candidates:
            reasons.append("NO_CANDIDATE_SOURCES")
        entries.append({
            "id": case["id"], "category": case["category"],
            "question": case["question"],
            "candidate_count": len(candidates),
            "candidate_urls": candidate_urls,
            "sources_not_human_validated": unvalidated,
            "issues": reasons,
            "status": "HUMAN_REVIEW_REQUIRED",
        })

    repeated_groups = sorted(
        (
            {"case_ids": ids, "number_of_cases": len(ids),
             "source_count": len(bundle), "source_urls": list(bundle)}
            for bundle, ids in by_bundle.items() if len(ids) >= 3
        ),
        key=lambda item: (-item["number_of_cases"], item["case_ids"][0]),
    )
    repeated_case_ids = {
        case_id for group in repeated_groups for case_id in group["case_ids"]
    }
    for entry in entries:
        if entry["id"] in repeated_case_ids:
            entry["issues"].append("SAME_SOURCE_BUNDLE_AS_OTHER_DISTINCT_CASES")

    reason_counts = Counter(
        issue for entry in entries for issue in entry["issues"]
    )
    return {
        "schema_version": "1.0",
        "audit_kind": "CANDIDATE_SOURCE_PRECISION_NOT_LEGAL_RELIABILITY",
        "legal_reliability_percent": None,
        "juris_answers_evaluated": 0,
        "source_validity_human_certified": False,
        "summary": {
            "questions": len(entries),
            "candidate_references": total_candidates,
            "distinct_urls": len(urls),
            "distinct_source_bundles": len(by_bundle),
            "cases_in_repeated_bundles_of_three_or_more": len(repeated_case_ids),
            "duplicate_urls_within_cases": duplicates_within_case,
            "cases_needing_human_source_review": sum(
                c["status"] == "HUMAN_REVIEW_REQUIRED" for c in entries
            ),
        },
        "issue_counts": dict(sorted(reason_counts.items())),
        "repeated_source_bundles": repeated_groups,
        "cases": entries,
        "methodology": (
            "Heuristic document-reference quality audit only. Identical bundles "
            "or a broad CGFP link may be legally valid but cannot establish "
            "per-question relevance. Source dates, text and case-specific legal "
            "rules must be checked by a qualified reviewer. This must not be "
            "reported as a score for Juris's answers."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(DATASET))
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    result = analyze(args.dataset)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
