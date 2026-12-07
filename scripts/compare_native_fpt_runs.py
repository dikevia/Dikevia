#!/usr/bin/env python3
"""Summarize one native Juris export or compare two locally.

Usage: python scripts/compare_native_fpt_runs.py baseline.json [candidate.json]

Paired results require identical case IDs and exact question texts. The report
contains aggregate timing and software verification status, with no case text,
answers, sources or request identifiers. Legal accuracy requires human review.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path


STATUSES = ("VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE")
SERVER_MODES = ("HYBRID", "LEXICAL", "LEXICAL_FALLBACK", "NOT_RUN", "SEMANTIC_VECTOR")
LEGACY_CLIENT_TAGS = ("HYBRID_REQUESTED", "LEXICAL_FALLBACK")


@dataclass(frozen=True)
class Response:
    question: str
    verification_status: str
    elapsed_ms: int
    source_cards: int
    server_mode: str
    legacy_client_tag: str | None
    revision: str | None
    deadline_exceeded: bool | None


def read_export(path: Path) -> tuple[int, dict[str, Response]]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("could not read a valid UTF-8 benchmark JSON export") from None

    if not isinstance(document, dict) or not isinstance(document.get("responses"), list):
        raise ValueError("expected a native benchmark export with a responses array")

    rows = document["responses"]
    collected = document.get("responses_collected")
    if type(collected) is not int or collected != len(rows):
        raise ValueError("responses_collected must match the number of records")
    total = document.get("questions_total")
    if type(total) is not int or total < len(rows):
        raise ValueError("questions_total must be at least responses_collected")

    responses: dict[str, Response] = {}
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"record {index} must be a JSON object")
        case_id = row.get("id")
        question = row.get("question")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError(f"record {index} has an invalid case ID")
        if case_id in responses:
            raise ValueError(f"record {index} has a duplicate case ID")
        if not isinstance(question, str) or not question.strip():
            raise ValueError(f"record {index} has a missing question")

        status = row.get("verification_status")
        elapsed_ms = row.get("elapsed_ms")
        sources = row.get("sources")
        if status not in STATUSES:
            raise ValueError(f"record {index} has an invalid verification_status")
        if type(elapsed_ms) is not int or elapsed_ms < 0:
            raise ValueError(f"record {index} has an invalid elapsed_ms")
        if not isinstance(sources, list):
            raise ValueError(f"record {index} has an invalid sources array")

        server_mode = row.get("retrieval_mode")
        export_tag = row.get("benchmark_retrieval_mode")
        legacy_client_tag = None
        if server_mode not in SERVER_MODES:
            server_mode = "UNREPORTED"
            # These mirror values were absent in legacy native exports.
            if export_tag in ("HYBRID", "LEXICAL", "NOT_RUN"):
                server_mode = export_tag
            elif export_tag in LEGACY_CLIENT_TAGS:
                # Legacy and server-confirmed fallback have the same spelling.
                # Only the dedicated server field distinguishes confirmed fallback.
                legacy_client_tag = export_tag

        revision = row.get("revision")
        revision = revision.lower() if isinstance(revision, str) and re.fullmatch(r"[a-fA-F0-9]{7,40}", revision) else None
        deadline = row.get("deadline_exceeded")
        responses[case_id] = Response(
            question, status, elapsed_ms, len(sources), server_mode, legacy_client_tag,
            revision, deadline if isinstance(deadline, bool) else None,
        )
    return total, responses


def latency_summary(values: list[int]) -> dict:
    return {
        "samples": len(values),
        "min": min(values, default=None),
        "mean": statistics.mean(values) if values else None,
        "p50": statistics.median(values) if values else None,
        "p95": statistics.quantiles(values, n=100, method="inclusive")[94]
        if len(values) > 1 else next(iter(values), None),
        "max": max(values, default=None),
    }


def summarize(responses: list[Response]) -> dict:
    latencies = [response.elapsed_ms for response in responses]
    statuses = Counter(response.verification_status for response in responses)
    deadlines = [response.deadline_exceeded for response in responses if response.deadline_exceeded is not None]
    return {
        "responses_collected": len(responses),
        "verification_status_counts": {status: statuses[status] for status in STATUSES},
        "latency_ms": {
            **latency_summary(latencies),
            "under_10s": sum(value < 10_000 for value in latencies),
            "under_30s": sum(value < 30_000 for value in latencies),
        },
        "source_cards": sum(response.source_cards for response in responses),
        "with_source_cards": sum(response.source_cards > 0 for response in responses),
        "revision_counts": dict(sorted(Counter(response.revision or "UNREPORTED" for response in responses).items())),
        "server_deadline_known_count": len(deadlines),
        "server_deadline_exceeded_count": sum(deadlines),
        "server_deadline_rate": sum(deadlines) / len(responses) if deadlines and len(deadlines) == len(responses) else None,
    }


def summarize_run(total: int, responses: dict[str, Response]) -> dict:
    by_mode: dict[str, list[Response]] = defaultdict(list)
    legacy_tags: Counter[str] = Counter()
    for response in responses.values():
        by_mode[response.server_mode].append(response)
        if response.legacy_client_tag:
            legacy_tags[response.legacy_client_tag] += 1
    return {
        "questions_total": total,
        **summarize(list(responses.values())),
        "server_mode_counts": {mode: len(rows) for mode, rows in sorted(by_mode.items())},
        "legacy_client_tag_counts": dict(sorted(legacy_tags.items())),
        "by_server_mode": {mode: summarize(rows) for mode, rows in sorted(by_mode.items())},
    }


def summarize_pairs(baseline: dict[str, Response], candidate: dict[str, Response]) -> dict:
    shared_ids = baseline.keys() & candidate.keys()
    transitions: dict[tuple[str, str], list[tuple[Response, Response]]] = defaultdict(list)
    for case_id in shared_ids:
        before, after = baseline[case_id], candidate[case_id]
        if before.question == after.question:
            transitions[before.server_mode, after.server_mode].append((before, after))

    mode_summaries = []
    for (baseline_mode, candidate_mode), pairs in sorted(transitions.items()):
        baseline_latencies = [before.elapsed_ms for before, _ in pairs]
        candidate_latencies = [after.elapsed_ms for _, after in pairs]
        status_transitions = Counter(
            (before.verification_status, after.verification_status) for before, after in pairs
        )
        mode_summaries.append({
            "baseline_mode": baseline_mode,
            "candidate_mode": candidate_mode,
            "pairs": len(pairs),
            "baseline_latency_ms": latency_summary(baseline_latencies),
            "candidate_latency_ms": latency_summary(candidate_latencies),
            "latency_delta_ms": latency_summary([
                after - before for before, after in zip(baseline_latencies, candidate_latencies)
            ]),
            "verification_status_transitions": [
                {"baseline": before, "candidate": after, "count": count}
                for (before, after), count in sorted(status_transitions.items())
            ],
        })

    same_question = sum(len(pairs) for pairs in transitions.values())
    return {
        "same_question": same_question,
        "changed_question": len(shared_ids) - same_question,
        "baseline_only": len(baseline) - len(shared_ids),
        "candidate_only": len(candidate) - len(shared_ids),
        "by_server_mode_transition": mode_summaries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="original native JSON export")
    parser.add_argument("candidate", type=Path, nargs="?", help="native JSON export to compare")
    args = parser.parse_args()

    try:
        baseline_total, baseline = read_export(args.baseline)
    except ValueError as exc:
        parser.error(f"baseline: {exc}")
    report = {
        "verification_status_origin": "SOFTWARE",
        "p95_method": "LINEAR_INCLUSIVE",
        "baseline": summarize_run(baseline_total, baseline),
    }

    if args.candidate is not None:
        try:
            candidate_total, candidate = read_export(args.candidate)
        except ValueError as exc:
            parser.error(f"candidate: {exc}")
        report["candidate"] = summarize_run(candidate_total, candidate)
        report["paired"] = summarize_pairs(baseline, candidate)

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
