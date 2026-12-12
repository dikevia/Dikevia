"""Recherche tenant-scoped dans les documents locaux validés.

Les documents locaux sont des pièces propres à une organisation. Ils ne sont
jamais mélangés au corpus national et ne sont transmis à l'IA que si leur
extraction, leur intégrité, leur validation humaine et leur période d'effet
sont toutes contrôlées.
"""
from __future__ import annotations

from datetime import date
import re
from typing import Any

from .config import settings


def local_document_temporal_status(
    effective_from: date | str | None,
    effective_to: date | str | None,
    validation_status: str,
    requested_date: date,
) -> str:
    def as_date(value: date | str | None) -> date | None:
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value)[:10]) if value else None
        except (TypeError, ValueError):
            return None

    start, end = as_date(effective_from), as_date(effective_to)
    if start is None:
        return "TEMPORAL_SCOPE_INCOMPLETE"
    if requested_date < start or (end is not None and requested_date > end):
        return "NOT_APPLICABLE_ON_REQUESTED_DATE"
    if validation_status in {"VERIFIED_APPLICABLE", "VERIFIED_HISTORICAL"}:
        return "VERIFIED_APPLICABLE"
    return "LOCAL_VALIDATION_INCOMPLETE"


async def resolve_selected_collectivity(conn: Any, organization_id: str, employer: str):
    """Resolve an explicitly selected name/code only in the authenticated tenant."""
    selected = str(employer or "").strip()
    if not selected or selected.upper() == "NATIONAL":
        return None
    rows = await conn.fetch(
        """SELECT id FROM collectivities
           WHERE organization_id=$1::uuid
             AND (lower(name)=lower($2) OR upper(code)=upper($2))
           LIMIT 2""",
        organization_id, selected,
    )
    # Ambiguity must never silently select another employer.
    return rows[0]["id"] if len(rows) == 1 else None


# Both static queries retain the original tenant, collectivity, version, scan and hash predicates.
_LOCAL_SEARCH_SQL = """SELECT d.id, d.title, d.document_type, d.official_number, d.official_url,
               d.adopted_at, d.published_at, d.effective_from, d.effective_to,
               d.validation_status, d.sha256, d.scan_status,
               approval.founder_approved_text,
               dt.sha256 AS extracted_sha256, dt.extraction_status,
               c.name AS collectivity_name, c.code AS collectivity_code,
               ts_rank(dt.search_vector, plainto_tsquery('french', $2)) AS relevance,
               ts_headline('french', dt.extracted_text, plainto_tsquery('french', $2),
                 'MaxWords=45,MinWords=12,ShortWord=2,HighlightAll=false') AS excerpt
        FROM document_text dt
        JOIN documents d
          ON d.organization_id=dt.organization_id
         AND d.id=dt.document_id
         AND d.sha256=dt.sha256
        JOIN document_versions dv
          ON dv.organization_id=dt.organization_id
         AND dv.document_id=dt.document_id
         AND dv.version_number=dt.version_number
         AND dv.sha256=dt.sha256
        JOIN collectivities c
          ON c.organization_id=d.organization_id
         AND c.id=d.collectivity_id
        CROSS JOIN LATERAL (
            SELECT COALESCE((
                d.document_type='LOCAL_REFERENCE'
                AND d.scan_status='NOT_SCANNED' AND dv.scan_status='NOT_SCANNED'
                AND c.code='VILLE_SAINT_ETIENNE'
                AND d.scan_engine=dv.scan_engine
                AND d.scan_engine=(
                'TRUSTED_SOURCE_IMPORT:SAINT_ETIENNE_ARCHIVE:FOUNDER_TEXT_V1:'
                || btrim(d.sha256) || ':' || encode(digest(dt.extracted_text, 'sha256'), 'hex')
                )
                AND d.validation_status NOT IN ('REPEALED','REPLACED','INCOMPLETE')
            ), false) AS founder_approved_text
        ) approval
        WHERE dt.organization_id=$1::uuid
          AND dt.search_vector @@ plainto_tsquery('french', $2)
          AND dt.extraction_status='EXTRACTED'
          AND (
            (d.scan_status='CLEAN' AND dv.scan_status='CLEAN')
            OR ($4::boolean AND d.scan_status='NOT_SCANNED'
                AND dv.scan_status='NOT_SCANNED'
                AND d.validation_note LIKE 'TRUSTED_SOURCE_UNSCANNED:%')
            OR approval.founder_approved_text
          )
          AND c.id=$5::uuid
        ORDER BY relevance DESC, d.published_at DESC NULLS LAST
        LIMIT $3"""
# Static SQL only; the parity test guards the shared predicates against drift.
_LOCAL_BATCH_SQL = """WITH axes AS (SELECT ordinality, query FROM unnest($2::text[]) WITH ORDINALITY AS input(query, ordinality))
SELECT hit.* FROM axes CROSS JOIN LATERAL (
SELECT d.id, d.title, d.document_type, d.official_number, d.official_url,
               d.adopted_at, d.published_at, d.effective_from, d.effective_to,
               d.validation_status, d.sha256, d.scan_status,
               approval.founder_approved_text,
               dt.sha256 AS extracted_sha256, dt.extraction_status,
               c.name AS collectivity_name, c.code AS collectivity_code,
               ts_rank(dt.search_vector, plainto_tsquery('french', axes.query)) AS relevance,
               ts_headline('french', dt.extracted_text, plainto_tsquery('french', axes.query),
                 'MaxWords=45,MinWords=12,ShortWord=2,HighlightAll=false') AS excerpt
        FROM document_text dt
        JOIN documents d
          ON d.organization_id=dt.organization_id
         AND d.id=dt.document_id
         AND d.sha256=dt.sha256
        JOIN document_versions dv
          ON dv.organization_id=dt.organization_id
         AND dv.document_id=dt.document_id
         AND dv.version_number=dt.version_number
         AND dv.sha256=dt.sha256
        JOIN collectivities c
          ON c.organization_id=d.organization_id
         AND c.id=d.collectivity_id
        CROSS JOIN LATERAL (
            SELECT COALESCE((
                d.document_type='LOCAL_REFERENCE'
                AND d.scan_status='NOT_SCANNED' AND dv.scan_status='NOT_SCANNED'
                AND c.code='VILLE_SAINT_ETIENNE'
                AND d.scan_engine=dv.scan_engine
                AND d.scan_engine=(
                'TRUSTED_SOURCE_IMPORT:SAINT_ETIENNE_ARCHIVE:FOUNDER_TEXT_V1:'
                || btrim(d.sha256) || ':' || encode(digest(dt.extracted_text, 'sha256'), 'hex')
                )
                AND d.validation_status NOT IN ('REPEALED','REPLACED','INCOMPLETE')
            ), false) AS founder_approved_text
        ) approval
        WHERE dt.organization_id=$1::uuid
          AND dt.search_vector @@ plainto_tsquery('french', axes.query)
          AND dt.extraction_status='EXTRACTED'
          AND (
            (d.scan_status='CLEAN' AND dv.scan_status='CLEAN')
            OR ($4::boolean AND d.scan_status='NOT_SCANNED'
                AND dv.scan_status='NOT_SCANNED'
                AND d.validation_note LIKE 'TRUSTED_SOURCE_UNSCANNED:%')
            OR approval.founder_approved_text
          )
          AND c.id=$5::uuid
        ORDER BY relevance DESC, d.published_at DESC NULLS LAST
        LIMIT $3
) hit ORDER BY axes.ordinality, hit.relevance DESC, hit.published_at DESC NULLS LAST"""


async def search_local_documents(
    conn: Any,
    organization_id: str,
    employer: str,
    query: str,
    effective_date: date,
    limit: int = 5,
    collectivity_id: str | None = None,
) -> list[dict]:
    """Search scanned documents or explicitly approved, immutable archive text in one tenant collectivity."""
    if not collectivity_id:
        return []
    query = query.strip()
    if len(query) < 3:
        return []
    if len(query) > 500:
        query = query[:500]
    if not 1 <= limit <= 10:
        raise ValueError("La limite de recherche locale doit être comprise entre 1 et 10.")

    trusted_staging = bool(settings.trusted_source_documents_enabled and settings.app_env != "production")
    rows = await conn.fetch(
        _LOCAL_SEARCH_SQL,
        organization_id,
        query,
        limit,
        trusted_staging,
        collectivity_id,
    )

    return _local_document_results(rows, effective_date)


async def search_local_document_hits(
    conn: Any, organization_id: str, employer: str, queries: list[str],
    effective_date: date, limit: int = 5, collectivity_id: str | None = None,
) -> list[dict]:
    """One bounded round trip, with the original top limit applied per axis."""
    if not collectivity_id:
        return []
    terms = list(dict.fromkeys(q.strip()[:500] for q in queries if len(q.strip()) >= 3))
    if not terms:
        return []
    if len(terms) > 5:
        raise ValueError("Au maximum cinq axes de recherche locale groupée.")
    if not 1 <= limit <= 10:
        raise ValueError("La limite de recherche locale doit être comprise entre 1 et 10.")
    trusted_staging = bool(settings.trusted_source_documents_enabled and settings.app_env != "production")
    rows = await conn.fetch(
        _LOCAL_BATCH_SQL, organization_id, terms, limit, trusted_staging, collectivity_id,
    )
    return _local_document_results(rows, effective_date)


def _local_document_results(rows, effective_date: date) -> list[dict]:
    results: list[dict] = []
    for row in rows:
        effective_from = row["effective_from"]
        effective_to = row["effective_to"]
        validation_status = str(row["validation_status"] or "COLLECTED_UNVERIFIED")
        temporal_status = local_document_temporal_status(
            effective_from, effective_to, validation_status, effective_date,
        )

        hash_matches = bool(row["sha256"] and row["extracted_sha256"] and
                            str(row["sha256"]).strip() == str(row["extracted_sha256"]).strip())
        # PostgreSQL ts_headline wraps matches in <b> tags by default.
        # Strip only those presentation markers so exact evidence quotes and
        # the user-facing excerpt contain the underlying document text.
        excerpt = re.sub(r"</?b>", "", row["excerpt"] or "", flags=re.IGNORECASE)
        approved_text = row.get("founder_approved_text") is True and hash_matches
        results.append({
            "source_type": "LOCAL_DOCUMENT",
            **({
                "founder_approved_text": True,
                "reference_role": "FACTUAL_CONTEXT_ONLY",
                "claim_eligible": False,
                "analysis_eligible": False,
            } if approved_text else {}),
            "source_id": f"LOCAL-DOC:{row['id']}",
            "title": row["title"],
            "document_kind": "LOCAL_DOCUMENT",
            "local_document_type": row["document_type"],
            "official_number": row["official_number"],
            "official_url": row["official_url"],
            "signature_date": row["adopted_at"].isoformat() if row["adopted_at"] else None,
            "publication_date": row["published_at"].isoformat() if row["published_at"] else None,
            "effective_from": effective_from.isoformat() if effective_from else None,
            "effective_to": effective_to.isoformat() if effective_to else None,
            "validation_status": validation_status,
            "temporal_status": temporal_status,
            "collectivity": row["collectivity_name"],
            "collectivity_code": row["collectivity_code"],
            "source_status": "TENANT_DOCUMENT_TEXT_EXTRACTED",
            "content_kind": "FULL_TEXT",
            "excerpt": excerpt,
            "text": excerpt,
            "relevance": float(row["relevance"]),
            "citation_integrity": {
                "valid": hash_matches and row["extraction_status"] == "EXTRACTED",
                "verification_scope": (
                    "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND" if approved_text
                    else "TENANT_DOCUMENT_SHA256_AND_CLEAN_SCAN" if row["scan_status"] == "CLEAN"
                    else "TENANT_DOCUMENT_SHA256_TRUSTED_SOURCE_UNSCANNED_STAGING"
                ),
                "document_hash_matches_text_record": hash_matches,
            },
        })
    return results


async def count_pending_local_documents(
    conn: Any, organization_id: str, collectivity_id: str | None,
    queries: list[str],
) -> int:
    """Count matching unscanned local records without exposing their content.

    This is a tenant-scoped diagnostic, never a source of legal evidence.
    Infected files are excluded, and the original scan requirements are unchanged.
    """
    if not collectivity_id:
        return 0
    terms = list(dict.fromkeys(
        q.strip()[:500] for q in queries if isinstance(q, str) and len(q.strip()) >= 3
    ))[:5]
    if not terms:
        return 0
    rows = await conn.fetch(
        """
        SELECT count(DISTINCT d.id) AS pending_count
        FROM document_text dt
        JOIN documents d ON d.organization_id=dt.organization_id
          AND d.id=dt.document_id AND d.sha256=dt.sha256
        JOIN document_versions dv ON dv.organization_id=dt.organization_id
          AND dv.document_id=dt.document_id AND dv.version_number=dt.version_number
          AND dv.sha256=dt.sha256
        WHERE dt.organization_id=$1::uuid AND d.collectivity_id=$2::uuid
          AND dt.extraction_status='EXTRACTED'
          AND d.scan_status IN ('NOT_SCANNED','CLEAN')
          AND dv.scan_status IN ('NOT_SCANNED','CLEAN')
          AND (d.scan_status='NOT_SCANNED' OR dv.scan_status='NOT_SCANNED')
          AND EXISTS (
              SELECT 1 FROM unnest($3::text[]) AS q(term)
              WHERE dt.search_vector @@ plainto_tsquery('french', q.term)
          )
        """,
        organization_id, collectivity_id, terms,
    )
    return int(rows[0]["pending_count"]) if rows else 0
