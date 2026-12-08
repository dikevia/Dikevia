"""Offline passage-level retrieval evaluation; no DB, model or network access.

The interval intersection calculation is adapted from LegalBench-RAG,
legalbenchrag/run_benchmark.py, revision 431bc8f2488a81569ab7259fa633dcc50ab77f9a.
https://github.com/ZeroEntropy-AI/legalbenchrag/blob/431bc8f2488a81569ab7259fa633dcc50ab77f9a/legalbenchrag/run_benchmark.py

Changes: merge overlapping spans on both sides to avoid double counting;
match exact source/version/hash identities, not filenames; validate offsets;
unjudged cases are not scored. No legal applicability or answer-quality claim.

Upstream license:
The MIT License (MIT)

Copyright (c) 2025 ZeroEntropy

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path


def _merged(records: list[dict]) -> dict:
    groups = defaultdict(list)
    for record in records:
        identity = tuple(record.get(key) for key in ("source_type", "source_id", "version_id", "text_sha256"))
        if not all(isinstance(value, str) and value.strip() for value in identity):
            raise ValueError("Exact source, version and hash required.")
        if not re.fullmatch(r"[a-f0-9]{64}", identity[-1]):
            raise ValueError("Invalid text SHA-256.")
        start, end = record.get("start"), record.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            raise ValueError("Invalid half-open Unicode code-point offsets.")
        groups[identity].append((start, end))
    result = {}
    for identity, spans in groups.items():
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        result[identity] = merged
    return result


def score_passages(expected: list[dict], retrieved: list[dict]) -> dict:
    """Score character coverage of independently judged, exact-version passages.

    Offsets must already be verified against the hash-bound original text.
    An empty expected set is unjudged, not a perfect or failed retrieval.
    """
    gold, hits = _merged(expected), _merged(retrieved)
    total_relevant_len = sum(end - start for spans in gold.values() for start, end in spans)
    total_retrieved_len = sum(end - start for spans in hits.values() for start, end in spans)
    relevant_retrieved_len = 0
    for identity, spans in hits.items():
        for snippet in spans:
            for gt_snippet in gold.get(identity, []):
                # Interval intersection adapted from LegalBench-RAG (MIT).
                common_min = max(snippet[0], gt_snippet[0])
                common_max = min(snippet[1], gt_snippet[1])
                if common_max > common_min:
                    relevant_retrieved_len += common_max - common_min
    return {
        "judged": bool(total_relevant_len),
        "relevant_characters": total_relevant_len,
        "retrieved_unique_characters": total_retrieved_len,
        "overlapping_characters": relevant_retrieved_len,
        "precision": (relevant_retrieved_len / total_retrieved_len if total_retrieved_len else 0.0)
        if total_relevant_len else None,
        "recall": relevant_retrieved_len / total_relevant_len if total_relevant_len else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", type=Path, help="Local JSON object with expected and retrieved span arrays")
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding="utf-8"))
    print(json.dumps(score_passages(data["expected"], data["retrieved"]), indent=2))


if __name__ == "__main__":
    main()
