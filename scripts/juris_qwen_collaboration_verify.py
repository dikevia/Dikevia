#!/usr/bin/env python3
"""Replay the fixed public handset pilot through existing Juris validators.

Read-only Neon; no provider calls by default. No production route.
A selected source ID is not a proof of semantic entailment or completeness.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
from uuid import UUID

from juris_oracle_diagnostic import AXES, FIXED_IDS, PILOT, build_source, check_claims
from app.ai_provider import AIProviderUnavailable, verify_claim_entailment
from app.config import settings

MAX_REPORT_BYTES = 65536


def candidates(report, cases):
    if (not isinstance(report, dict) or report.get("scope") != "FROZEN_PUBLIC_EVIDENCE"
            or report.get("complete") is not True):
        raise ValueError("Incomplete or unexpected handset report")
    rows = report.get("rows")
    if not isinstance(rows, list) or not 2 <= len(rows) <= 4:
        raise ValueError("Unexpected trial count")
    indexed = {c["official_number"]: (i, c) for i, c in enumerate(cases, 1)}
    seen = set()
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid trial")
        number, arm = row.get("number"), row.get("arm")
        if not isinstance(number, str) or number not in indexed or arm not in ("BASELINE", "ASSISTED"):
            raise ValueError("Unknown trial")
        key = (number, arm)
        if key in seen:
            raise ValueError("Duplicate trial")
        seen.add(key)
        index, case = indexed[number]
        item = {"number": number, "arm": arm, "status": "NOT_ADMITTED"}
        if row.get("status") == "OK":
            value = row.get("value")
            if (isinstance(value, dict) and value.get("status") == "EXPECTED_SOURCE_SELECTED"
                    and value.get("proof") == "P" + str(index)
                    and value.get("version_id") == case["version_id"]
                    and value.get("document_sha256") == case["text_sha256"]
                    and isinstance(value.get("answer"), str)
                    and 12 <= len(value["answer"].strip()) <= 500
                    and "\n" not in value["answer"] and "\r" not in value["answer"]):
                item.update(status="CANDIDATE", answer=value["answer"].strip())
        result.append(item)
    if not all((number, "BASELINE") in seen for number in indexed):
        raise ValueError("Missing baseline")
    return result


def admit(case, source, answer):
    claim = {"text": answer, "source_id": source["source_id"],
             "quote": case["judicial_reasoning_excerpt"],
             "axis": AXES[case["official_number"]]}
    return check_claims(case, source, {"claims": [claim]},
                        {source["source_id"]: source["excerpt"]})


async def load_sources(cases):
    import asyncpg
    dsn = os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL")
    if not dsn:
        raise RuntimeError("Missing staging corpus connection")
    conn = await asyncpg.connect(dsn, command_timeout=30)
    try:
        async with conn.transaction(readonly=True):
            result = {}
            for case in cases:
                row = await conn.fetchrow("""
                    SELECT d.source_id,d.official_number,d.source_status,d.source_key,
                           d.signature_date,d.document_kind,
                           d.raw_metadata->>'public_service_scope' AS stored_scope,
                           sr.verification_status AS source_registry_status,
                           v.id AS version_id,v.text_sha256,v.full_text
                    FROM legal_documents d JOIN legal_document_versions v ON v.document_id=d.id
                    JOIN legal_source_registry sr ON sr.source_key=d.source_key
                    WHERE d.source_key='JUSTICE_ADMIN_OPEN_DATA' AND v.id=$1
                """, UUID(case["version_id"]))
                if row is None:
                    raise ValueError("Frozen decision not found")
                # Preserve actual scope, never override it to FPT.
                result[case["official_number"]] = build_source(case, dict(row))
            return result
    finally:
        await conn.close()


async def replay(report, cases, sources, *, live=False, verifier=verify_claim_entailment):
    rows = candidates(report, cases)
    indexed = {c["official_number"]: c for c in cases}
    for row in rows:
        row["legal_review"] = "PENDING"
        if row["status"] != "CANDIDATE":
            continue
        case, source = indexed[row["number"]], sources[row["number"]]
        result = admit(case, source, row.pop("answer"))
        claims = result["claims"]
        row.update(stored_scope=source["public_service_scope"],
                   evidence_admitted=len(claims) == 1,
                   rejections=result["invalid_claims"])
        if len(claims) != 1:
            row["status"] = "EVIDENCE_REJECTED"
            continue
        row["status"] = "EVIDENCE_ADMITTED_NOT_ENTAILED"
        if not live:
            continue
        try:
            verdict = await verifier(question=case["question"], claims=claims,
                                     sources=[source], public_service="FPT")
        except AIProviderUnavailable as exc:
            row["status"] = "VERIFIER_UNAVAILABLE"
            row["error"] = type(exc).__name__
            live = False  # Do not keep calling an unavailable provider.
            continue
        row["status"] = ("MODEL_SUPPORT_REVIEW_REQUIRED"
                         if isinstance(verdict, dict) and verdict.get("valid") is True
                         and verdict.get("supported_claim_indices") == [0]
                         else "ENTAILMENT_NOT_VALIDATED")
    return rows


async def run(path, live):
    with path.open("rb") as handle:
        raw = handle.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("Report too large")
    report = json.loads(raw)
    cases = json.loads(PILOT.read_text(encoding="utf-8"))["cases"]
    if len(cases) != 2 or {c["official_number"] for c in cases} != FIXED_IDS:
        raise ValueError("Frozen pilot changed")
    candidates(report, cases)
    if live:
        if os.environ.get("JURIS_QWEN_ALLOW_GEMINI_TEST") != "1":
            raise RuntimeError("Explicit Gemini test authorization required")
        if not str(settings.ai_model).lower().startswith("gemini"):
            raise RuntimeError("Configured model is not Gemini")
    sources = await load_sources(cases)
    return {"scope": "FIXED_PUBLIC_PILOT_ONLY", "legal_review": "PENDING",
            "live_requested": live, "rows": await replay(report, cases, sources, live=live)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true",
                        help="Up to four logical provider verifications; review quota first")
    args = parser.parse_args()
    result = asyncio.run(run(args.report, args.live))
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print("REPORT_WRITTEN", args.out.name)


if __name__ == "__main__":
    main()
