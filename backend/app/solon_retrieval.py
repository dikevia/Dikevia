"""Opt-in staging retrieval over the separate, pinned Solon Base pilot index.

The normal Juris pipeline does not import this module. No inference provider,
private corpus, document text return, or runtime schema dependency is introduced.
"""
from __future__ import annotations

import math
from datetime import date

SOLON_REVISION = (
    "OrdalieTech/Solon-embeddings-base-0.1@"
    "d9cfe58bd70941b8642f2b97c5949041dc829d08:normalized-direct-v1"
)


def solon_vector_literal(values: list[float]) -> str:
    if len(values) != 768:
        raise ValueError("Solon requires 768 dimensions.")
    converted = [float(value) for value in values]
    if not all(math.isfinite(value) for value in converted):
        raise ValueError("Solon requires finite coordinates.")
    norm = math.hypot(*converted)
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Solon requires a finite nonzero vector.")
    return "[" + ",".join(f"{value / norm:.8f}" for value in converted) + "]"


async def search_solon_staging_candidates(
    conn, query_embedding: list[float], requested_date: date, limit: int = 120,
) -> list[dict]:
    """Return only public candidate identifiers; never certify legal applicability."""
    if not 1 <= limit <= 120:
        raise ValueError("Invalid pilot result limit.")
    vector = solon_vector_literal(query_embedding)
    if await conn.fetchval(
        "SELECT marker FROM public.dikevia_staging_guard"
    ) != "br-billowing-haze-bd5a1cns":
        raise RuntimeError("Solon pilot is restricted to the existing staging branch.")
    # Keep every version, permission and content hash predicate ahead of ranking.
    rows = await conn.fetch("""
        SELECT c.id AS chunk_id, v.id AS version_id, d.id AS document_id,
               d.source_key, d.source_id,
               c.embedding_solon_768 <=> $1::vector AS distance
        FROM public.legal_chunks c
        JOIN public.legal_document_versions v ON v.id=c.version_id
        JOIN public.legal_documents d ON d.id=v.document_id
        JOIN public.legal_source_registry sr ON sr.source_key=d.source_key
        WHERE c.embedding_solon_768 IS NOT NULL
          AND c.embedding_solon_revision=$2
          AND c.embedding_solon_content_sha256=encode(digest(c.content,'sha256'),'hex')
          AND c.content_kind='FULL_TEXT'
          AND coalesce(d.raw_metadata->>'private_test_only','false')!='true'
          AND sr.full_text_ingestion_allowed IS TRUE
          AND sr.verification_status='VERIFIED' AND sr.reuse_basis='OPEN_LICENSE'
          AND (
            (d.source_key='SERVICE_PUBLIC_DATA' AND d.source_type='SERVICE_PUBLIC_PART'
             AND sr.license_name='Licence Ouverte / Open Licence')
            OR (d.source_key='JUSTICE_ADMIN_OPEN_DATA' AND d.source_type='OTHER_OFFICIAL'
             AND sr.license_name='Licence Ouverte 2.0')
          )
          AND (v.valid_from IS NULL OR v.valid_from <= $3::date)
          AND (v.valid_to IS NULL OR v.valid_to >= $3::date)
        ORDER BY c.embedding_solon_768 <=> $1::vector
        LIMIT $4
    """, vector, SOLON_REVISION, requested_date, limit)
    return [dict(row) for row in rows]


def fuse_document_ranks(
    rankings: list[list[str]], weights: list[float], *, limit: int = 12,
) -> list[str]:
    """RRF on document identities; never compare cosine scores across models."""
    if len(rankings) != len(weights) or not 1 <= limit <= 120:
        raise ValueError("Invalid fusion parameters.")
    scores: dict[str, float] = {}
    for ranking, weight in zip(rankings, weights):
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError("Fusion weights must be positive and finite.")
        seen = set()
        for identifier in ranking:
            if not isinstance(identifier, str) or not identifier:
                raise ValueError("Missing document identity.")
            if identifier in seen:
                continue
            seen.add(identifier)
            scores[identifier] = scores.get(identifier, 0.0) + weight / (60 + len(seen))
    return sorted(scores, key=lambda identifier: (-scores[identifier], identifier))[:limit]
