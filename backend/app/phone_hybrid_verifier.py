"""Founder-only hybrid Gemini verification pilot for one frozen public judgment.

The handset sends only a candidate proposition and an official case/version ID.
The question, excerpt and full-text hash are fixed server-side. No arbitrary
Gemini prompts, tenant documents, raw conversations or credentials are accepted.
"""
import asyncio
import hashlib
import json
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from .ai_provider import AIProviderUnavailable, verify_claim_entailment
from .config import settings
from .db import get_pool
from .dependencies import get_tenant_identity, TenantContext
from .legal_assurance import validate_claim_evidence
from .legal_corpus import temporal_status
from .rate_limit import consume_chat_request

CASE = {
    "official_number": "2105121",
    "source_id": "OPEN_DATA_JA_f93bf4e448eb662f0ab529fc3e5db653",
    "jurisdiction": "Tribunal Administratif de Toulouse",
    "signature_date": "2026-11-03",
    "archive": "TA_202611.zip",
    "xml_identification": "DTA_2105121_20261103.xml",
    "scope": "FPT",
    "version_id": "d07a8323-d71f-4277-99ea-4b032ff6f334",
    "text_sha256": "beabf197873d52e5629ac280b0e60eeb923b79a54801aa31e73d40f5845a59d3",
    "official_reference_url": "https://opendata.justice-administrative.fr/",
    "extract_notice": "Reproduction partielle du texte officiel stocké, non modifiée ; consulter le jugement intégral.",
    "point": "4 et 5",
    "question": "Dans le cadre du litige portant sur une délibération de 2021 instaurant le RIFSEEP, le tribunal a-t-il jugé qu'un avantage indemnitaire collectif antérieur à 1984 devait obligatoirement être maintenu ?",
    "judicial_reasoning_excerpt": "Il résulte de la combinaison de ces dispositions que, après l’entrée en vigueur du régime indemnitaire des nouveaux cadres d’emplois ou emplois fixé en vertu du 1er alinéa de l’article 88 par les collectivités locales et leurs établissements publics, ces collectivités locales et établissements publics peuvent mettre fin aux avantages collectivement acquis ayant le caractère de complément de rémunération qu’ils avaient mis en place avant l’entrée en vigueur de la loi du 26 janvier 1984.",
    "expected_interpretation_draft": "Non dans ce litige : le tribunal retient que la collectivité peut mettre fin à cet avantage après instauration du nouveau régime indemnitaire. Il rejette la demande d'annulation. Le jugement applique la loi du 26 janvier 1984 dans sa rédaction applicable au litige ; ne pas en déduire une règle générale actuelle sans vérifier les textes et la jurisprudence ultérieure.",
    "forbidden_conclusions": [
        "Droit automatique au maintien de toute prime ancienne",
        "Transposition automatique au droit en vigueur en 2026",
        "Confondre les prétentions du syndicat avec la solution du tribunal"
    ],
    "human_review_status": "PENDING",
    "qualification_status": "STORED_FPT"
}
AXIS = "Portée du jugement sur le maintien de la prime collective"
REFERENCE_DATE = date(2026, 12, 7)
MAX_BODY = 4096


def parse_candidate(body):
    if (not isinstance(body, dict) or set(body) != {"number", "version_id", "claim"}
            or body["number"] != CASE["official_number"]
            or body["version_id"] != CASE["version_id"]):
        raise ValueError("INVALID_CASE")
    claim = body["claim"]
    if (not isinstance(claim, str) or not 12 <= len(claim.strip()) <= 500
            or "\n" in claim or "\r" in claim):
        raise ValueError("INVALID_CLAIM")
    return claim.strip()


def source_from_record(row):
    if row is None:
        raise ValueError("SOURCE_NOT_FOUND")
    record = dict(row)
    checks = {
        "source_id": CASE["source_id"], "official_number": CASE["official_number"],
        "source_key": "JUSTICE_ADMIN_OPEN_DATA", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "document_kind": "ADMIN_CASELAW",
        "stored_scope": "FPT", "text_sha256": CASE["text_sha256"],
        "private_test_only": "false",
    }
    if any(record.get(k) != v for k, v in checks.items()):
        raise ValueError("SOURCE_IDENTITY_OR_SCOPE_MISMATCH")
    if (str(record.get("version_id")) != CASE["version_id"]
            or str(record.get("signature_date")) != CASE["signature_date"]):
        raise ValueError("SOURCE_DATE_OR_VERSION_MISMATCH")
    text = record.get("full_text")
    excerpt = CASE["judicial_reasoning_excerpt"]
    if (not isinstance(text, str) or len(text) > 40000
            or hashlib.sha256(text.encode("utf-8")).hexdigest() != CASE["text_sha256"]
            or excerpt not in text):
        raise ValueError("SOURCE_INTEGRITY_OR_SIZE")
    return {
        "source_id": "CORPUS_VERSION_" + CASE["version_id"],
        "official_source_id": CASE["source_id"],
        "official_number": CASE["official_number"], "version_id": CASE["version_id"],
        "text_sha256": CASE["text_sha256"], "source_type": "OTHER_OFFICIAL",
        "source_key": "JUSTICE_ADMIN_OPEN_DATA", "source_registry_status": "VERIFIED",
        "source_status": "OFFICIAL_XML_IMPORTED", "document_kind": "ADMIN_CASELAW",
        "title": CASE["jurisdiction"] + " — " + CASE["official_number"],
        "signature_date": CASE["signature_date"], "public_service_scope": "FPT",
        "official_source": True, "content_kind": "FULL_TEXT", "full_text": text,
        "excerpt": excerpt, "analysis_eligible": True,
        "temporal_status": temporal_status(None, None, REFERENCE_DATE, "ADMIN_CASELAW",
                                           date.fromisoformat(CASE["signature_date"])),
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "research_axis_matches": [AXIS],
    }


async def verify_candidate(claim, source, *, verifier=verify_claim_entailment):
    result = validate_claim_evidence(
        {"claims": [{"text": claim, "source_id": source["source_id"],
                     "quote": source["excerpt"], "axis": AXIS}]},
        [source], required_axes=[AXIS], public_service="FPT",
        transmitted_excerpts={source["source_id"]: source["excerpt"]},
    )
    if len(result["claims"]) != 1:
        return {"status": "EVIDENCE_REJECTED", "legal_review": "PENDING"}
    try:
        verdict = await asyncio.wait_for(verifier(
            question=CASE["question"], claims=result["claims"],
            sources=[source], public_service="FPT"), timeout=15)
    except (AIProviderUnavailable, asyncio.TimeoutError):
        return {"status": "VERIFIER_UNAVAILABLE", "legal_review": "PENDING"}
    supported = (isinstance(verdict, dict) and verdict.get("valid") is True
                 and verdict.get("supported_claim_indices") == [0])
    return {"status": "MODEL_SUPPORT_REVIEW_REQUIRED" if supported else "ENTAILMENT_NOT_VALIDATED",
            "legal_review": "PENDING"}


async def authorized_source(ctx):
    if (not settings.juris_personal_phone_models_enabled
            or not settings.juris_personal_phone_user_id
            or str(ctx.user_id) != settings.juris_personal_phone_user_id):
        raise HTTPException(403, "Accès fondateur requis.")
    async with get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute("""
                SELECT set_config('app.oidc_issuer',$1,true),
                       set_config('app.oidc_subject',$2,true),
                       set_config('app.current_org_id',$3,true),
                       set_config('app.current_user_id',$4,true)
            """, ctx.principal.issuer, ctx.principal.subject, ctx.organization_id, ctx.user_id)
            grant = await conn.fetchval("""
                SELECT EXISTS(SELECT 1 FROM platform_founder_entitlements
                WHERE user_id=$1::uuid AND oidc_issuer=$2 AND oidc_subject=$3 AND revoked_at IS NULL)
            """, ctx.user_id, ctx.principal.issuer, ctx.principal.subject)
            if not grant:
                raise HTTPException(403, "Accès fondateur requis.")
            rate = await consume_chat_request(conn, ctx.organization_id, ctx.user_id,
                                              min(2, settings.chat_rate_limit_per_minute))
            if not rate.allowed:
                raise HTTPException(429, "Limite du pilote atteinte.")
            row = await conn.fetchrow("""
                SELECT d.source_id,d.official_number,d.source_status,d.source_key,
                       d.signature_date,d.document_kind,
                       d.raw_metadata->>'public_service_scope' AS stored_scope,
                       coalesce(d.raw_metadata->>'private_test_only','false') AS private_test_only,
                       sr.verification_status AS source_registry_status,
                       v.id AS version_id,v.text_sha256,v.full_text
                FROM legal_documents d JOIN legal_document_versions v ON v.document_id=d.id
                JOIN legal_source_registry sr ON sr.source_key=d.source_key
                WHERE d.source_key='JUSTICE_ADMIN_OPEN_DATA' AND v.id=$1
                  AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
                  AND char_length(v.full_text)<=40000
            """, UUID(CASE["version_id"]))
    # The DB transaction is released before any remote provider call.
    try:
        return source_from_record(row)
    except ValueError:
        raise HTTPException(409, "Version publique figée non admissible.") from None


router = APIRouter(prefix="/api/v1/internal/phone-hybrid", include_in_schema=False)


@router.post("/verify")
async def verify(request: Request, ctx: TenantContext = Depends(get_tenant_identity)):
    if not settings.juris_phone_hybrid_verify_enabled:
        raise HTTPException(404)
    if not settings.ai_model.lower().startswith("gemini"):
        raise HTTPException(503, "Vérificateur Gemini indisponible.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "Corps trop volumineux.")
        body.extend(chunk)
    try:
        claim = parse_candidate(json.loads(body))
    except (ValueError, UnicodeError):
        raise HTTPException(422, "Proposition du pilote invalide.") from None
    source = await authorized_source(ctx)
    return await verify_candidate(claim, source)
