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



# Fixed multi-source pilot, independent of production retrieval and ranking.
# The two legal rules are a documentary test reference, not a human-certified
# answer to a real employment dispute. Never change live eligibility here.
REGULATORY_DATE = date(2026, 12, 9)
REGULATORY_QUESTION = (
    "Un fonctionnaire territorial titulaire est concerné par un projet de modification "
    "de ses horaires de travail. Quels textes encadrent la consultation du CST et "
    "quels éléments le syndicat doit-il vérifier avant de contester la procédure ?"
)
REGULATORY_AXES = ["Consultation du CST pour les projets relatifs au temps de travail",
                   "Compétence et avis préalable pour la mise en place des cycles de travail"]
REGULATORY_SPECS = (
    ("LEGIARTI000054087794", "R253-7", "LEGIFRANCE_API",
     "Des projets de décision relatifs au temps de travail et au compte épargne-temps des agents publics territoriaux",
     "Le CST est saisi pour avis des projets de décision relatifs au temps de travail des agents publics territoriaux."),
    ("LEGITEXT000054089774", "2001-623", "LEGIFRANCE_LODA",
     "détermine, après avis du comité social territorial compétent, les conditions de mise en place des cycles de travail",
     "La mise en place des cycles de travail relève de l'organe délibérant après avis du comité social territorial compétent."),
)


def regulatory_source(spec, raw, *, expected_digest=None):
    """Only dated, identity-matched public PISTE results with an actual status."""
    from app.evidence_text import normalize_evidence_text
    from app.legal_assurance import assess_temporal_applicability

    identifier, number, kind, anchor, _ = spec
    if raw.get("source_id") != identifier or raw.get("source_type") != kind:
        raise ValueError("regulatory identity mismatch")
    if kind == "LEGIFRANCE_API" and raw.get("article") != number:
        raise ValueError("article number mismatch")
    if kind == "LEGIFRANCE_LODA" and raw.get("official_number") != number:
        raise ValueError("instrument number mismatch")
    provenance = raw.get("raw_version_payload") or {}
    if (provenance.get("requested_date") != REGULATORY_DATE.isoformat()
            or provenance.get("matching_consulted_id") != identifier
            or provenance.get("api_method") != ("/consult/getArticle" if kind == "LEGIFRANCE_API" else "/consult/legiPart")):
        raise ValueError("dated consultation mismatch")
    if raw.get("applicability_verified_for_date") is not True and raw.get("version_status") != "IN_FORCE":
        raise ValueError("independent version status unverified")
    full = raw.get("full_text") or raw.get("text")
    if not isinstance(full, str) or not full:
        raise ValueError("source text missing")
    digest = hashlib.sha256(full.encode("utf-8")).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("frozen source digest mismatch")
    if normalize_evidence_text(anchor).casefold() not in normalize_evidence_text(full).casefold():
        raise ValueError("expected legal passage absent")
    # Use the actual complete text, not an assistant-written reconstruction.
    # Scope is an explicit oracle input confined to this fixed FPT pilot.
    source = {
        "source_id": identifier + "_V" + REGULATORY_DATE.strftime("%Y%m%d"),
        "official_source_id": identifier, "official_source": True,
        "source_type": kind, "document_kind": "CODE" if kind == "LEGIFRANCE_API" else "DECREE",
        "title": raw.get("title"), "article": raw.get("article"),
        "official_number": raw.get("official_number"),
        "source_status": raw.get("source_status"),
        "source_version_id": identifier, "content_kind": "FULL_TEXT",
        "text": full, "full_text": full, "excerpt": full,
        "public_service_scope": "FPT", "analysis_eligible": True,
        "claim_eligible": True, "citation_integrity": {"valid": True},
        "requested_effective_date": REGULATORY_DATE.isoformat(),
        "valid_from": raw.get("valid_from"), "valid_to": raw.get("valid_to"),
        "version_status": raw.get("version_status"),
        "applicability_verified_for_date": raw.get("applicability_verified_for_date"),
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "raw_version_payload": provenance,
        "research_axis_matches": [REGULATORY_AXES[0 if kind == "LEGIFRANCE_API" else 1]],
    }
    if assess_temporal_applicability(source).get("applicable") is not True:
        raise ValueError("dated applicability guard rejected source")
    return source, digest


def regulatory_claims(sources):
    from app.evidence_text import normalize_evidence_text

    claims = []
    for spec, source, axis in zip(REGULATORY_SPECS, sources, REGULATORY_AXES):
        # Recover an exact span from the actual source's normalized text,
        # preserving capitalization and all legal terms. For the decree,
        # include the actor before the anchor so competence can be checked.
        full = normalize_evidence_text(source["full_text"])
        anchor = normalize_evidence_text(spec[3])
        start = full.casefold().find(anchor.casefold())
        if start < 0:
            raise ValueError("literal anchor missing")
        end = start + len(anchor)
        if spec[2] == "LEGIFRANCE_LODA":
            actor = full.rfind("L'organe délibérant", max(0, start - 150), start)
            if actor < 0:
                raise ValueError("decree actor not found")
            start = actor
        claims.append({"text": spec[4], "source_id": source["source_id"],
                       "axis": axis, "quote": full[start:end]})
    return claims


def check_regulatory_claims(payload, sources, transmitted):
    return validate_claim_evidence(payload, sources, required_axes=REGULATORY_AXES,
                                   public_service="FPT", transmitted_excerpts=transmitted)


def compare_ellipsis_candidates(parsed, sources, transmitted):
    """Paired evidence validation, using actual transmitted excerpts only."""
    from copy import deepcopy
    from app.ai_provider import _ellipsis_quote_candidate

    baseline = check_regulatory_claims(parsed, sources, transmitted)
    candidate = deepcopy(parsed)
    repaired = []
    if not isinstance(candidate, dict) or not isinstance(candidate.get("claims"), list):
        return baseline, baseline, repaired
    rejected = set(baseline["invalid_claims"])
    for index, claim in enumerate(candidate["claims"]):
        if not isinstance(claim, dict) or f"claim_{index}:quote_not_in_transmitted_excerpt" not in rejected:
            continue
        excerpt = transmitted.get(claim.get("source_id"))
        quote = _ellipsis_quote_candidate(claim.get("quote"), excerpt)
        if quote is not None:
            claim["quote"] = quote
            repaired.append(index)
    checked = check_regulatory_claims(candidate, sources, transmitted)
    # A comparison may not sacrifice an independently validated claim.
    old = {c["claim_index"]: c for c in baseline["claims"]}
    new = {c["claim_index"]: c for c in checked["claims"]}
    if any(new.get(index) != claim for index, claim in old.items()):
        raise RuntimeError("paired replay changed an accepted claim")
    return baseline, checked, repaired


async def run_regulatory(*, live, frozen=None, test_ellipsis=False):
    from app.legifrance import connector
    from app.evidence_text import build_legal_evidence_text

    snapshots, sources = [], []
    if frozen is not None:
        previous = json.loads(frozen.read_text(encoding="utf-8"))
        if previous.get("pilot") != "FPT_CST_MULTISOURCE_V1" or previous.get("reference_date") != REGULATORY_DATE.isoformat():
            raise ValueError("wrong frozen pilot")
        snapshots = previous["public_source_snapshots"]
        if len(snapshots) != len(REGULATORY_SPECS):
            raise ValueError("incomplete frozen source set")
        for spec, snapshot in zip(REGULATORY_SPECS, snapshots):
            source, _ = regulatory_source(spec, snapshot["record"], expected_digest=snapshot["sha256"])
            sources.append(source)
    else:
        async with connector.connection_pool():
            code = await connector.search_code_articles("article R253-7", REGULATORY_DATE)
            loda = await connector.search_regulatory_texts("décret 2001-623 article 4", REGULATORY_DATE, limit=3)
        for spec, rows in zip(REGULATORY_SPECS, (code, loda)):
            matching = [row for row in rows if row.get("source_id") == spec[0]]
            if len(matching) != 1:
                raise ValueError("fixed public source missing or ambiguous: " + spec[0])
            source, digest = regulatory_source(spec, matching[0])
            sources.append(source)
            snapshots.append({"record": matching[0], "sha256": digest})
    fixed_claims = regulatory_claims(sources)
    fixed = check_regulatory_claims(
        {"claims": fixed_claims, "uncovered_axes": []}, sources,
        {s["source_id"]: build_legal_evidence_text(s["full_text"], s["excerpt"]) for s in sources},
    )
    report = {
        "pilot": "FPT_CST_MULTISOURCE_V1", "reference_date": REGULATORY_DATE.isoformat(),
        "legal_review_status": "PENDING", "question": REGULATORY_QUESTION,
        "axes": REGULATORY_AXES, "public_source_snapshots": snapshots,
        "fixed_claim_validation": fixed, "trials": [],
        "provider_model": settings.ai_model if live else None,
    }
    if not live:
        return report
    # Fixed positive controls test the checker without relying on generation.
    # Generated controls test synthesis and then independently replay its claims.
    for stage in ("FIXED_VERIFIER", "SYNTHESIS"):
        for trial in range(1, 4):
            started = time.monotonic()
            trace = {"stage": stage, "trial": trial, "status": "NOT_RUN"}
            try:
                if stage == "FIXED_VERIFIER":
                    checked = fixed
                else:
                    generated = await asyncio.wait_for(analyze_question(
                        question=REGULATORY_QUESTION, employer="NATIONAL",
                        facts_date=REGULATORY_DATE.isoformat(), sources=sources,
                        require_claim_evidence=True, generation_budget_seconds=30.0,
                        legal_context={"versant_fonction_publique": "FPT",
                                       "axes_recherche_documentaire": REGULATORY_AXES},
                    ), timeout=30)
                    if generated is None or generated.transmitted_excerpts is None:
                        trace["status"] = "NO_PROVIDER_OR_TRANSMISSION_TRACE"
                        report["trials"].append(trace)
                        continue
                    parsed = parse_generated_claims(generated.content, generated.research_axis_labels)
                    trace["generated"] = parsed
                    trace["model"] = generated.reported_model or generated.model
                    checked = check_regulatory_claims(parsed, sources, generated.transmitted_excerpts)
                    # These are fixed public texts only. Preserve the actual wire
                    # excerpts for reproducibility, not a reconstruction.
                    trace["transmitted_excerpts"] = generated.transmitted_excerpts
                    if test_ellipsis:
                        _, candidate, repaired = compare_ellipsis_candidates(
                            parsed, sources, generated.transmitted_excerpts,
                        )
                        trace["ellipsis_candidate"] = {"attempted_indices": repaired,
                                                       "evidence_validation": candidate}
                trace["evidence_validation"] = checked
                if checked["claims"]:
                    verdict = await asyncio.wait_for(verify_claim_entailment(
                        question=REGULATORY_QUESTION, claims=checked["claims"], sources=sources,
                        public_service="FPT",
                    ), timeout=20)
                    trace["verdict"] = verdict
                if "ellipsis_candidate" in trace:
                    candidate = trace["ellipsis_candidate"]
                    if candidate["attempted_indices"] and candidate["evidence_validation"]["claims"]:
                        candidate["verdict"] = await asyncio.wait_for(verify_claim_entailment(
                            question=REGULATORY_QUESTION,
                            claims=candidate["evidence_validation"]["claims"],
                            sources=sources, public_service="FPT",
                        ), timeout=20)
                    else:
                        candidate["status"] = "NO_REPAIR_CANDIDATE"
                trace["status"] = "RETURNED" if checked["claims"] else "NO_VALIDATED_CLAIMS"
            except (AIProviderUnavailable, AIAnalysisRefusedNoSources, asyncio.TimeoutError) as exc:
                trace["status"] = type(exc).__name__
            trace["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            report["trials"].append(trace)
    return report



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Explicitly allow actual provider operations")
    parser.add_argument("--regulatory", action="store_true", help="Run the fixed two-text FPT pilot")
    parser.add_argument("--frozen", type=Path, help="Reuse a previous regulatory report's public sources")
    parser.add_argument("--test-ellipsis", action="store_true", help="Compare candidate quote repair on the same live outputs")
    args = parser.parse_args()
    if args.test_ellipsis and not (args.regulatory and args.live):
        parser.error("--test-ellipsis requires --regulatory --live")
    if args.frozen and not args.regulatory:
        parser.error("--frozen requires --regulatory")
    report = asyncio.run(run_regulatory(live=args.live, frozen=args.frozen, test_ellipsis=args.test_ellipsis)
                         if args.regulatory else run(live=args.live))
    # Do not log full court texts or provider prompts. Store only the bounded traces.
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, default=str)
        handle.write("\n")
    if args.regulatory:
        print(json.dumps({
            "pilot": report["pilot"],
            "fixed_claims": len(report["fixed_claim_validation"]["claims"]),
            "fixed_rejections": report["fixed_claim_validation"]["invalid_claims"],
            "trials": [{"stage": t["stage"], "trial": t["trial"], "status": t["status"],
                        "accepted": len(t.get("evidence_validation", {}).get("claims", [])),
                        "supported": len(t.get("verdict", {}).get("supported_claim_indices", [])),
                        "rejections": t.get("verdict", {}).get("invalid", []),
                        "candidate_repaired": t.get("ellipsis_candidate", {}).get("attempted_indices", []),
                        "candidate_accepted": len(t.get("ellipsis_candidate", {}).get("evidence_validation", {}).get("claims", [])),
                        "candidate_supported": len(t.get("ellipsis_candidate", {}).get("verdict", {}).get("supported_claim_indices", []))}
                       for t in report["trials"]],
        }, ensure_ascii=False))
    else:
        print(json.dumps({"cases": len(report["cases"]), "live": args.live,
                          "stored": [c["stored"] for c in report["cases"]],
                          "oracle": [c["oracle_scope"] for c in report["cases"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
