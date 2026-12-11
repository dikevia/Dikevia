"""Request-local legal reference graph: explicit links, not legal conclusions.

Uses already retrieved, hash-bound national passages. No database writes,
external model calls, raw passage exports, or automatic claim eligibility.
"""
from dataclasses import dataclass
from itertools import islice
import re

_MAX_SOURCES = 32
_MAX_EDGES = 24
_CGFP = r"(?:CGFP|code\s+général\s+de\s+la\s+fonction\s+publique)"
_CODE_ID = r"[LRD]\.?\s*\d{3,4}-\d+(?:-\d+)*[A-Z]?"
_KIND = r"(?:décret|decret|loi|ordonnance|arrêté|arrete)"
_NUM = r"\d{2,4}-\d{1,5}"
_ART = r"\d{1,4}(?:-\d{1,4})*(?:\s+(?:bis|ter|quater))?"
_CODE_AFTER = re.compile(r"\barticles?\s+(?P<ref>" + _CODE_ID + r")\s+(?:du\s+|de\s+la\s+)?" + _CGFP + r"\b", re.I)
_CODE_BEFORE = re.compile(r"\b" + _CGFP + r"\s*[,:\-–—]?\s*articles?\s+(?P<ref>" + _CODE_ID + r")\b", re.I)
_REG = re.compile(r"\barticle\s+(?P<article>" + _ART + r")\s+(?:du|de\s+la|de\s+l['’])\s*(?P<kind>" + _KIND + r")\s+(?:n\s*[°ºo]\s*)?(?P<number>" + _NUM + r")\b", re.I)
_CODE_LIST = re.compile(r"\barticles\s+(?P<refs>" + _CODE_ID + r"(?:\s*(?:,|et)\s*" + _CODE_ID + r"){1,5})\s+du\s+" + _CGFP + r"\b", re.I)
_REG_LIST = re.compile(r"\barticles\s+(?P<refs>" + _ART + r"(?:\s*(?:,|et)\s*" + _ART + r"){1,5})\s+(?:du|de\s+la|de\s+l['’])\s*(?P<kind>" + _KIND + r")\s+(?:n\s*[°ºo]\s*)?(?P<number>" + _NUM + r")\b", re.I)
_OFFICIAL_ID = re.compile(r"\bLEGIARTI\d{12}\b", re.I)


@dataclass(frozen=True)
class ReferenceEdge:
    origin: str
    kind: str
    target: str
    local_query: str | None
    code_query: str | None
    regulatory_query: str | None


def _safe_passages(source, *, allow_fragmented=False):
    if not isinstance(source, dict):
        return None
    metadata = source.get("raw_metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    if any(item.get("private_test_only") not in (None, False, "false") for item in (source, metadata)):
        return None
    if source.get("source_type") in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT", "PERSONAL_DOCUMENT"} or source.get("transfer_status"):
        return None
    if source.get("reference_role") in {"PERSONAL_CONTEXT_ONLY", "FACTUAL_CONTEXT_ONLY"}:
        return None
    integrity = source.get("citation_integrity")
    if (source.get("content_kind") != "FULL_TEXT" or not isinstance(integrity, dict)
            or integrity.get("valid") is not True or integrity.get("text_hash_verified") is not True):
        return None
    excerpt, full = source.get("excerpt"), source.get("full_text")
    origin = source.get("source_id")
    if not isinstance(origin, str) or not origin or not isinstance(excerpt, str) or not isinstance(full, str):
        return None
    excerpt = excerpt.strip()
    contiguous = excerpt if allow_fragmented else excerpt[:2500]
    if contiguous and contiguous in full:
        return origin, (excerpt[:2500],)
    if not allow_fragmented:
        return None
    # Selected chunks may be separated in the official text. Search each
    # literal fragment independently so a cut cannot create a new citation.
    fragments = tuple(
        part[:2500] for part in (value.strip() for value in excerpt.split("\n\n", 8))
        if len(part) >= 20 and part in full
    )
    return (origin, fragments) if fragments else None


def _extract(origin, passage):
    for pattern in (_CODE_AFTER, _CODE_BEFORE):
        for match in pattern.finditer(passage):
            ref = re.sub(r"[.\s]", "", match["ref"]).upper()
            query = "article " + ref
            yield ReferenceEdge(origin, "CGFP_ARTICLE", ref,
                                "Code général de la fonction publique — " + query, query, None)
    for match in _CODE_LIST.finditer(passage):
        for value in re.findall(_CODE_ID, match["refs"], re.I):
            ref = re.sub(r"[.\s]", "", value).upper()
            query = "article " + ref
            yield ReferenceEdge(origin, "CGFP_ARTICLE", ref,
                                "Code général de la fonction publique — " + query, query, None)
    for match in _REG_LIST.finditer(passage):
        kind = match["kind"].lower().replace("decret", "décret").replace("arrete", "arrêté")
        for value in re.findall(_ART, match["refs"], re.I):
            article = " ".join(value.lower().split())
            target = f"{kind} {match['number']} article {article}"
            yield ReferenceEdge(origin, "REGULATORY_ARTICLE", target, target, None, target)
    for match in _REG.finditer(passage):
        kind = match["kind"].lower().replace("decret", "décret").replace("arrete", "arrêté")
        article = " ".join(match["article"].lower().split())
        target = f"{kind} {match['number']} article {article}"
        yield ReferenceEdge(origin, "REGULATORY_ARTICLE", target, target, None, target)
    for match in _OFFICIAL_ID.finditer(passage):
        ref = match[0].upper()
        if ref != origin.upper():
            yield ReferenceEdge(origin, "OFFICIAL_ARTICLE_ID", ref, ref, None, None)


def _internal_cgfp_edges(source, origin, passage, *, include_verified_legi=False):
    """Discovery-only internal references in authenticated CGFP material.

    An unqualified article number in another code is not attributed to CGFP.
    Ranges are left to the existing search; no intermediate IDs are inferred.
    """
    metadata = source.get("raw_metadata")
    if not isinstance(metadata, dict):
        return
    trusted_snapshot = (
        source.get("source_type") == "CGFP_SNAPSHOT"
        and source.get("source_key") == "CGFP_SNAPSHOT"
        and metadata.get("owner_trust_status") == "TRUSTED_BY_PROJECT_OWNER"
    )
    verified_legi = (
        include_verified_legi and source.get("source_type") == "LEGIFRANCE_LEGI"
        and source.get("source_key") == "DILA_LEGI_OPEN_DATA" and source.get("document_kind") == "CODE"
        and metadata.get("instrument_id") == "LEGITEXT000044416551"
        and source["citation_integrity"].get("dila_legi_provenance_verified") is True
    )
    if not (trusted_snapshot or verified_legi):
        return
    own = str(metadata.get("article") or "").upper()
    if not re.fullmatch(_CODE_ID, own):
        return
    # Match the entire list so that an external qualifier applies to all IDs.
    pattern = re.compile(
        r"\barticles?\s+(?P<refs>" + _CODE_ID
        + r"(?:\s*(?:,|et|à)\s*" + _CODE_ID + r")*)", re.I
    )
    qualifier = re.compile(
        r"^\s+(?:du\b|de\s+la\b|de\s+l['’]|des\b|d['’]|de\b)", re.I
    )
    for match in pattern.finditer(passage):
        tail = passage[match.end():]
        # Explicit CGFP attributions are handled by the normal extractor.
        explicit_internal = re.match(r"^\s+du\s+présent\s+code\b", tail, re.I)
        if qualifier.match(tail) and not (verified_legi and explicit_internal):
            continue
        if verified_legi and not explicit_internal:
            continue
        if re.search(r"\sà\s", match["refs"], re.I):
            continue
        for value in re.findall(_CODE_ID, match["refs"], re.I):
            ref = re.sub(r"[.\s]", "", value).upper()
            if ref == own:
                continue
            query = "article " + ref
            yield ReferenceEdge(origin, "CGFP_ARTICLE", ref,
                                "Code général de la fonction publique — " + query, query, None)


def build_reference_graph(sources, *, allow_fragmented=False):
    """Preserve origin/target identities and bound exploration, including cycles."""
    sources = tuple(islice(sources, _MAX_SOURCES))
    # Use new discovery leads only after the current graph's leads. Keep the
    # same cap so added fragments cannot evict an existing exact local lookup.
    edges = list(build_reference_graph(sources)) if allow_fragmented else []
    seen = {(edge.origin, edge.kind, edge.target) for edge in edges}
    if len(edges) >= _MAX_EDGES:
        return tuple(edges)
    for source in sources:
        safe = _safe_passages(source, allow_fragmented=allow_fragmented)
        if safe is None:
            continue
        origin, passages = safe
        for passage in passages:
            internal = _internal_cgfp_edges(source, origin, passage, include_verified_legi=allow_fragmented)
            for edge in (*_extract(origin, passage), *internal):
                key = (edge.origin, edge.kind, edge.target)
                if key in seen:
                    continue
                seen.add(key)
                edges.append(edge)
                if len(edges) >= _MAX_EDGES:
                    return tuple(edges)
    return tuple(edges)


def graph_queries(edges, *, searched=(), limit=2):
    """Separate bounded endpoint queries; never emit the originating prose."""
    blocked = {str(q).casefold().strip() for q in searched}
    limit = min(3, max(0, int(limit)))

    def collect(attr):
        result, seen = [], set(blocked)
        for edge in edges:
            value = getattr(edge, attr)
            if not value or value.casefold() in seen:
                continue
            seen.add(value.casefold())
            result.append(value)
        return result[:limit]

    # Reserve one exact official ID for the live date-scoped lookup, even
    # when the local-query slots are filled by more common article numbers.
    code = collect("code_query")
    official = next((edge.target for edge in edges
                     if edge.kind == "OFFICIAL_ARTICLE_ID"
                     and edge.target.casefold() not in blocked), None)
    if official and limit:
        code = [*code[:limit - 1], official]
    return collect("local_query"), code, collect("regulatory_query")



def linked_reference_sources(sources, attempted_queries, *, allow_fragmented=False):
    """Only expand records whose identity matches an actually attempted target.

    A fuzzy result about another article of the same decree is not a resolved
    edge. Metadata and title checks are routing checks, never proof of law.
    """
    attempted = {q.casefold().strip() for q in attempted_queries if isinstance(q, str)}
    if not attempted:
        return ()
    result = []
    seen = set()
    for source in sources:
        if len(result) >= _MAX_SOURCES:
            break
        if _safe_passages(source, allow_fragmented=allow_fragmented) is None:
            continue
        identifiers = set()
        source_id = source.get("source_id")
        if isinstance(source_id, str) and _OFFICIAL_ID.fullmatch(source_id):
            identifiers.add(source_id.casefold())
        # Stored national articles can expose a CORPUS_VERSION UUID as the
        # response citation key. The immutable LEGIARTI version identity is
        # separate. Only accept that alias for provenance-verified DILA rows.
        version_id = source.get("source_version_id")
        if (
            source.get("source_type") == "LEGIFRANCE_LEGI"
            and source.get("source_key") == "DILA_LEGI_OPEN_DATA"
            and source["citation_integrity"].get("dila_legi_provenance_verified") is True
            and isinstance(version_id, str) and _OFFICIAL_ID.fullmatch(version_id)
            and not (isinstance(source_id, str) and _OFFICIAL_ID.fullmatch(source_id)
                     and source_id.casefold() != version_id.casefold())
        ):
            identifiers.add(version_id.casefold())
        title = source.get("title")
        if isinstance(title, str) and re.fullmatch(
            r"Code général de la fonction publique — article [LDR]\d+(?:-\d+)*[A-Z]?", title, re.I
        ):
            identifiers.add(title.casefold())
        metadata = source.get("raw_metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        kind = {"DECREE": "décret", "LAW": "loi", "ORDONNANCE": "ordonnance",
                "ORDER": "arrêté"}.get(source.get("document_kind"))
        number = str(source.get("official_number") or "")
        article = str(metadata.get("article") or source.get("article") or "").strip().lower()
        if kind and re.fullmatch(_NUM, number) and re.fullmatch(_ART, article):
            identifiers.add(f"{kind} {number} article {article}")
        if not (identifiers & attempted):
            continue
        key = (str(source_id), str(source.get("version_id") or ""), source.get("excerpt"))
        if key in seen:
            continue
        seen.add(key)
        result.append(source)
    return tuple(result)


def second_hop_queries(sources, attempted_queries, *, searched=(), allow_fragmented=False):
    """At most one new lead per endpoint, from identity-matched retrieved targets."""
    resolved = linked_reference_sources(sources, attempted_queries, allow_fragmented=allow_fragmented)
    return graph_queries(build_reference_graph(resolved, allow_fragmented=allow_fragmented),
                         searched=(*searched, *attempted_queries), limit=1)



def cgfp_snapshot_citation_keys(source):
    """Return bounded internal discovery keys for the exact trusted snapshot."""
    import hashlib

    if not isinstance(source, dict) or source.get("source_type") != "CGFP_SNAPSHOT":
        return ()
    metadata = source.get("raw_metadata")
    payload = source.get("raw_payload")
    if not isinstance(metadata, dict) or not isinstance(payload, dict):
        return ()
    if any(item.get("private_test_only") not in (None, False, "false")
           for item in (source, metadata, payload)):
        return ()
    snapshot = "4752c5a89453b53784bd074d427dfca9253b161369eb960f0082757dbd12d113"
    if (source.get("source_key") != "CGFP_SNAPSHOT"
            or metadata.get("snapshot_sha256") != snapshot
            or payload.get("snapshot_sha256") != snapshot
            or metadata.get("article") != payload.get("article")
            or metadata.get("owner_trust_status") != "TRUSTED_BY_PROJECT_OWNER"):
        return ()
    full = source.get("full_text")
    origin = source.get("source_id")
    digest = str(source.get("text_sha256") or "").strip()
    if not isinstance(full, str) or not full or not isinstance(origin, str) or not origin:
        return ()
    if hashlib.sha256(full.encode("utf-8")).hexdigest() != digest:
        return ()
    seen = set()
    result = []
    for edge in _internal_cgfp_edges(source, origin, full[:200000]):
        key = (edge.kind, edge.target)
        if key not in seen:
            seen.add(key)
            result.append(key)
            if len(result) >= 128:
                break
    return tuple(result)


def version_citation_keys(source):
    """Prepare persistent CITES targets for an approved, hash-bound corpus version.

    This pure function performs no database writes. The ingestion job must use
    the origin version UUID and hash, not the current document's identity.
    """
    import hashlib

    if not isinstance(source, dict):
        return ()
    metadata = source.get("raw_metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    payload = source.get("raw_payload")
    payload = payload if isinstance(payload, dict) else {}
    if any(item.get("private_test_only") not in (None, False, "false")
           for item in (source, metadata, payload)):
        return ()
    if source.get("source_type") in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT", "PERSONAL_DOCUMENT"}:
        return ()
    if source.get("source_full_text_ingestion_allowed") is not True:
        return ()
    registry_status = source.get("source_registry_status")
    if registry_status != "VERIFIED" and not (
        registry_status == "CONDITIONAL"
        and source.get("source_type") == "INSTITUTIONAL_GUIDANCE"
        and metadata.get("source_registry_status") in {"REUSE_APPROVED", "APPROVED"}
        and metadata.get("reuse_status") in {"REUSE_APPROVED", "APPROVED"}
    ):
        return ()
    if source.get("source_type") == "INSTITUTIONAL_GUIDANCE" and (
        metadata.get("source_registry_status") not in {"REUSE_APPROVED", "APPROVED"}
        or metadata.get("reuse_status") not in {"REUSE_APPROVED", "APPROVED"}
    ):
        return ()
    full = source.get("full_text")
    digest = str(source.get("text_sha256") or "").strip()
    origin = source.get("source_id")
    if not isinstance(full, str) or not full.strip() or not isinstance(origin, str) or not origin:
        return ()
    if not re.fullmatch(r"[a-f0-9]{64}", digest) or hashlib.sha256(full.encode("utf-8")).hexdigest() != digest:
        return ()
    # Bound one ingestion unit; overlap keeps citations spanning chunk cuts.
    # No prose, titles or private facts are persisted in the target key.
    result = []
    seen = set()
    for start in range(0, min(len(full), 200000), 2250):
        for edge in _extract(origin, full[start:start + 2500]):
            key = (edge.kind, edge.target)
            if key not in seen:
                seen.add(key)
                result.append(key)
                if len(result) >= 128:
                    return tuple(result)
    return tuple(result)



async def stored_reference_queries(conn, sources, *, searched=(), limit=2, statement_timeout_ms=None):
    """Read-only optional discovery for relevant retrieved versions.

    Only rows visible through the existing tenant-scoped adapter and the
    graph's RLS policy are used. Missing migrations or timeouts are handled by
    the caller. Never treat a stored edge as evidence of applicability.
    """
    import uuid

    origins = {}
    for source in sources:
        if len(origins) >= 12:
            break
        if _safe_passages(source) is None:
            continue
        try:
            identifier = uuid.UUID(str(source.get("version_id")))
        except (ValueError, TypeError, AttributeError):
            continue
        digest = str(source.get("text_sha256") or "").strip()
        if re.fullmatch(r"[a-f0-9]{64}", digest):
            origins[identifier] = (digest, source["source_id"])
    if not origins:
        return [], [], []
    rows = await conn.fetch("""
        SELECT c.origin_version_id, c.origin_text_sha256, c.target_kind, c.target_key
        FROM legal_version_citations c
        JOIN unnest($1::uuid[], $2::text[]) WITH ORDINALITY
            AS requested(version_id, digest, rank)
          ON c.origin_version_id=requested.version_id
         AND c.origin_text_sha256=requested.digest
        ORDER BY requested.rank, c.target_kind, c.target_key
        LIMIT 48
    """, list(origins), [digest for digest, _ in origins.values()],
        **({"statement_timeout_ms": statement_timeout_ms} if statement_timeout_ms is not None else {}))
    edges = []
    for row in rows:
        origin = origins.get(row["origin_version_id"])
        if not origin or str(row["origin_text_sha256"]).strip() != origin[0]:
            continue
        kind, key = row["target_kind"], row["target_key"]
        if not isinstance(key, str):
            continue
        if kind == "CGFP_ARTICLE" and re.fullmatch(r"[LRD]\d{3,4}-\d+(?:-\d+)*[A-Z]?", key):
            query = "article " + key
            edges.append(ReferenceEdge(origin[1], kind, key,
                "Code général de la fonction publique — " + query, query, None))
        elif kind == "REGULATORY_ARTICLE" and re.fullmatch(
            r"(?:décret|loi|ordonnance|arrêté) " + _NUM + r" article " + _ART, key
        ):
            edges.append(ReferenceEdge(origin[1], kind, key, key, None, key))
        elif kind == "OFFICIAL_ARTICLE_ID" and _OFFICIAL_ID.fullmatch(key):
            edges.append(ReferenceEdge(origin[1], kind, key, key, None, None))
    return graph_queries(edges, searched=searched, limit=limit)
