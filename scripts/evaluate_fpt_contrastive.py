#!/usr/bin/env python3
"""Offline contrastive evaluation of exported embeddings; no network or database."""
import argparse
import json
import math
from pathlib import Path


def evaluate(dataset, export):
    items = dataset["items"]
    expected = {item["id"]: item["text"] for item in items}
    if not expected or len(expected) != len(items):
        raise ValueError("Invalid dataset identities")
    dimension = export["dimensions"]
    if type(dimension) is not int or dimension <= 0:
        raise ValueError("Invalid dimensions")
    vectors = {}
    for item in export["items"]:
        identifier = item["id"]
        if identifier in vectors or identifier not in expected or item["text"] != expected[identifier]:
            raise ValueError("Duplicate, unknown or mismatched item")
        vector = item["embedding"]
        if len(vector) != dimension or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector):
            raise ValueError("Invalid vector")
        norm = math.hypot(*vector)
        if not math.isfinite(norm) or not norm:
            raise ValueError("Invalid norm")
        vectors[identifier] = [v / norm for v in vector]
    if vectors.keys() != expected.keys():
        raise ValueError("Incomplete export")
    cases = dataset["cases"]
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Invalid cases")
    results = []
    for case in cases:
        q, p, n = (case[key] for key in ("query", "positive", "negative"))
        if len({q, p, n}) != 3 or not {q, p, n} <= vectors.keys():
            raise ValueError("Invalid case references")
        positive = math.fsum(a*b for a, b in zip(vectors[q], vectors[p]))
        negative = math.fsum(a*b for a, b in zip(vectors[q], vectors[n]))
        margin = positive - negative
        results.append({"id": case["id"], "positive_cosine": positive,
                        "negative_cosine": negative, "margin": margin,
                        "pass": margin > 1e-9})
    return {"status": "SEMANTIC_ONLY_NOT_LEGAL_VALIDATION",
            "model": export["model"], "count": len(results),
            "accuracy": sum(row["pass"] for row in results) / len(results),
            "mean_margin": math.fsum(row["margin"] for row in results) / len(results),
            "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--embeddings", required=True)
    args = parser.parse_args()
    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    export = json.loads(Path(args.embeddings).read_text(encoding="utf-8"))
    print(json.dumps(evaluate(dataset, export), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
