#!/usr/bin/env python3
"""Compare matched Android benchmark cases offline; never certify legal accuracy."""
import argparse
import json
import statistics
from pathlib import Path

from fpt_benchmark import records_by_id


def compare(baseline, candidate):
    for report in (baseline, candidate):
        if report.get("benchmark") != "FPT_Juridique_100_Questions":
            raise ValueError("Unexpected benchmark")
        if not report.get("questions_sha256"):
            raise ValueError("Missing question set fingerprint")
    if baseline["questions_sha256"] != candidate["questions_sha256"]:
        raise ValueError("Different question sets")
    old, new = (records_by_id(r, "responses") for r in (baseline, candidate))
    ids = sorted(old.keys() & new.keys())
    if not ids:
        raise ValueError("No matching cases")
    def answered(row):
        return row.get("verification_status") in {
            "VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL"
        } and bool(str(row.get("answer") or "").strip())
    def latency(row):
        value = row.get("elapsed_ms")
        if type(value) is not int or value < 0:
            raise ValueError("Invalid latency")
        return value
    def metrics(rows):
        return {
            "conclusions": sum(answered(rows[i]) for i in ids),
            "average_ms": round(statistics.mean(latency(rows[i]) for i in ids), 2),
            "server_timeouts": sum(rows[i].get("deadline_exceeded") is True for i in ids),
            "unknown_deadlines": sum(type(rows[i].get("deadline_exceeded")) is not bool for i in ids),
        }
    for i in ids:
        if not old[i].get("question") or old[i]["question"] != new[i].get("question"):
            raise ValueError("Question mismatch: " + i)
    a, b = metrics(old), metrics(new)
    lost = [i for i in ids if answered(old[i]) and not answered(new[i])]
    gained = [i for i in ids if not answered(old[i]) and answered(new[i])]
    checks = {
        "no_lost_conclusions": not lost,
        "no_lower_conclusion_count": b["conclusions"] >= a["conclusions"],
        "no_higher_mean_latency": b["average_ms"] <= a["average_ms"],
        "no_additional_server_timeouts": b["server_timeouts"] <= a["server_timeouts"],
        "known_deadlines": not (a["unknown_deadlines"] or b["unknown_deadlines"]),
        "same_case_coverage": set(old) == set(new),
    }
    return {
        "matched_count": len(ids), "baseline_only": sorted(old.keys()-new.keys()),
        "candidate_only": sorted(new.keys()-old.keys()),
        "baseline": a, "candidate": b, "lost_conclusions": lost,
        "gained_conclusions": gained, "checks": checks,
        "technical_gate": "PASS" if all(checks.values()) else "FAIL",
        "legal_gate": "HUMAN_REVIEW_REQUIRED",
        "release_authorized": False,
        "limitations": "Response status is a coverage proxy, not legal correctness. Corpus freshness, model conditions and legal review must be checked separately.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    args = parser.parse_args()
    result = compare(*(json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.baseline, args.candidate)))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["technical_gate"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
