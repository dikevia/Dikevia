#!/usr/bin/env python3
"""Stage-only metadata discovery for the already imported CGFP snapshot."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter

from app.legal_reference_graph import cgfp_snapshot_citation_keys
from backfill_legal_version_citations import assert_identity, normalize_row, validate_ingest_dsn

SNAPSHOT = "4752c5a89453b53784bd074d427dfca9253b161369eb960f0082757dbd12d113"
MAX_VERSIONS = 5000
BATCH = 100

SELECT_VERSIONS = """
    SELECT v.id AS version_id, d.source_id, d.source_type, d.source_key,
           d.raw_metadata, v.raw_payload, v.full_text, v.text_sha256
    FROM legal_document_versions v
    JOIN legal_documents d ON d.id=v.document_id
    JOIN legal_source_registry sr ON sr.source_key=d.source_key
    WHERE ($1::uuid IS NULL OR v.id > $1)
      AND d.source_type='CGFP_SNAPSHOT' AND d.source_key='CGFP_SNAPSHOT'
      AND sr.metadata_ingestion_allowed
      AND d.raw_metadata->>'snapshot_sha256'=$2
      AND d.raw_metadata->>'owner_trust_status'='TRUSTED_BY_PROJECT_OWNER'
      AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
      AND coalesce(v.raw_payload->>'private_test_only','false')='false'
    ORDER BY v.id LIMIT $3
"""

async def backfill_snapshot(conn, *, apply=False):
    await assert_identity(conn)
    if apply and not await conn.fetchval("""
        SELECT EXISTS (SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='legal_version_citations'
        AND policyname='legal_version_citations_cgfp_ingest')
    """):
        raise RuntimeError("Migration 041 required before snapshot discovery writes.")
    targets = await conn.fetch("""
        SELECT DISTINCT raw_metadata->>'article' AS article
        FROM legal_documents
        WHERE source_type='CGFP_SNAPSHOT' AND source_key='CGFP_SNAPSHOT'
          AND raw_metadata->>'snapshot_sha256'=$1
          AND coalesce(raw_metadata->>'private_test_only','false')='false'
    """, SNAPSHOT)
    articles = {row["article"] for row in targets}
    counts = Counter()
    cursor = None
    while counts["versions_examined"] < MAX_VERSIONS:
        async with conn.transaction(readonly=not apply, isolation="repeatable_read"):
            rows = await conn.fetch(SELECT_VERSIONS, cursor, SNAPSHOT, BATCH)
            if not rows:
                return dict(counts)
            for row in rows:
                cursor = row["version_id"]
                counts["versions_examined"] += 1
                record = normalize_row(row)
                if record is None:
                    counts["invalid_metadata"] += 1
                    continue
                keys = cgfp_snapshot_citation_keys(record)
                accepted = [(kind, key) for kind, key in keys if key in articles]
                counts["unresolved_targets"] += len(keys) - len(accepted)
                counts["candidate_edges"] += len(accepted)
                counts["versions_with_edges"] += int(bool(accepted))
                if apply:
                    for kind, key in accepted:
                        status = await conn.execute("""
                            INSERT INTO legal_version_citations
                            (origin_version_id,origin_text_sha256,target_kind,target_key)
                            VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING
                        """, cursor, str(record["text_sha256"]).strip(), kind, key)
                        counts["inserted_edges"] += int(status == "INSERT 0 1")
    raise RuntimeError("Snapshot version cap reached; inspect before continuing.")

async def run(apply):
    import asyncpg

    dsn = os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL", "")
    validate_ingest_dsn(dsn)
    conn = await asyncpg.connect(dsn, command_timeout=30)
    try:
        result = await backfill_snapshot(conn, apply=apply)
        print(json.dumps({"mode": "APPLY" if apply else "DRY_RUN", **result}))
    finally:
        await conn.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(run(parser.parse_args().apply))
