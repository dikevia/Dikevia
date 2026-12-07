#!/usr/bin/env python3
"""Offline synthetic evidence-anchor probe for the existing founder phone checkout.

No server, model, credentials, private corpus, network requests or file writes.
Reports only aggregate timings, process peak RSS and test outcomes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import resource
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.evidence_text import locate_literal_evidence  # noqa: E402


def available_mib() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def peak_rss_mib() -> float:
    # Linux/Android reports KiB, macOS bytes.
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(value / (1024 ** 2 if sys.platform == "darwin" else 1024), 2)


def main() -> int:
    available = available_mib()
    # Precaution only, not a validated handset performance threshold.
    if available is not None and available < 1000:
        print(json.dumps({"status": "SKIPPED_LOW_MEMORY", "available_mib": available}))
        return 2
    quote = "L’agent ne peut pas bénéficier de cette mesure."
    padding = "Paragraphe synthétique destiné à la mesure locale.\n"
    results = []
    for size in (10_000, 50_000, 200_000):
        prefix = (padding * (size // len(padding) + 1))[:size]
        full = prefix + quote + "\nFin."
        digest = hashlib.sha256(full.encode()).hexdigest()
        start = time.perf_counter()
        anchored = locate_literal_evidence(full, quote, expected_sha256=digest)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 3)
        spans = anchored.get("spans", [])
        correct = (anchored.get("status") == "LITERAL_ANCHOR"
                   and len(spans) == 1
                   and full[spans[0]["start"]:spans[0]["end"]] == quote
                   and spans[0]["start"] == len(prefix))
        results.append({"characters": len(full), "elapsed_ms": elapsed_ms,
                        "offset_verified": correct})
    full = quote + "\n" + quote
    checks = {
        "ambiguous": locate_literal_evidence(full, quote, expected_sha256=hashlib.sha256(full.encode()).hexdigest())["status"] == "AMBIGUOUS_LITERAL",
        "changed_version": locate_literal_evidence(full, quote, expected_sha256="0" * 64)["status"] == "HASH_MISMATCH",
        "negation_preserved": locate_literal_evidence(quote, quote.replace("ne peut pas", "peut"), expected_sha256=hashlib.sha256(quote.encode()).hexdigest())["status"] == "NOT_FOUND",
    }
    passed = all(checks.values()) and all(row["offset_verified"] for row in results)
    print(json.dumps({
        "status": "PASS" if passed else "FAIL",
        "synthetic_only": True, "network_requests": 0, "database_writes": 0,
        "available_mib_before": available, "available_mib_after": available_mib(),
        "process_peak_rss_mib": peak_rss_mib(), "checks": checks, "results": results,
        "scope": "literal location only; no legal interpretation or PDF parsing",
    }, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
