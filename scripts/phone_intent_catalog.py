#!/usr/bin/env python3
"""Offline catalogue experiment. No legal inference or production routing.

Run only on the repository's synthetic evaluation dataset. Expected intents
are exported for human review, never supplied to the classifier. A ranked
candidate is not a validated intent. No automatic exclusion or threshold.
"""
import json
import math
import re
import statistics
import time
from pathlib import Path


def load_catalog(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema_version") != "1.0" or doc.get("status") != "EXPERIMENTAL_REVIEW_REQUIRED":
        raise ValueError("Unexpected catalogue contract")
    rows = doc["mechanisms"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 150:
        raise ValueError("Invalid catalogue length")
    seen = set()
    for row in rows:
        if set(row) != {"id", "topic", "hypothesis", "research_leads"}:
            raise ValueError("Unexpected catalogue fields")
        identifier = row["id"]
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Z][A-Z_0-9]{1,63}", identifier) or identifier in seen:
            raise ValueError("Invalid or duplicate mechanism ID")
        seen.add(identifier)
        if not isinstance(row["topic"], str) or not row["topic"]:
            raise ValueError("Invalid topic")
        if not isinstance(row["hypothesis"], str) or not 1 <= len(row["hypothesis"]) <= 500:
            raise ValueError("Invalid hypothesis")
        if not isinstance(row["research_leads"], list) or not row["research_leads"] or any(
                not isinstance(lead, str) or not lead.strip() for lead in row["research_leads"]):
            raise ValueError("Invalid research leads")
    return rows


def load_cases(path):
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = doc["cases"]
    if (doc.get("schema_version") != "1.0" or doc.get("case_count") != 100
            or not isinstance(rows, list) or len(rows) != 100):
        raise ValueError("Expected repository 100-case synthetic evaluation")
    seen = set()
    for row in rows:
        identifier = row["id"]
        if not isinstance(identifier, str) or not re.fullmatch(r"FPT-\d{3}", identifier) or identifier in seen:
            raise ValueError("Invalid or duplicate case ID")
        seen.add(identifier)
        if any(not isinstance(row.get(key), str) or not row[key].strip()
               for key in ("question", "expected_intent", "category")):
            raise ValueError("Incomplete evaluation case")
    return rows


def select_cases(cases, limit):
    """Cover categories evenly in small pilot runs; preserve full-set order."""
    if limit >= len(cases):
        return list(cases)
    groups = {}
    for case in cases:
        groups.setdefault(case["category"], []).append(case)
    ordered = []
    for index in range(max(map(len, groups.values()), default=0)):
        for group in groups.values():
            if index < len(group):
                ordered.append(group[index])
                if len(ordered) == limit:
                    return ordered
    return ordered


def rank_catalog(question, catalog, score):
    ranked = []
    for item in catalog:
        values = score(question, item["hypothesis"])
        if set(values) != {"entailment", "neutral", "contradiction"} or any(
                type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
                for v in values.values()):
            raise ValueError("Invalid NLI output")
        ranked.append({"id": item["id"], "topic": item["topic"],
                       "hypothesis": item["hypothesis"], "scores": dict(values)})
    ranked.sort(key=lambda row: (-row["scores"]["entailment"], row["id"]))
    return ranked


def evaluate_catalog(cases, catalog, score, *, project=None, memory=None, output=None):
    rows = []
    planned = len(cases)
    report = {"status": "EXPERIMENTAL_UNREVIEWED_INTENT_RANKING",
              "candidate_count": len(catalog), "planned_cases": planned, "cases": rows,
              "review_instruction": "Review all relevant and missing intents against the original question. "
                                    "A top candidate is not a legal conclusion. No accuracy score until review."}

    def save():
        report["completed"] = sum(row["status"] == "OK" for row in rows)
        report["attempted"] = len(rows)
        report["median_full_ms"] = statistics.median(
            r["full_ms"] for r in rows if r["status"] == "OK"
        ) if report["completed"] else None
        if output is not None:
            Path(output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for case in cases:
        available = memory().get("MemAvailable") if memory else None
        if available is not None and available < 350 * 1024:
            report["stop_reason"] = "LOW_MEMORY"
            break
        row = {"id": case["id"], "category": case["category"],
               "question": case["question"], "expected_intent_for_review": case["expected_intent"],
               "review": {"relevant_ids": None, "missing_intents": None,
                          "top_1_acceptable": None, "top_5_coverage": None}}
        try:
            start = time.monotonic()
            full = rank_catalog(case["question"], catalog, score)
            row["full_ms"] = round((time.monotonic() - start) * 1000)
            row["full_ranking"] = full
            if project:
                start = time.monotonic()
                projected = project(case["question"])
                row["projected_ranking"] = rank_catalog(projected, catalog, score)
                row["projected_ms"] = round((time.monotonic() - start) * 1000)
            row["status"] = "OK"
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            row["status"] = type(exc).__name__
        rows.append(row)
        save()
        if row["status"] == "OK":
            print(case["id"], "FULL", ",".join(x["id"] for x in full[:3]),
                  row["full_ms"], "ms", flush=True)
            if project:
                print("PROJECTED", ",".join(x["id"] for x in row["projected_ranking"][:3]), flush=True)
        else:
            print(case["id"], row["status"], flush=True)
    save()
    return report


def self_test():
    catalog = [
        {"id": "A1", "topic": "T", "hypothesis": "h1", "research_leads": ["a"]},
        {"id": "B1", "topic": "T", "hypothesis": "h2", "research_leads": ["b"]},
    ]
    def score(premise, hypothesis):
        assert premise == "synthetic input"
        e = 0.8 if hypothesis == "h2" else 0.2
        return {"entailment": e, "neutral": 1-e, "contradiction": 0.0}
    assert [row["id"] for row in rank_catalog("synthetic input", catalog, score)] == ["B1", "A1"]
    cases = [{"id": "FPT-001", "category": "synthetic", "question": "synthetic input",
              "expected_intent": "never sent to scorer"}]
    result = evaluate_catalog(cases, catalog, score)
    assert result["completed"] == 1
    assert result["cases"][0]["review"]["relevant_ids"] is None
    print("CATALOG_SELF_TEST_OK", flush=True)


if __name__ == "__main__":
    self_test()
