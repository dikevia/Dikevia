#!/usr/bin/env python3
"""Bounded staging-only version citation backfill; dry-run unless --apply.

Run with PYTHONPATH=backend and the existing dedicated ingestion DSN.
No documents, chunks, embeddings or source permissions are modified.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import os
import uuid

from import_cgfp_to_legal_corpus import validate_ingest_dsn
from app.legal_reference_graph import version_citation_keys

STAGING_MARKER = "br-billowing-haze-bd5a1cns"
BATCH = 25
MAX_LIMIT = 1000

SELECT_VERSIONS = """
    SELECT v.id AS version_id, d.source_id, d.source_type, d.source_key,
           d.raw_metadata, v.raw_payload, v.full_text, v.text_sha256,
           sr.verification_status AS source_registry_status,
           sr.full_text_ingestion_allowed AS source_full_text_ingestion_allowed
    FROM legal_document_versions v
    JOIN legal_documents d ON d.id=v.document_id
    JOIN legal_source_registry sr ON sr.source_key=d.source_key
    WHERE ($1::uuid IS NULL OR v.id > $1)
      AND v.full_text <> '' AND v.text_sha256 IS NOT NULL
      AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
      AND coalesce(v.raw_payload->>'private_test_only','false')='false'
      AND sr.full_text_ingestion_allowed
      AND (sr.verification_status='VERIFIED' OR
           (sr.verification_status='CONDITIONAL' AND d.source_type='INSTITUTIONAL_GUIDANCE'))
      AND (d.source_type <> 'INSTITUTIONAL_GUIDANCE' OR
           (d.raw_metadata->>'source_registry_status' IN ('REUSE_APPROVED','APPROVED')
            AND d.raw_metadata->>'reuse_status' IN ('REUSE_APPROVED','APPROVED')))
      AND EXISTS (
          SELECT 1 FROM legal_chunks c WHERE c.version_id=v.id AND c.content_kind='FULL_TEXT'
      )
    ORDER BY v.id
    LIMIT $2
"""
INSERT_EDGE = """
    INSERT INTO legal_version_citations(origin_version_id,origin_text_sha256,target_kind,target_key)
    VALUES($1,$2,$3,$4)
    ON CONFLICT DO NOTHING
"""


def normalize_row(row):
    record = dict(row)
    for name in ("raw_metadata", "raw_payload"):
        value = record.get(name)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return None
        if not isinstance(value, dict):
            return None
        record[name] = value
    return record


async def assert_identity(conn):
    role = await conn.fetchrow("""
        SELECT current_user AS name, rolsuper, rolbypassrls
        FROM pg_roles WHERE rolname=current_user
    """)
    marker = await conn.fetchval(
        "SELECT marker FROM public.dikevia_staging_guard WHERE marker=$1",
        STAGING_MARKER,
    )
    if (not role or role["name"] != "cfdt_juris_ingest" or role["rolsuper"]
            or role["rolbypassrls"] or marker != STAGING_MARKER):
        raise RuntimeError("Dedicated non-admin staging ingestion role required.")


async def backfill(conn, *, limit, after=None, apply=False):
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit must be between 1 and 1000")
    await assert_identity(conn)
    if apply and not await conn.fetchval(
        "SELECT to_regclass('public.legal_version_citations') IS NOT NULL"
    ):
        raise RuntimeError("Migration 040 must be applied through the controlled migration process.")
    counts = Counter()
    by_collection = Counter()
    cursor = after
    exhausted = False
    while counts["versions_examined"] < limit:
        size = min(BATCH, limit - counts["versions_examined"])
        # Each batch has a stable snapshot; RLS checks the stored hash again
        # on insert. Any failed batch rolls back and may be retried safely.
        async with conn.transaction(readonly=not apply, isolation="repeatable_read"):
            rows = await conn.fetch(SELECT_VERSIONS, cursor, size)
            if not rows:
                exhausted = True
                break
            for row in rows:
                cursor = row["version_id"]
                counts["versions_examined"] += 1
                record = normalize_row(row)
                if record is None:
                    counts["invalid_metadata"] += 1
                    continue
                keys = version_citation_keys(record)
                if len(record.get("full_text") or "") > 200000 or len(keys) >= 128:
                    counts["versions_with_extraction_cap"] += 1
                if not keys:
                    counts["versions_without_edges"] += 1
                    continue
                counts["versions_with_edges"] += 1
                counts["candidate_edges"] += len(keys)
                by_collection[str(record.get("source_key") or "UNKNOWN")] += len(keys)
                if apply:
                    for kind, key in keys:
                        status = await conn.execute(
                            INSERT_EDGE, cursor, str(record["text_sha256"]).strip(), kind, key
                        )
                        counts["inserted_edges"] += int(status == "INSERT 0 1")
            if len(rows) < size:
                exhausted = True
                break
    return {
        "mode": "APPLY" if apply else "DRY_RUN",
        "counts": dict(counts),
        "candidate_edges_by_collection": dict(by_collection),
        "next_after": str(cursor) if cursor and not exhausted else None,
        "exhausted": exhausted,
    }


async def run(args):
    import asyncpg

    dsn = os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL", "")
    validate_ingest_dsn(dsn)
    conn = await asyncpg.connect(dsn, command_timeout=30)
    try:
        summary = await backfill(conn, limit=args.limit, after=args.after, apply=args.apply)
        print(json.dumps(summary, ensure_ascii=False))
    finally:
        await conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100, choices=range(1, MAX_LIMIT + 1), metavar="1..1000")
    parser.add_argument("--after", type=uuid.UUID)
    parser.add_argument("--apply", action="store_true", help="Explicit staging-only write; migration 040 required")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
