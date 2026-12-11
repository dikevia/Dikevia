#!/usr/bin/env python3
"""Compare the actual deterministic FPT planners and local CGFP on fixed questions.

No external retrieval, database, LLM or legal quality scoring is performed.
Each revision runs in its own Python interpreter with a fixed hash seed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

DATASET = Path("android/app/src/main/assets/fpt_questions_100.json")
INDEX = Path("corpus_national/index/CGFP_articles_2026-10-31.json")
PROFILES = {
    "default": {},
    "structured": {
        "juris_structured_case_facts_enabled": True,
        "juris_indemnity_research_trial_enabled": True,
        "juris_article_links_enabled": True,
        "juris_corpus_crosscheck_enabled": True,
    },
}


def digest(value):
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


def read_cases(root):
    cases = json.loads((root / DATASET).read_text(encoding="utf-8"))["cases"]
    if [case["id"] for case in cases] != [f"FPT-{i:03d}" for i in range(1, 101)]:
        raise ValueError("Expected the complete canonical 100-question set")
    return cases


def timings_ms(samples):
    return {
        "samples": len(samples),
        "p50": round(statistics.median(samples), 3),
        "p95": round(statistics.quantiles(samples, n=100, method="inclusive")[94], 3),
        "sum": round(sum(samples), 3),
    }


def worker(root):
    # Explicitly disallow network use within the measured process.
    import socket
    def forbidden(*args, **kwargs):
        raise RuntimeError("Network is forbidden in the offline benchmark")
    socket.socket.connect = forbidden
    socket.socket.connect_ex = forbidden
    socket.create_connection = forbidden
    sys.path.insert(0, str(root / "backend"))
    from app import orchestrator as juris
    from app.cgfp_relevance import search_cgfp
    from app.config import settings

    cases = read_cases(root)
    report = {"profiles": {}, "cgfp": {}}
    flags = {key for profile in PROFILES.values() for key in profile}
    # Exclude provider-driven routing. Keep both common deterministic flag profiles.
    settings.juris_semantic_routing_enabled = False
    for name, profile in PROFILES.items():
        for flag in flags:
            setattr(settings, flag, profile.get(flag, False))
        def plan(question):
            queries, axes = juris._build_versant_fallback_research(question, "FPT")
            return {
                "queries": queries,
                "axes": axes,
                "articles": juris._cgfp_discovery_leads(question, "FPT"),
                "neon": juris._indexed_research_queries(question, "FPT", queries),
                "regulatory": juris._build_targeted_regulatory_queries(question, "FPT"),
                "rule_leads": juris.documentary_rule_leads(question, "FPT"),
            }
        plan(cases[0]["question"])
        rows = {}
        elapsed = []
        for case in cases:
            question = case["question"]
            started = time.perf_counter_ns()
            result = plan(question)
            elapsed.append((time.perf_counter_ns() - started) / 1e6)
            rows[case["id"]] = {key: digest(value) for key, value in result.items()}
        report["profiles"][name] = {"cases": rows, "timing_ms": timings_ms(elapsed)}

    # Load and warm the real local snapshot before comparing per-query timings.
    search_cgfp(cases[0]["question"], limit=8)
    elapsed = []
    for case in cases:
        started = time.perf_counter_ns()
        result = search_cgfp(case["question"], limit=8)
        elapsed.append((time.perf_counter_ns() - started) / 1e6)
        hits = result["results"]
        report["cgfp"][case["id"]] = {"digest": digest(hits), "count": len(hits)}
    report["cgfp_timing_ms"] = timings_ms(elapsed)
    return report


def run_revision(root):
    # No inherited API credentials, database URLs, or user profile.
    env = {"PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8",
           "PYTHONHASHSEED": "0", "CGFP_INDEX_PATH": str(root / INDEX)}
    output = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--worker", str(root)],
        cwd=root, env=env, check=True, capture_output=True, text=True,
    )
    return json.loads(output.stdout)


def compare(before, after):
    result = {"scope": "OFFLINE_DETERMINISTIC_PLANNING_AND_CGFP_ONLY", "questions": 100,
              "legal_accuracy": None, "end_to_end_latency_ms": None, "profiles": {}}
    for profile in PROFILES:
        a, b = before["profiles"][profile], after["profiles"][profile]
        differences = [
            {"id": case, "fields": [key for key, value in a["cases"][case].items()
                                      if value != b["cases"][case][key]]}
            for case in a["cases"] if a["cases"][case] != b["cases"][case]
        ]
        result["profiles"][profile] = {
            "identical_questions": 100 - len(differences), "differences": differences,
            "baseline_timing_ms": a["timing_ms"], "candidate_timing_ms": b["timing_ms"],
        }
    a, b = before["cgfp"], after["cgfp"]
    differences = [case for case in a if a[case] != b[case]]
    result["cgfp"] = {
        "identical_questions": 100 - len(differences), "differences": differences,
        "baseline_passages": sum(row["count"] for row in a.values()),
        "candidate_passages": sum(row["count"] for row in b.values()),
        "baseline_timing_ms": before["cgfp_timing_ms"],
        "candidate_timing_ms": after["cgfp_timing_ms"],
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path, nargs="?")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    baseline = args.baseline.resolve()
    if args.worker:
        print(json.dumps(worker(baseline)))
        return
    if args.candidate is None:
        parser.error("candidate revision directory is required")
    candidate = args.candidate.resolve()
    if read_cases(baseline) != read_cases(candidate):
        raise ValueError("Question set changed; comparison rejected")
    if (baseline / INDEX).read_bytes() != (candidate / INDEX).read_bytes():
        raise ValueError("CGFP snapshot changed; comparison rejected")
    report = compare(run_revision(baseline), run_revision(candidate))
    report["baseline_revision"] = subprocess.check_output(
        ["git", "-C", str(baseline), "rev-parse", "HEAD"], text=True).strip()
    report["candidate_revision"] = subprocess.check_output(
        ["git", "-C", str(candidate), "rev-parse", "HEAD"], text=True).strip()
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
