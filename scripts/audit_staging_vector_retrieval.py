#!/usr/bin/env python3
"""Audit vector-only, lexical or hybrid corpus retrieval on read-only staging.

The report contains public source references. Relevance metrics require explicit
human judgments for source identities, independently of legal answer review.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

if __package__:
    from .generate_legal_embeddings import DIMENSIONS, MODEL_NAME, normalized_mean, split_for_embedding
else:
    from generate_legal_embeddings import DIMENSIONS, MODEL_NAME, normalized_mean, split_for_embedding

STAGING_MARKER = "br-billowing-haze-bd5a1cns"
FIXTURE_PATH = Path(__file__).resolve().parents[1] / "docs" / "quality" / "fpt_chatbot_eval_v1.json"


def load_evaluation_cases(limit: int = 100, *, pilot: bool = False) -> list[dict]:
    """Load bounded, uniquely identified questions from the reviewed eval fixture."""
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if payload.get("case_count") != 100 or not isinstance(cases, list) or len(cases) != 100:
        raise RuntimeError("The FPT evaluation fixture must contain exactly 100 cases.")
    ids = [case.get("id") for case in cases if isinstance(case, dict)]
    if len(ids) != 100 or len(set(ids)) != 100:
        raise RuntimeError("The FPT evaluation fixture contains missing or duplicate case IDs.")
    if pilot:
        pilot_manifest = json.loads(FIXTURE_PATH.with_name("fpt_pilot_15_v1.json").read_text(encoding="utf-8"))
        by_id = {case["id"]: case for case in cases}
        cases = [by_id[case_id] for case_id in pilot_manifest["case_ids"]]
    selected = cases[:limit]
    for case in selected:
        if not isinstance(case.get("question"), str) or not case["question"].strip():
            raise RuntimeError(f"Empty question in evaluation case {case.get('id')}.")
    return selected


def _query_vector(model, question: str) -> list[float]:
    segments = split_for_embedding(question)
    if not segments:
        raise ValueError("Question vide après segmentation.")
    vector = normalized_mean(model.embed(segments))
    if len(vector) != DIMENSIONS:
        raise ValueError(f"Dimension inattendue : {len(vector)}")
    norm = math.sqrt(sum(value * value for value in vector))
    if not math.isfinite(norm) or abs(norm - 1.0) > 1e-5:
        raise ValueError("Le vecteur de requête n'est pas normalisé.")
    return vector


def _source_identity(source: dict) -> tuple[str, str]:
    kind = source.get("source_type")
    identifier = source.get("source_id")
    if not isinstance(kind, str) or not kind.strip() or not isinstance(identifier, str) or not identifier.strip():
        raise ValueError("Identité documentaire invalide. Les deux champs sont obligatoires.")
    return kind, identifier


def load_judgments(path: Path, case_ids: set[str], as_of: date) -> dict[str, set[tuple[str, str]]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("status") != "HUMAN_VALIDATED":
        raise ValueError("Le fichier de jugements doit déclarer une revue humaine effectuée.")
    if payload.get("as_of") != as_of.isoformat():
        raise ValueError("La date documentaire des jugements diffère de celle de l’audit.")
    cases = payload.get("cases")
    if not isinstance(cases, dict) or not cases or set(cases) - case_ids:
        raise ValueError("Les identifiants des cas jugés doivent appartenir au jeu exécuté.")
    judgments = {}
    for case_id, sources in cases.items():
        if not isinstance(sources, list) or not sources or not all(isinstance(source, dict) for source in sources):
            raise ValueError("Chaque cas jugé doit inclure au moins une source pertinente.")
        judgments[case_id] = {_source_identity(source) for source in sources}
    return judgments


def score_rankings(
    results: list[dict], judgments: dict[str, set[tuple[str, str]]], top_k: int,
) -> dict:
    """Score binary relevance, counting repeated source identities only at first rank."""
    by_method = {}
    for method in dict.fromkeys(result["method"] for result in results):
        entries = [result for result in results if result["method"] == method]
        recalls = []
        reciprocal_ranks = []
        normalized_gains = []
        for result in entries:
            relevant = judgments.get(result["case_id"])
            if not relevant:
                continue
            hits = [_source_identity(hit) for hit in result["top_hits"][:top_k]]
            first_ranks = {}
            for rank, hit in enumerate(hits, 1):
                if hit in relevant:
                    first_ranks.setdefault(hit, rank)
            recalls.append(len(first_ranks) / len(relevant))
            reciprocal_ranks.append(1 / min(first_ranks.values()) if first_ranks else 0.0)
            gain = sum(1 / math.log2(rank + 1) for rank in first_ranks.values())
            ideal_gain = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(relevant), top_k) + 1))
            normalized_gains.append(gain / ideal_gain)
        by_method[method] = {
            "evaluated_queries": len(recalls),
            "total_queries": len(entries),
            "recall_at_k": round(sum(recalls) / len(recalls), 6) if recalls else None,
            "mrr_at_k": round(sum(reciprocal_ranks) / len(reciprocal_ranks), 6) if reciprocal_ranks else None,
            "ndcg_at_k": round(sum(normalized_gains) / len(normalized_gains), 6) if normalized_gains else None,
        }
    return by_method


def explicit_guidance_title_scope(hit: dict) -> str | None:
    """Observe exclusive Service-Public title markers, not legal applicability."""
    import re
    import unicodedata

    if hit.get("source_type") != "SERVICE_PUBLIC_PART":
        return None
    title = unicodedata.normalize("NFKD", str(hit.get("title") or "").casefold())
    title = "".join(char for char in title if not unicodedata.combining(char))
    title = re.sub(r"[^a-z0-9]+", " ", title).strip()
    markers = {
        "FPT": ("fonction publique territoriale",),
        "FPE": ("fonction publique d etat", "fonction publique de l etat"),
        "FPH": ("fonction publique hospitaliere",),
    }
    scopes = {scope for scope, phrases in markers.items()
              if any(re.search(r"\b" + phrase + r"\b", title) for phrase in phrases)}
    return next(iter(scopes)) if len(scopes) == 1 else None


def guidance_scope_metrics(results: list[dict], top_k: int, target: str = "FPT") -> dict:
    """Count explicitly different branch titles independently of relevance."""
    if target not in {"FPT", "FPE", "FPH"}:
        raise ValueError("Invalid target public-service branch.")
    report = {}
    for method in dict.fromkeys(result["method"] for result in results):
        entries = [result for result in results if result["method"] == method]
        occurrences = 0
        affected_queries = 0
        leading_conflicts = 0
        for result in entries:
            hits = result["top_hits"][:top_k]
            flags = [explicit_guidance_title_scope(hit) not in {None, target} for hit in hits]
            occurrences += sum(flags)
            affected_queries += int(any(flags))
            leading_conflicts += int(bool(flags) and flags[0])
        report[method] = {
            "target": target,
            "total_queries": len(entries),
            "different_branch_title_occurrences": occurrences,
            "queries_with_different_branch_title": affected_queries,
            "queries_with_different_branch_title_at_rank_1": leading_conflicts,
        }
    return report


def source_mix_metrics(results: list[dict], top_k: int) -> dict:
    """Describe retrieval composition, not relevance or legal applicability."""
    from collections import Counter

    report = {}
    for method in dict.fromkeys(result["method"] for result in results):
        entries = [result for result in results if result["method"] == method]
        occurrences = Counter()
        queries = Counter()
        unique_sources = set()
        for result in entries:
            families = set()
            for hit in result["top_hits"][:top_k]:
                kind, identifier = _source_identity(hit)
                # OTHER_OFFICIAL is not inherently jurisprudence. Only the
                # existing official administrative XML identity is counted here.
                family = ("JUSTICE_ADMIN_OPEN_DATA"
                          if kind == "OTHER_OFFICIAL" and identifier.startswith("OPEN_DATA_JA_")
                          else kind)
                occurrences[family] += 1
                families.add(family)
                unique_sources.add((family, kind, identifier))
            queries.update(families)
        report[method] = {
            "total_queries": len(entries),
            "total_ranked_occurrences": sum(occurrences.values()),
            "by_family": {
                family: {
                    "ranked_occurrences": occurrences[family],
                    "queries_with_family": queries[family],
                    "distinct_source_ids": sum(item[0] == family for item in unique_sources),
                } for family in sorted(occurrences)
            },
        }
    return report


async def _vector_hits(conn, vector: list[float], as_of: date, top_k: int) -> list:
    vector_literal = "[" + ",".join(f"{value:.8f}" for value in vector) + "]"
    return await conn.fetch(
        """
        SELECT d.source_type, d.source_id, d.title, d.official_url,
               c.embedding_384 <=> $1::vector AS cosine_distance
        FROM legal_chunks c
        JOIN legal_document_versions v ON v.id = c.version_id
        JOIN legal_documents d ON d.id = v.document_id
        WHERE c.embedding_384 IS NOT NULL
          AND c.embedding_384_model = $2
          AND c.embedding_384_dimensions = $3
          AND c.content_kind = 'FULL_TEXT'
          AND coalesce(d.raw_metadata ->> 'private_test_only', 'false') != 'true'
          AND (v.valid_from IS NULL OR v.valid_from <= $4::date)
          AND (v.valid_to IS NULL OR v.valid_to >= $4::date)
        ORDER BY c.embedding_384 <=> $1::vector
        LIMIT $5
        """,
        vector_literal, MODEL_NAME, DIMENSIONS, as_of, top_k,
    )


def public_reference(row) -> dict:
    kind, identifier = _source_identity(dict(row))
    reference = {
        "source_type": kind,
        "source_id": identifier,
        "title": str(row["title"])[:200],
        "official_url": row.get("official_url"),
    }
    if "cosine_distance" in row:
        distance = float(row["cosine_distance"])
        if not math.isfinite(distance) or not -1e-6 <= distance <= 2.0 + 1e-6:
            raise RuntimeError("Distance cosinus invalide.")
        reference["cosine_similarity"] = round(1.0 - min(2.0, max(0.0, distance)), 6)
    return reference


async def audit_source_families(conn, as_of: date, top_k: int) -> list[dict]:
    from app.legal_corpus import search_legal_corpus

    probes = await conn.fetch("""
        SELECT DISTINCT ON (family) family, source_type, source_id, title
        FROM (
          SELECT
            CASE WHEN d.document_kind='ADMIN_CASELAW' THEN
              CASE WHEN lower(d.jurisdiction) LIKE '%conseil%tat%' THEN 'CE'
                   WHEN lower(d.jurisdiction) LIKE '%cour%appel%' THEN 'CAA'
                   WHEN lower(d.jurisdiction) LIKE '%tribunal%' THEN 'TA'
                   ELSE 'ADMIN_CASELAW_OTHER' END
            ELSE coalesce(d.source_key, d.source_type) END AS family,
            d.source_type, d.source_id, d.title
          FROM legal_documents d
          WHERE coalesce(d.raw_metadata ->> 'private_test_only', 'false') != 'true'
            AND length(d.title) BETWEEN 8 AND 500
            AND EXISTS (
              SELECT 1 FROM legal_document_versions v
              JOIN legal_chunks c ON c.version_id=v.id AND c.content_kind='FULL_TEXT'
              WHERE v.document_id=d.id
                AND (v.valid_from IS NULL OR v.valid_from <= $1::date)
                AND (v.valid_to IS NULL OR v.valid_to >= $1::date)
            )
        ) indexed_sources
        ORDER BY family, source_id
    """, as_of)
    results = []
    for probe in probes:
        rows = await search_legal_corpus(conn, probe["title"], as_of, limit=top_k)
        identity = _source_identity(dict(probe))
        position = next((rank for rank, row in enumerate(rows, 1) if _source_identity(row) == identity), None)
        results.append({
            "family": probe["family"], "expected_reference": public_reference(probe),
            "rank_at_k": position, "top_hits": [public_reference(row) for row in rows],
        })
    return results


def retrieval_methods(method: str) -> tuple[str, ...]:
    if method == "baseline":
        return ("lexical", "semantic", "hybrid")
    if method == "comparison":
        return ("lexical", "hybrid")
    if method == "family-comparison":
        return ("hybrid", "family_hybrid")
    if method == "continuity-comparison":
        return ("continuity_off", "continuity_on")

    return (method,)


async def _ranked_hits(conn, question, as_of, top_k, name, vector):
    from app.legal_corpus import search_legal_corpus

    return await search_legal_corpus(
        conn, question, as_of, limit=top_k,
        query_embedding=vector if name in {"semantic", "hybrid", "family_hybrid"} else None,
        semantic_only=name == "semantic",
        **({"family_hybrid": True} if name == "family_hybrid" else {}),
    )


def reference_lead_counts(rows: list[dict]) -> dict:
    """Measure literal discovery leads on identical passages, without fetching or grading law."""
    from app.legal_reference_graph import build_reference_graph, graph_queries, linked_reference_sources

    counts = {}
    for name, fragmented in (("contiguous", False), ("literal_fragments", True)):
        leads, _, _ = graph_queries(build_reference_graph(rows, allow_fragmented=fragmented))
        counts[name] = {
            "leads": len(leads),
            "leads_with_matching_candidate": sum(
                bool(linked_reference_sources(rows, [lead], allow_fragmented=fragmented)) for lead in leads
            ),
        }
    return counts


def continuity_selections(batches, question, limit):
    """Replay both selection stages on the same Neon passages and deterministic plan."""
    from app.legal_assurance import prepare_claim_sources
    from app.legal_corpus import select_multi_source_chunks
    from app.legal_coverage import follow_requested_points
    from app.legal_qualification import qualify_legal_question
    from app.legal_search_plan import build_official_research_axes
    from app.orchestrator import (
        _bound_generation_sources, _classify_permanent_source_scope,
        _indexed_passage_points, _source_relevant_for_target,
    )

    context = qualify_legal_question(question, current_turn=question, request_grounded=True)
    axes = follow_requested_points(
        build_official_research_axes(question), question, context["aspects_demandes"], None, request_grounded=True,
    )

    def passage_points(item):
        return _indexed_passage_points(item, axes, "FPT")

    def count_points(items):
        return len(set().union(*(passage_points(item) for item in items)))

    for enabled in (False, True):
        started = time.perf_counter()
        selected = select_multi_source_chunks(batches, limit=18, passage_points=passage_points if enabled else None)
        candidates = []
        for item in selected:
            scope = _classify_permanent_source_scope(item, "FPT", agent_status=context["agent_status"])
            if scope.get("analysis_eligible") is not True:
                continue
            item = {**item, "public_service_scope": scope["scope"], "analysis_eligible": True,
                    "claim_eligible": scope.get("claim_eligible")}
            points = passage_points(item)
            item["research_axis_matches"] = [axis for axis in axes if _source_relevant_for_target([axis], item, "FPT")]
            item["research_axis_evidence_matches"] = list(points)
            candidates.append(item)
        admissible, _ = prepare_claim_sources(candidates, "FPT")
        sources = _bound_generation_sources(
            [item for item in candidates if len(admissible.get(item["source_id"], ())) == 1], axes, limit=limit,
            passage_priorities=enabled,
        )
        elapsed = (time.perf_counter() - started) * 1000
        yield ("continuity_on" if enabled else "continuity_off", sources, round(elapsed, 2), {
            "points": len(axes), "indexed_occurrences": sum(map(len, batches)),
            "interleaved_candidates": len(selected), "interleaved_points": count_points(selected),
            "generation_candidates": len(sources), "generation_points": count_points(sources),
            "interleaved_source_type_counts": {kind: sum(item["source_type"] == kind for item in selected)
                                               for kind in sorted({item["source_type"] for item in selected})},
        })


async def main(
    limit: int = 100, top_k: int = 5, *, method: str = "vector_only",
    pilot: bool = False, as_of: date | None = None, judgments_path: Path | None = None,
) -> int:
    import asyncpg

    database_url = os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL", "")
    if not database_url or urlparse(database_url).username != "cfdt_juris_ingest":
        raise RuntimeError("Le rôle dédié cfdt_juris_ingest est requis.")

    cases = load_evaluation_cases(limit, pilot=pilot)
    as_of = as_of or date.today()
    judgments = (
        load_judgments(judgments_path, {case["id"] for case in cases}, as_of) if judgments_path else {}
    )
    methods = retrieval_methods(method)

    model = None
    if any(name != "lexical" for name in methods):
        from fastembed import TextEmbedding

        model = TextEmbedding(model_name=MODEL_NAME)

    vectors = {}
    embedding_ms = {}
    if model is not None:
        for case in cases:
            started = time.perf_counter()
            vectors[case["id"]] = _query_vector(model, case["question"])
            embedding_ms[case["id"]] = round((time.perf_counter() - started) * 1000)
    conn = await asyncpg.connect(database_url, command_timeout=30)
    try:
        # Keep corpus versions and filters identical across ranking methods.
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            identity = await conn.fetchval("SELECT current_user")
            marker = await conn.fetchval(
                "SELECT marker FROM public.dikevia_staging_guard WHERE marker=$1",
                STAGING_MARKER,
            )
            if identity != "cfdt_juris_ingest" or marker != STAGING_MARKER:
                raise RuntimeError("La base ou le rôle dédié ne correspond pas au staging.")
            await conn.execute("SET LOCAL app.private_cig_corpus = 'off'")
            await conn.execute("SET LOCAL hnsw.ef_search = 160")

            results = []
            for index, case in enumerate(cases):
                question = case["question"]
                vector = vectors.get(case["id"])
                if method == "continuity-comparison":
                    from app.legal_search_plan import build_official_search_queries, unique_research_queries

                    queries = unique_research_queries(build_official_search_queries(question), excluding=[question])[:3]
                    batches = [await _ranked_hits(conn, question, as_of, top_k, "family_hybrid", vector)]
                    for query in queries:
                        batches.append(await _ranked_hits(conn, query, as_of, top_k, "lexical", None))
                    for name, rows, elapsed, stages in continuity_selections(batches, question, top_k):
                        results.append({"case_id": case["id"], "method": name, "category": case.get("category"),
                                        "retrieval_elapsed_ms": elapsed, "embedding_elapsed_ms": 0,
                                        "selection_stages": stages, "top_hits": [public_reference(row) for row in rows]})
                    continue
                # Rotate methods to balance shared database cache effects.
                offset = index % len(methods)
                for name in methods[offset:] + methods[:offset]:
                    started = time.perf_counter()
                    if name == "vector_only":
                        rows = await _vector_hits(conn, vector, as_of, top_k)
                        if len(rows) < top_k:
                            raise RuntimeError(f"Résultats vectoriels incomplets pour {case['id']}.")
                    else:
                        rows = await _ranked_hits(conn, question, as_of, top_k, name, vector)
                    elapsed = round((time.perf_counter() - started) * 1000)
                    results.append({
                        "case_id": case["id"], "method": name, "category": case.get("category"),
                        "retrieval_elapsed_ms": elapsed,
                        "embedding_elapsed_ms": embedding_ms.get(case["id"], 0) if name != "lexical" else 0,
                        "top_hits": [public_reference(row) for row in rows],
                        **({"reference_leads": reference_lead_counts(rows)} if method == "family-comparison" else {}),
                    })

            family_probes = await audit_source_families(conn, as_of, top_k) if method == "comparison" else []

        coverage = {}
        for name in methods:
            entries = [result for result in results if result["method"] == name]
            durations = sorted(result["retrieval_elapsed_ms"] for result in entries)
            totals = sorted(result["retrieval_elapsed_ms"] + result["embedding_elapsed_ms"] for result in entries)
            coverage[name] = {
                "queries_with_hits": sum(bool(result["top_hits"]) for result in entries),
                "queries_with_k_hits": sum(len(result["top_hits"]) == top_k for result in entries),
                "p50_retrieval_ms": durations[(50 * len(durations) + 99) // 100 - 1],
                "p95_retrieval_ms": durations[(95 * len(durations) + 99) // 100 - 1],
                "p50_retrieval_with_embedding_ms": totals[(50 * len(totals) + 99) // 100 - 1],
                "p95_retrieval_with_embedding_ms": totals[(95 * len(totals) + 99) // 100 - 1],
            }

        print(json.dumps({
            "status": "COMPLETED",
            "method": method,
            "model": MODEL_NAME if model is not None else None,
            "dimensions": DIMENSIONS if model is not None else None,
            "evaluation_fixture": "fpt_pilot_15_v1.json" if pilot else FIXTURE_PATH.name,
            "as_of": as_of.isoformat(),
            "top_k": top_k,
            "queries": len(cases),
            "hnsw_ef_search": 160,
            "database_writes": 0,
            "database_transaction": "READ ONLY",
            **({"timing_scope": "IN_MEMORY_SELECTION_ONLY"} if method == "continuity-comparison" else {}),
            "coverage": coverage,
            "relevance_metrics": score_rankings(results, judgments, top_k),
            "source_mix_metrics": source_mix_metrics(results, top_k),
            "guidance_title_scope_metrics": guidance_scope_metrics(results, top_k),
            "human_judgments_provided": bool(judgments),
            "results": results,
            "family_title_probes": family_probes,
        }, ensure_ascii=False, sort_keys=True))
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100, help="Nombre maximal de questions (1 à 100).")
    parser.add_argument("--top-k", type=int, default=5, help="Profondeur du classement (1 à 20).")
    parser.add_argument("--method", choices=("vector_only", "lexical", "hybrid", "comparison", "baseline", "family-comparison", "continuity-comparison"), default="vector_only")
    parser.add_argument("--pilot", action="store_true", help="Utiliser les 15 cas du manifeste pilote.")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Date documentaire ISO pour figer la comparaison.")
    parser.add_argument("--judgments", type=Path, help="Fichier JSON des références jugées pertinentes par un réviseur.")
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit doit être compris entre 1 et 100.")
    if not 1 <= args.top_k <= 20:
        parser.error("--top-k doit être compris entre 1 et 20.")
    raise SystemExit(asyncio.run(main(
        args.limit, args.top_k, method=args.method, pilot=args.pilot,
        as_of=args.as_of, judgments_path=args.judgments,
    )))
