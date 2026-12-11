#!/usr/bin/env python3
"""Replay a native FPT benchmark prefix offline using exports and optional traces.

Raw provider fixtures must contain only public or synthetic evidence. The report
prints identifiers, stage codes and counts, never claim text or quotations.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
from collections import Counter
from pathlib import Path

if __package__:
    from .fpt_benchmark import load_json, questions_from, records_by_id
else:
    from fpt_benchmark import load_json, questions_from, records_by_id

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "android/app/src/main/assets/fpt_questions_100.json"
CASE_IDS = tuple(f"FPT-{number:03d}" for number in range(1, 11))
REQUEST_ID = re.compile(r"\brequest_id=([0-9a-f-]{36})\b", re.IGNORECASE)
COUNTERS = re.compile(r"(?:rejected|coverage)=(\{[^}]*\})")
FIELD = re.compile(r"\b([a-z_]+)=([\w:,.-]+)")
PUBLIC_TYPES = {
    "LEGIFRANCE_API", "LEGIFRANCE_LEGI", "LEGIFRANCE_LODA", "LEGIFRANCE_JORF",
    "LEGIFRANCE_CETAT", "LEGIFRANCE_CETAT_SEARCH", "LEGIFRANCE_CETAT_FULL_TEXT",
    "CGFP_SNAPSHOT", "DILA_CIRCULAIRES", "OTHER_OFFICIAL",
    "SERVICE_PUBLIC_PART", "INSTITUTIONAL_GUIDANCE",
}


def stage_records(logs: list, request_id: str | None) -> dict:
    """Match only the same request ID, leaving missing stages absent."""
    result = {}
    for entry in logs:
        message = entry.get("message", "") if isinstance(entry, dict) else entry
        if not isinstance(message, str):
            continue
        match = REQUEST_ID.search(message)
        if not request_id or not match or match[1] != request_id:
            continue
        fields = dict(FIELD.findall(message))
        if "JURIS_TURN_DURATION " in message:
            result["turn"] = {
                name: fields[name] for name in ("reason", "retrieval_mode", "elapsed_ms") if name in fields
            }
        elif "JURIS_STAGE_TIMING " in message or "JURIS_RETRIEVAL_TIMING " in message:
            phase = fields.get("phase") or fields.get("branch")
            elapsed = fields.get("elapsed_ms", "")
            if phase and elapsed.isdecimal():
                result.setdefault("timing_ms", {}).setdefault(phase, []).append(int(elapsed))
        elif "JURIS_LITERAL_DOCUMENTARY_ANSWER " in message:
            result["documentary_fallback_reason"] = fields.get("original_reason")
        elif "JURIS_DOCUMENTARY_STAGE " in message:
            phase = fields.get("phase")
            if phase in {
                "neon_retrieved", "neon_interleaved", "piste_retrieved", "retrieved",
                "exact_admitted", "documentary_pool", "generation_eligible", "generation_reranked",
                "generation_selected", "provider_payload", "transmitted", "cited", "documentary_cited", "documentary_fallback",
                "documentary_deadline",
            }:
                refs = [
                    value for value in fields.get("public_refs", "").split(",")
                    if value.partition(":")[0] in PUBLIC_TYPES
                ]
                stage = {"total": int(fields["total"]), "public_refs": refs}
                official_ids = fields.get("public_official_ids")
                if official_ids:
                    stage["official_ids"] = {
                        ref: identifier for value in official_ids.split(",")
                        for ref, _, identifier in [value.rpartition(":")]
                        if ref in refs and re.fullmatch(r"(?:LEGIARTI|LEGITEXT)\d{12}", identifier)
                    }
                result.setdefault("documentary", {}).setdefault(phase, []).append(stage)
        elif "JURIS_EXACT_ARTICLE_LOOKUP " in message:
            result.setdefault("exact_article_lookups", []).append({
                key: fields[key] for key in ("article", "outcome") if key in fields
            })
        elif "DIKEVIA_SOURCE_EXCLUSION " in message and fields.get("source_type") in PUBLIC_TYPES:
            result.setdefault("source_exclusions", []).append({
                key: fields[key] for key in ("phase", "source_type", "source_ref", "reason") if key in fields
            })
        elif "JURIS_CLAIM_VALIDATION " in message:
            counts = {name: fields[name] for name in ("proposed", "accepted") if name in fields}
            for counter in COUNTERS.finditer(message):
                name = counter.group().split("=", 1)[0]
                values = ast.literal_eval(counter[1])
                counts[name] = {key: value for key, value in values.items() if isinstance(value, int)}
            result["claim_validation"] = counts
        elif "JURIS_CLAIM_ENTAILMENT " in message:
            result["entailment"] = {
                name: int(fields[name]) for name in ("checked", "supported") if name in fields
            }
        elif "JURIS_CLAIM_FINAL_CITATION " in message:
            result["final_citation"] = {
                name: int(fields[name]) for name in ("checked", "rejected") if name in fields
            }
        elif "JURIS_PISTE_RETRIEVAL " in message:
            result.setdefault("piste", []).append({
                name: int(fields[name]) for name in ("code_hits", "regulatory_hits", "case_hits", "failed", "timeouts")
                if name in fields
            })
    return result


def evidence_history(trace: dict) -> dict:
    """Index observed public stages by exact reference, without inferring missing events."""
    records = {}
    for phase, batches in trace.get("documentary", {}).items():
        for batch in batches:
            for ref in batch["public_refs"]:
                record = records.setdefault(ref, {"observed_stages": [], "exclusions": [], "official_ids": []})
                if phase not in record["observed_stages"]:
                    record["observed_stages"].append(phase)
                identifier = batch.get("official_ids", {}).get(ref)
                if identifier and identifier not in record["official_ids"]:
                    record["official_ids"].append(identifier)
    for exclusion in trace.get("source_exclusions", []):
        source_type, source_ref = exclusion.get("source_type"), exclusion.get("source_ref")
        if source_type not in PUBLIC_TYPES or not source_ref or source_ref == "unavailable":
            continue
        ref = f"{source_type}:{source_ref}"
        record = records.setdefault(ref, {"observed_stages": [], "exclusions": [], "official_ids": []})
        event = {key: exclusion[key] for key in ("phase", "reason") if key in exclusion}
        if event and event not in record["exclusions"]:
            record["exclusions"].append(event)
    return records


def controlled_replay(fixture: dict) -> dict:
    """Run the existing parsers and validators against a fixed provider capture."""
    from app.ai_provider import parse_generated_claims, parse_structured_answer, validate_entailment_verdicts
    from app.legal_assurance import validate_claim_evidence

    sent = fixture["transmitted_excerpts"]
    sources = [source for source in fixture["sources"] if source.get("source_id") in sent]
    raw = fixture["generation"]
    parsed = parse_generated_claims(raw, fixture.get("axis_labels"))
    result = validate_claim_evidence(
        parsed, sources, required_axes=fixture.get("required_axes"),
        facts_period=fixture.get("facts_period"), public_service=fixture.get("public_service", "FPT"),
        transmitted_excerpts=sent,
    )
    proposed = (parsed or {}).get("claims")
    checked = {
        "generation": "INVALID_FORMAT" if not isinstance(proposed, list) else (
            "EMPTY_CLAIMS" if not proposed else "CLAIMS_RETURNED"
        ),
        "proposed": len(proposed) if isinstance(proposed, list) else None,
        "accepted": len(result["claims"]),
        "claim_rejections": dict(Counter(
            error.split(":", 1)[1] if re.match(r"claim_\d+:", error) else error.split(":", 1)[0]
            for error in result["invalid_claims"]
        )),
        "axis_coverage": dict(Counter(item["status"] for item in result.get("axis_coverage", []))),
    }
    if result["claims"] and "entailment" in fixture:
        verifier = parse_structured_answer(fixture["entailment"])
        validation = validate_entailment_verdicts(verifier, result["claims"], sources)
        checked["supported"] = len(validation.get("supported_claim_indices", []))
        checked["verifier_rejections"] = dict(Counter(
            error.split(":", 1)[-1] for error in validation["invalid"]
        ))
        checked["verifier_declared"] = dict(Counter(
            item["verdict"]
            for item in (verifier or {}).get("verdicts", [])
            if isinstance(item, dict) and item.get("verdict") in {"SUPPORTED", "INSUFFICIENT", "CONTRADICTED"}
        )) if isinstance((verifier or {}).get("verdicts"), list) else {}
    return checked


def report(export, logs=(), fixtures=None, *, limit: int = len(CASE_IDS), include_evidence_history: bool = False) -> dict:
    canonical = records_by_id(questions_from(load_json(str(DATASET))), "questions")
    responses = records_by_id(export, "réponses")
    fixtures = fixtures or {}
    cases = []
    if not 1 <= limit <= len(canonical):
        raise ValueError(f"Le nombre de questions doit être entre 1 et {len(canonical)}.")
    for case_id in sorted(canonical)[:limit]:
        record = responses.get(case_id)
        if record is None or record.get("question") != canonical[case_id]["question"]:
            raise ValueError(f"{case_id} absent ou différent du référentiel Android.")
        embedding = record.get("embedding_diagnostics")
        diagnostics = {}
        if isinstance(embedding, dict):
            status = embedding.get("status")
            if status in (
                "ENCODED", "NOT_INITIALIZED", "PAGE_NETWORK", "PAGE_HTTP", "MODEL_FAILED",
                "ENCODING_FAILED", "ENCODING_TIMEOUT", "INTERRUPTED",
            ):
                diagnostics["status"] = status
            diagnostics.update({
                key: value for key in ("encoding_ms", "readiness_ms", "page_attempts")
                if type(value := embedding.get(key)) is int and value >= 0
            })
            http_status = embedding.get("page_http_status")
            if type(http_status) is int and 100 <= http_status <= 599:
                diagnostics["page_http_status"] = http_status
            webview = embedding.get("webview_major")
            if type(webview) is int and 1 <= webview <= 999:
                diagnostics["webview_major"] = webview
            failure = embedding.get("failure_code")
            if failure in (
                "WASM_UNAVAILABLE", "WASM_INITIALIZATION", "TOKENIZER_DOWNLOAD", "TOKENIZER_INITIALIZATION",
                "MODEL_DOWNLOAD", "ASSET_DOWNLOAD", "ONNX_INITIALIZATION", "MODEL_INITIALIZATION_FAILED",
                "WARMUP_INFERENCE", "WARMUP_INVALID_VECTOR", "CSP_BLOCKED", "WARMUP_TIMEOUT",
                "WORKER_LOAD_FAILED", "WORKER_START_FAILED", "MODEL_RUNTIME_FAILED",
            ):
                diagnostics["failure_code"] = failure
        trace = stage_records(logs, record.get("request_id"))
        cases.append({
            "id": case_id,
            **{name: record.get(name) for name in (
                "revision", "retrieval_mode", "verification_status", "elapsed_ms", "deadline_exceeded",
            )},
            "trace": trace,
            **({"evidence_history": evidence_history(trace)} if include_evidence_history else {}),
            **({"embedding_diagnostics": diagnostics} if diagnostics else {}),
            **({"controlled_replay": controlled_replay(fixtures[case_id])} if case_id in fixtures else {}),
        })
    return {"cases": cases}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", help="Export JSON Android")
    parser.add_argument("--logs", action="append", default=[], help="JSON Render avec liste logs, ou liste JSON")
    parser.add_argument("--fixtures", help="Objet JSON indexé par ID FPT contenant les captures contrôlées")
    parser.add_argument("--limit", type=int, default=len(CASE_IDS), help="Nombre de questions à rejouer depuis FPT-001")
    parser.add_argument("--evidence-history", action="store_true", help="Historique des étapes publiques par référence exacte")
    args = parser.parse_args()
    logs = []
    for path in args.logs:
        data = load_json(path)
        logs.extend(data["logs"] if isinstance(data, dict) else data)
    print(json.dumps(report(load_json(args.export), logs, load_json(args.fixtures) if args.fixtures else None, limit=args.limit,
                            include_evidence_history=args.evidence_history),
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
