#!/usr/bin/env python3
"""Read-only, bounded segment-vector ablation; no new DB table or stored text.

Compare the stored mean vector with individual segments and title-prefixed
segments on exactly the same public normative chunk sample. Run only on staging.
The sample is not a measurement of full-corpus recall.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import time
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from generate_legal_embeddings import DIMENSIONS, MODEL_NAME, SEGMENT_CHARS, SEGMENT_OVERLAP, assert_staging_database
from audit_staging_vector_retrieval import _query_vector, load_evaluation_cases, load_judgments, score_rankings


def segment_positions(text: str) -> list[tuple[int, int]]:
    """0-based, half-open character offsets in the original (not normalized) chunk."""
    positions = []
    start = 0
    while start < len(text):
        end = min(len(text), start + SEGMENT_CHARS)
        if end < len(text):
            boundary = max(text.rfind("\n", start + SEGMENT_CHARS // 2, end),
                           text.rfind(". ", start + SEGMENT_CHARS // 2, end))
            if boundary > start:
                end = boundary + 1
        if text[start:end].strip():
            positions.append((start, end))
        if end >= len(text):
            break
        start = max(start + 1, end - SEGMENT_OVERLAP)
    return positions


def normalized_text(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def unit(vector) -> list[float]:
    values = [float(value) for value in vector]
    if len(values) != DIMENSIONS or not all(math.isfinite(value) for value in values):
        raise ValueError("Invalid vector.")
    norm = math.sqrt(sum(value * value for value in values))
    if not norm:
        raise ValueError("Zero vector.")
    return [value / norm for value in values]


def top_hits(query: list[float], candidates: list[tuple], top_k: int) -> list[dict]:
    """Max score per unique source; segment count cannot consume multiple result slots."""
    scores = {}
    for identity, vector in candidates:
        score = sum(a * b for a, b in zip(query, vector))
        scores[identity] = max(score, scores.get(identity, -math.inf))
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:top_k]
    return [{"source_type": identity[0], "source_id": identity[1], "cosine_similarity": round(score, 6)}
            for identity, score in ranked]


SAMPLE_SQL = """
WITH eligible AS (
    SELECT c.id, c.content, c.embedding_384::text AS vector, d.source_id,
           d.source_type, d.title, v.text_sha256, d.document_kind,
           row_number() OVER (PARTITION BY d.document_kind ORDER BY d.source_id,c.ordinal,c.id) AS family_rank
    FROM legal_chunks c JOIN legal_document_versions v ON v.id=c.version_id
    JOIN legal_documents d ON d.id=v.document_id
    JOIN legal_source_registry sr ON sr.source_key=d.source_key
    WHERE c.content_kind='FULL_TEXT'
      AND d.source_type IN ('LEGIFRANCE_LEGI','LEGIFRANCE_LODA')
      AND d.document_kind IN ('CODE','DECREE')
      AND d.source_status IN ('OFFICIAL_TEXT_RETRIEVED','OFFICIAL_TEXT_ID_VERIFIED','OFFICIAL_XML_IMPORTED','MANUALLY_VERIFIED')
      AND sr.verification_status='VERIFIED' AND sr.full_text_ingestion_allowed
      AND coalesce(d.raw_metadata->>'private_test_only','false')='false'
      AND coalesce(v.raw_payload->>'private_test_only','false')='false'
      AND v.version_status='IN_FORCE'
      AND (v.valid_from IS NULL OR v.valid_from <= $1)
      AND (v.valid_to IS NULL OR v.valid_to >= $1)
      AND c.embedding_384 IS NOT NULL AND c.embedding_384_model=$2 AND c.embedding_384_dimensions=$3
      AND strpos(v.full_text,c.content)>0
      AND encode(sha256(convert_to(v.full_text,'UTF8')),'hex')=trim(v.text_sha256)
)
SELECT *, count(*) OVER () AS eligible_population_chunks
FROM eligible ORDER BY family_rank,document_kind,source_id,id LIMIT $4
"""


async def audit(args) -> dict:
    import asyncpg

    url = os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL", "")
    if not url or urlparse(url).username != "cfdt_juris_ingest":
        raise RuntimeError("Dedicated ingestion role required.")
    conn = await asyncpg.connect(url, command_timeout=60)
    try:
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            if await conn.fetchval("SELECT current_user") != "cfdt_juris_ingest":
                raise RuntimeError("Unexpected role.")
            await assert_staging_database(conn)
            await conn.execute("SET LOCAL app.private_cig_corpus = 'off'")
            rows = await conn.fetch(SAMPLE_SQL, args.as_of, MODEL_NAME, DIMENSIONS, args.max_chunks)
    finally:
        await conn.close()
    if not rows:
        raise RuntimeError("No eligible public normative chunks.")
    positions = [segment_positions(row["content"]) for row in rows]
    sample_ids = {(row["source_type"], row["source_id"]) for row in rows}
    digest = hashlib.sha256()
    for row in rows:
        digest.update((str(row["id"]) + ":" + hashlib.sha256(row["content"].encode()).hexdigest() + "\n").encode())
    report = {
        "status": "DRY_RUN" if not args.run else "COMPARISON",
        "as_of": args.as_of.isoformat(), "model": MODEL_NAME, "database_writes": 0,
        "sample_sha256": digest.hexdigest(), "sample_chunks": len(rows),
        "eligible_population_chunks": int(rows[0]["eligible_population_chunks"]),
        "eligible_population_complete": len(rows) == int(rows[0]["eligible_population_chunks"]),
        "sample_sources": len(sample_ids), "segments": sum(map(len, positions)),
        "raw_vector_payload_bytes": sum(map(len, positions)) * DIMENSIONS * 4,
        "scope": "Public CODE/DECREE sample only; excludes private records and does not establish legal applicability.",
        "results": [], "relevance_metrics": None,
    }
    if not args.run:
        return report
    from fastembed import TextEmbedding

    model = TextEmbedding(model_name=MODEL_NAME)
    mean_candidates, segment_candidates, titled_candidates = [], [], []
    for row, offsets in zip(rows, positions):
        identity = (row["source_type"], row["source_id"])
        mean_candidates.append((identity, unit(json.loads(row["vector"]))))
        texts = [normalized_text(row["content"][start:end]) for start, end in offsets]
        segment_candidates.extend((identity, unit(v)) for v in model.embed(texts))
        titled_candidates.extend((identity, unit(v)) for v in model.embed(
            [normalized_text(row["title"]) + " — " + text for text in texts]))
    cases = load_evaluation_cases(pilot=True)
    judgments = load_judgments(args.judgments, {case["id"] for case in cases}, args.as_of) if args.judgments else {}
    sample_judgments = {key: values & sample_ids for key, values in judgments.items() if values & sample_ids}
    report["judged_queries"] = len(judgments)
    report["judged_queries_with_sample_references"] = len(sample_judgments)
    report["expected_reference_sample_coverage"] = {
        key: {"included": len(values & sample_ids), "expected": len(values)} for key, values in judgments.items()
    }
    for case in cases:
        query = _query_vector(model, case["question"])
        for method, candidates in (("stored_mean", mean_candidates), ("segment_max", segment_candidates),
                                   ("title_segment_max", titled_candidates)):
            start = time.perf_counter()
            hits = top_hits(query, candidates, args.top_k)
            report["results"].append({"case_id": case["id"], "method": method,
                                      "retrieval_elapsed_ms": round((time.perf_counter() - start) * 1000),
                                      "top_hits": hits})
    report["relevance_metrics"] = score_rankings(report["results"], sample_judgments, args.top_k)
    # Full expected-reference denominator: distinguish sample quality from coverage.
    report["end_to_end_reference_metrics_within_scope"] = score_rankings(report["results"], judgments, args.top_k)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--max-chunks", type=int, default=100, choices=range(1, 601), metavar="1..600")
    parser.add_argument("--top-k", type=int, default=5, choices=range(1, 21), metavar="1..20")
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--run", action="store_true", help="Run local models; default is read-only storage estimate.")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(audit(args)), ensure_ascii=False, indent=2))
