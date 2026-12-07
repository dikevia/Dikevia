#!/usr/bin/env python3
"""Read-only, two-case reverse-stage diagnostic. No production route or writes.

Default: replay literal judicial propositions through the real evidence validator.
--live: explicitly opt into actual configured provider calls, three independent
generation trials and three independent oracle-claim verifier trials per case.
Only the two fixed public decisions, not arbitrary tenant/user documents.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import time
from datetime import date
from pathlib import Path
from uuid import UUID

from app.ai_provider import (
    analyze_question, parse_generated_claims, verify_claim_entailment,
    AIProviderUnavailable, AIAnalysisRefusedNoSources,
)
from app.legal_assurance import prepare_claim_sources, validate_claim_evidence
from app.legal_corpus import temporal_status
from app.config import settings

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "docs/quality/jurisprudence_oracle_pilot_v1.json"
BASELINE = "7e52afcbc1b7dcc98aeec83931c1bd20776bde4a"
FIXED_IDS = {"2105121", "495124"}
REFERENCE_DATE = date(2026, 12, 7)
AXES = {
    "2105121": "Portée du jugement sur le maintien de la prime collective",
    "495124": "Exigence du débat contradictoire après réouverture de l'instruction",
}
# Literal judicial reasoning, not a purported human-reviewed paraphrase.
# The historical judgment is the object of the question, not current legal advice.

def build_source(case, record, *, qualify_oracle=False):
    """Check exact version identity and digest before any provider or validator call."""
    for key in ("source_id", "official_number", "text_sha256", "source_status", "source_key"):
        expected = {"source_status": "OFFICIAL_XML_IMPORTED", "source_key": "JUSTICE_ADMIN_OPEN_DATA"}.get(key)
        if expected is None:
            expected = case[key]
        if record.get(key) != expected:
            raise ValueError(f"source mismatch: {key}")
    if str(record["version_id"]) != case["version_id"]:
        raise ValueError("version mismatch")
    if record["source_registry_status"] != "VERIFIED" or record["document_kind"] != "ADMIN_CASELAW":
        raise ValueError("source registry mismatch")
    if str(record["signature_date"]) != case["signature_date"]:
        raise ValueError("decision date mismatch")
    full_text = record["full_text"]
    if hashlib.sha256(full_text.encode("utf-8")).hexdigest() != case["text_sha256"]:
        raise ValueError("document digest mismatch")
    excerpt = case["judicial_reasoning_excerpt"]
    if excerpt not in full_text or not 20 <= len(excerpt) <= 1000:
        raise ValueError("oracle excerpt mismatch")
    stored_scope = record["stored_scope"]
    if stored_scope != case["scope"]:
        raise ValueError("stored scope changed since pilot freeze")
    scope = "FPT" if qualify_oracle else stored_scope
    return {
        "source_id": "CORPUS_VERSION_" + str(record["version_id"]),
        "official_source_id": record["source_id"],
        "official_number": record["official_number"],
        "version_id": str(record["version_id"]),
        "text_sha256": case["text_sha256"],
        "source_type": "OTHER_OFFICIAL",
        "source_key": record["source_key"],
        "source_registry_status": record["source_registry_status"],
        "source_status": record["source_status"],
        "document_kind": record["document_kind"],
        "title": f'{case["jurisdiction"]} — {case["official_number"]}',
        "signature_date": case["signature_date"],
        "public_service_scope": scope,
        "official_source": True,
        "content_kind": "FULL_TEXT",
        "full_text": full_text,
        "excerpt": excerpt,
        "analysis_eligible": True,
        "temporal_status": temporal_status(None, None, REFERENCE_DATE, "ADMIN_CASELAW",
                                             date.fromisoformat(case["signature_date"])),
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "research_axis_matches": [AXES[case["official_number"]]],
    }


def literal_claim(case, source):
    quote = case["judicial_reasoning_excerpt"]
    return {"text": quote, "quote": quote, "source_id": source["source_id"],
            "axis": AXES[case["official_number"]]}


def check_claims(case, source, parsed, transmitted):
    return validate_claim_evidence(
        parsed, [source], required_axes=[AXES[case["official_number"]]],
        public_service="FPT", transmitted_excerpts=transmitted,
    )


def fixed_replay(case, source):
    eligible, _ = prepare_claim_sources([source], "FPT")
    literal = literal_claim(case, source)
    result = check_claims(case, source, {"claims": [literal]},
                          {source["source_id"]: source["excerpt"]})
    return {"scope": source["public_service_scope"],
            "citable": len(eligible.get(source["source_id"], [])) == 1,
            "accepted": len(result["claims"]), "rejections": result["invalid_claims"]}


async def live_trial(case, source, *, stage, trial):
    started = time.monotonic()
    trace = {"stage": stage, "trial": trial, "status": "NOT_RUN",
             "qualification": "ORACLE_FPT_DIAGNOSTIC_ONLY",
             "input": {"question": case["question"], "source_id": source["source_id"],
                       "source_digest": source["text_sha256"], "axis": AXES[case["official_number"]],
                       "excerpt": source["excerpt"]}}
    try:
        if stage == "SYNTHESIS":
            generated = await analyze_question(
                question=case["question"], employer="Collectivité territoriale",
                facts_date=None, sources=[source], require_claim_evidence=True,
                legal_context={"versant_fonction_publique": "FPT",
                               "axes_recherche_documentaire": [AXES[case["official_number"]]]},
            )
            if generated is None:
                trace["status"] = "PROVIDER_NOT_CONFIGURED"
            else:
                parsed = parse_generated_claims(generated.content, generated.research_axis_labels)
                trace["output"] = {"parsed": parsed, "model": generated.model,
                                   "reported_model": generated.reported_model,
                                   "transmitted_excerpts": generated.transmitted_excerpts}
                if generated.transmitted_excerpts is None:
                    trace["status"] = "MISSING_TRANSMISSION_TRACE"
                else:
                    checked = check_claims(case, source, parsed, generated.transmitted_excerpts)
                    trace["evidence_validation"] = {"accepted": checked["claims"],
                                                    "rejections": checked["invalid_claims"]}
                    trace["status"] = "RETURNED" if parsed is not None else "INVALID_FORMAT"
        else:
            literal = literal_claim(case, source)
            validated = check_claims(case, source, {"claims": [literal]},
                                     {source["source_id"]: source["excerpt"]})
            trace["input"]["oracle_claim"] = literal
            if len(validated["claims"]) != 1:
                trace["status"] = "ORACLE_CLAIM_REJECTED_BEFORE_VERIFIER"
                trace["rejections"] = validated["invalid_claims"]
            else:
                verdict = await verify_claim_entailment(
                    question=case["question"], claims=validated["claims"],
                    sources=[source], public_service="FPT")
                trace["output"] = verdict
                trace["status"] = "RETURNED"
    except (AIProviderUnavailable, AIAnalysisRefusedNoSources) as exc:
        trace["status"] = type(exc).__name__
    trace["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return trace


async def run(*, live):
    import asyncpg

    pilot = json.loads(PILOT.read_text(encoding="utf-8"))
    cases = pilot["cases"]
    if len(cases) != 2 or {c["official_number"] for c in cases} != FIXED_IDS:
        raise ValueError("fixed public pilot changed")
    dsn = os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL")
    if not dsn:
        raise RuntimeError("Missing staging corpus connection")
    conn = await asyncpg.connect(dsn, command_timeout=30)
    records = {}
    try:
        async with conn.transaction(readonly=True):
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
                    raise ValueError("frozen decision not found")
                records[case["official_number"]] = dict(row)
    finally:
        await conn.close()
    report = {"schema_version": "1.0", "baseline_reference": BASELINE,
              "reference_date": REFERENCE_DATE.isoformat(),
              "legal_review_status": "PENDING", "live_requested": live,
              "provider_model": settings.ai_model if live else None,
              "trials_per_live_stage": 3 if live else 0, "cases": []}
    for case in cases:
        row = records[case["official_number"]]
        stored = build_source(case, row)
        oracle = build_source(case, row, qualify_oracle=True)
        result = {"case_number": case["official_number"], "stored": fixed_replay(case, stored),
                  "oracle_scope": fixed_replay(case, oracle), "trials": []}
        if live:
            for stage in ("SYNTHESIS", "VERIFIER"):
                for trial in range(1, 4):
                    result["trials"].append(await live_trial(case, oracle, stage=stage, trial=trial))
        report["cases"].append(result)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Explicitly allow 12 logical provider operations")
    args = parser.parse_args()
    report = asyncio.run(run(live=args.live))
    # Do not log full court texts or provider prompts. Store only the bounded traces.
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({"cases": len(report["cases"]), "live": args.live,
                      "stored": [c["stored"] for c in report["cases"]],
                      "oracle": [c["oracle_scope"] for c in report["cases"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
