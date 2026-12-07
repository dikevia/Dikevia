#!/usr/bin/env python3
"""Build a bounded FPT selection from the official LEGI XML archive chain."""
from __future__ import annotations

import argparse
import asyncio
import base64
import tempfile
import hashlib
import json
import math
import os
import re
import tarfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from urllib.request import urlopen
from xml.etree.ElementTree import canonicalize, tostring
from defusedxml.ElementTree import fromstring

from import_cgfp_to_legal_corpus import validate_ingest_dsn
from generate_legal_embeddings import (
    DIMENSIONS, MODEL_NAME, assert_staging_database, normalized_mean, split_for_embedding,
)
from app.dila_legi import ARCHIVE_BASE, ARCHIVE_NAME, ARTICLE_ID, SOURCE_KEY, article_record
from app.legal_corpus import clean_text, split_text, upsert_legal_document

MANIFEST = {
    "Droit syndical": ("85-397",),
    "Créances publiques": ("68-1250",),
    "Santé et sécurité": ("85-603",),
    "Congés et santé": ("85-1250", "86-442", "87-602", "2004-777", "2004-878", "2021-1462", "2025-564", "2026-705"),
    "Agents contractuels": ("88-145",),
    "Discipline": ("89-677",),
    "Temps de travail": ("91-298", "2000-815", "2001-623", "2002-60", "2020-592"),
    "Rémunération et IFSE": ("91-875", "2014-513"),
    "NBI": ("93-863", "2006-779", "2006-780"),
    "Dialogue social": ("2021-571",),
}
NUMBERS = {number for numbers in MANIFEST.values() for number in numbers}
# Official instrument IDs cross-checked on Légifrance. LEGI article XML
# often uses a JORFTEXT context CID. This identifies the instrument only;
# article_record independently verifies the article lineage and dates.
INSTRUMENT_IDS = {
    "LEGITEXT000006064760": "85-1250",
    "LEGITEXT000006065048": "85-603",
    "LEGITEXT000005817645": "2004-777",
    "JORFTEXT000000690444": "85-1250",
    "JORFTEXT000000700869": "85-603",
    "JORFTEXT000000235453": "2004-777",
    "JORFTEXT000000516400": "85-397",
    "JORFTEXT000000884830": "86-442",
    "JORFTEXT000000521836": "87-602",
    "JORFTEXT000000871608": "88-145",
    "JORFTEXT000000335719": "89-677",
    "JORFTEXT000000718718": "91-298",
    "JORFTEXT000000446192": "2004-878",
    "JORFTEXT000028965911": "2014-513",
    "JORFTEXT000041894324": "2020-592",
    "JORFTEXT000043492190": "2021-571",
    "JORFTEXT000054570030": "2026-705",
}
CONTEXT_CID_PATTERN = re.compile(rb'\bcid="((?:LEGI|JORF)TEXT\d{12})"')
CONTEXT_NUMBER_PATTERN = re.compile(rb'\bnum="([^"]*)"')
NUMBER_PATTERN = re.compile(rb'\bnum="(?:' + b"|".join(n.encode() for n in sorted(NUMBERS)) + rb')"')
CONTEXT_TEXT_PATTERN = re.compile(rb"<CONTEXTE>\s*<TEXTE\b([^>]*)>")
CGFP = b'cid="LEGITEXT000044416551"'
CGFP_ARTICLE_PATTERN = re.compile(rb"<NUM>\s*L(?:822-(?:[1-5]|1[89]|2[0-3])|823-[1-6])\s*</NUM>")
LEAVE_ORDER = "Arrêté du 14 mars 1986 relatif à la liste des maladies"
MAX_RECORDS = 6000


def archive_day(name: str) -> date:
    return datetime.strptime(name.split("_")[-1][:8], "%Y%m%d").date()


def archive_chain(index: str, today: date) -> list[str]:
    names = {name for name in re.findall(r'href="([^"]+)"', index) if ARCHIVE_NAME.fullmatch(name)}
    baseline = max((name for name in names if name.startswith("Freemium_") and archive_day(name) <= today), default=None)
    if baseline is None:
        raise ValueError("Aucune archive globale officielle disponible.")
    updates = sorted(
        name for name in names if name.startswith("LEGI_")
        and baseline.split("_")[-1] < name.split("_")[-1] and archive_day(name) <= today
    )
    published_days = {archive_day(name) for name in updates}
    day = archive_day(baseline) + timedelta(days=1)
    # A missing edition must not silently renew the eligibility horizon.
    while day < today:
        if day not in published_days:
            raise ValueError(f"Chaîne des mises à jour LEGI incomplète au {day}.")
        day += timedelta(days=1)
    return [baseline, *updates]


class DigestReader:
    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()

    def read(self, size):
        data = self.stream.read(size)
        self.digest.update(data)
        return data


def member_key(name: str) -> str:
    """Remove only the day wrapper; preserve group and full member path."""
    root, marker, tail = name.partition("legi/global/")
    return marker + tail if marker else str(PurePosixPath(name))


def context_instrument_number(attributes: bytes) -> str | None:
    """Identify an instrument from its own context, never a cross-reference."""
    cid = CONTEXT_CID_PATTERN.search(attributes)
    expected = INSTRUMENT_IDS.get(cid[1].decode("ascii")) if cid else None
    number = CONTEXT_NUMBER_PATTERN.search(attributes)
    raw_number = number[1].strip() if number else b""
    if expected and (not raw_number or raw_number == expected.encode("ascii")):
        return expected
    return None


def _preview_prefix_matches(number: str, prefix: int) -> bool:
    """Match the article's own numbering, not any reference in its body."""
    normalized = re.sub(r"[.\s]", "", number).upper()
    return bool(re.fullmatch(rf"[LRD]{prefix}\d{{2,}}-\d+(?:-\d+)*", normalized))


def is_prioritized_xml(xml: bytes, *, cgfp_preview_prefix: int | None = None) -> bool:
    context = CONTEXT_TEXT_PATTERN.search(xml)
    if context is None:
        return False
    attributes = context[1]
    cid = CONTEXT_CID_PATTERN.search(attributes)
    if cgfp_preview_prefix is not None:
        if cgfp_preview_prefix not in range(1, 9):
            raise ValueError("Préfixe CGFP invalide.")
        if not cid or cid[1] != b"LEGITEXT000044416551":
            return False
        if not re.search(rb'\bnature="CODE"', attributes):
            return False
        spec = re.search(rb"<META_ARTICLE\b[^>]*>(.*?)</META_ARTICLE>", xml, re.S)
        number = re.search(rb"<NUM>\s*([^<]+?)\s*</NUM>", spec[1]) if spec else None
        return bool(number and _preview_prefix_matches(number[1].decode("utf-8"), cgfp_preview_prefix))
    if cid and cid[1].decode("ascii") in INSTRUMENT_IDS:
        # A known identifier with a contradictory number is not rescued
        # by a different manifest entry.
        return context_instrument_number(attributes) is not None
    return bool(
        NUMBER_PATTERN.search(attributes)
        or (CGFP in attributes and CGFP_ARTICLE_PATTERN.search(xml))
        or (b'date_signature="1986-03-14"' in attributes and b'nature="ARRETE"' in attributes
            and LEAVE_ORDER.encode() in xml)
    )


def update_selection(stream, archive_name: str, selection: dict, *, cgfp_preview_prefix: int | None = None) -> str:
    """Match article identifiers and apply official removals before replacements."""
    reader = DigestReader(stream)
    removed = set()
    added = {}
    with tarfile.open(fileobj=reader, mode="r|gz", bufsize=128 * 1024) as archive:
        while member := archive.next():
            archive.members.clear()
            if not member.isfile():
                continue
            path = PurePosixPath(member.name)
            if path.name == "liste_suppression_legi.dat":
                if member.size > 4_000_000:
                    raise ValueError("Liste de retrait hors limite.")
                for line in archive.extractfile(member).read().decode().splitlines():
                    key = member_key(line.strip())
                    removed.add(key.removesuffix(".xml") + ".xml")
                continue
            if "/article/" not in member.name or not ARTICLE_ID.fullmatch(path.stem) or path.suffix != ".xml":
                continue
            if member.size > 4_000_000:
                raise ValueError("Article LEGI hors limite.")
            xml = archive.extractfile(member).read()
            key = member_key(member.name)
            if is_prioritized_xml(xml, cgfp_preview_prefix=cgfp_preview_prefix):
                added[key] = (member.name, archive_name, xml)
                if len(added) + len(selection) > MAX_RECORDS * 2:
                    raise ValueError("Sélection d'articles LEGI hors limite.")
            elif key in selection or key in added:
                # A replacement may change the instrument metadata so that it
                # no longer matches the manifest. Never keep its stale copy.
                removed.add(key)
                added.pop(key, None)
    while reader.read(128 * 1024):
        pass
    for key in removed - added.keys():
        selection.pop(key, None)
    selection.update(added)
    return reader.digest.hexdigest()


def canonical_xml_digest(xml: bytes) -> str:
    """Ignore XML attribute order and serialization only, never article text or states."""
    root = fromstring(xml, forbid_dtd=True)
    canonical = canonicalize(tostring(root, encoding="unicode"), strip_text=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_records(selection: dict, checked_on: date, *, conflicts: set[str] | None = None,
                 cgfp_preview_prefix: int | None = None) -> list[dict]:
    records = {}
    canonical_hashes = {}
    rejected = conflicts if conflicts is not None else set()
    for member, archive, xml in selection.values():
        article = article_record(xml, member, archive, checked_on)
        if article is None or not is_prioritized_xml(xml, cgfp_preview_prefix=cgfp_preview_prefix):
            continue
        if cgfp_preview_prefix is not None and (
            article.get("document_kind") != "CODE"
            or article["raw_metadata"].get("instrument_id") != "LEGITEXT000044416551"
            or not _preview_prefix_matches(article["raw_metadata"].get("article", ""), cgfp_preview_prefix)
        ):
            continue
        context = CONTEXT_TEXT_PATTERN.search(xml)
        if context is not None:
            instrument_number = context_instrument_number(context[1])
            if instrument_number is not None:
                article["official_number"] = instrument_number
        identifier = article["source_version_id"]
        if identifier in rejected:
            continue
        other = records.get(identifier)
        if other:
            if article["raw_version_payload"]["xml_sha256"] != other["raw_version_payload"]["xml_sha256"]:
                if canonical_xml_digest(xml) != canonical_hashes[identifier]:
                    rejected.add(identifier)
                    del records[identifier]
                    del canonical_hashes[identifier]
                    continue
            # Keep one original, attributable XML copy deterministically.
            old_payload = other["raw_version_payload"]
            new_payload = article["raw_version_payload"]
            if (new_payload["archive_url"], new_payload["member"], new_payload["xml_sha256"]) <= (
                old_payload["archive_url"], old_payload["member"], old_payload["xml_sha256"]
            ):
                continue
        records[identifier] = article
        canonical_hashes[identifier] = canonical_xml_digest(xml)
    if not records or len(records) > MAX_RECORDS:
        raise ValueError("Sélection LEGI vide ou hors limite.")
    return list(records.values())


def checkpoint_policy(*, cgfp_preview_prefix: int | None = None) -> str:
    """Bind the resume state to the exact selection policy and importer format."""
    policy = {
        "format": 5, "numbers": sorted(NUMBERS), "instrument_ids": INSTRUMENT_IDS,
        "cgfp": CGFP.decode(),
        "cgfp_pattern": CGFP_ARTICLE_PATTERN.pattern.decode(),
        "leave_order": LEAVE_ORDER,
    }
    if cgfp_preview_prefix is not None:
        policy["cgfp_preview_prefix"] = cgfp_preview_prefix
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


def load_checkpoint(path: Path, chain: list[str], *, cgfp_preview_prefix: int | None = None):
    """Resume only a complete prefix of the current official archive chain."""
    if not path.exists():
        return {}, {}, 0
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("policy") != checkpoint_policy(cgfp_preview_prefix=cgfp_preview_prefix):
        return {}, {}, 0
    archives = data["archives"]
    names = list(archives)
    if not names or names != chain[:len(names)]:
        return {}, {}, 0
    if any(not re.fullmatch(r"[a-f0-9]{64}", digest) for digest in archives.values()):
        raise ValueError("Empreinte d'archive du point de reprise invalide.")
    selection = {}
    if len(data["selection"]) > MAX_RECORDS * 2:
        raise ValueError("Point de reprise hors limite.")
    for key, entry in data["selection"].items():
        member, archive, encoded, digest = entry
        xml = base64.b64decode(encoded, validate=True)
        if (archive not in archives or key != member_key(member)
                or len(xml) > 4_000_000 or hashlib.sha256(xml).hexdigest() != digest
                or not is_prioritized_xml(xml, cgfp_preview_prefix=cgfp_preview_prefix)):
            raise ValueError("Point de reprise LEGI incohérent.")
        selection[key] = (member, archive, xml)
    return selection, archives, len(names)


def save_checkpoint(path: Path, selection: dict, archives: dict, *, cgfp_preview_prefix: int | None = None) -> None:
    """Write atomically; an interrupted run must not advance the archive prefix."""
    data = {"policy": checkpoint_policy(cgfp_preview_prefix=cgfp_preview_prefix), "archives": archives, "selection": {
        key: [member, archive, base64.b64encode(xml).decode("ascii"),
              hashlib.sha256(xml).hexdigest()]
        for key, (member, archive, xml) in selection.items()
    }}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def build_vectors(records: list[dict], embed) -> dict[str, list[str]]:
    """Reuse the existing segmented document pooling and model space."""
    vectors = {}
    for row in records:
        passage_vectors = []
        for chunk in split_text(clean_text(row["full_text"])):
            vector = normalized_mean(embed(split_for_embedding(chunk)))
            if len(vector) != DIMENSIONS or not all(math.isfinite(value) for value in vector):
                raise ValueError("Nombre de dimensions MiniLM inattendu.")
            passage_vectors.append("[" + ",".join(f"{value:.8f}" for value in vector) + "]")
        vectors[row["source_version_id"]] = passage_vectors
    return vectors


async def apply_records(records: list[dict], dsn: str, vectors: dict[str, list[str]] | None = None) -> None:
    import asyncpg

    validate_ingest_dsn(dsn)
    conn = await asyncpg.connect(dsn, command_timeout=120)
    try:
        if await conn.fetchval("SELECT current_user") != "cfdt_juris_ingest":
            raise ValueError("Rôle d'ingestion requis.")
        await assert_staging_database(conn)
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", SOURCE_KEY)
            if await conn.fetchval("""
                SELECT EXISTS (SELECT 1 FROM legal_documents
                    WHERE source_type='LEGIFRANCE_LEGI' AND source_key IS DISTINCT FROM $1
                      AND source_id = ANY($2::text[]))
            """, SOURCE_KEY, [row["source_version_id"] for row in records]):
                raise ValueError("Une autre provenance utilise déjà un identifiant LEGI sélectionné.")
            # Withdraw outdated eligibility without deleting a stored text or vector.
            await conn.execute("""
                UPDATE legal_document_versions v
                SET raw_payload = jsonb_set(v.raw_payload, '{coverage_revoked}', 'true')
                FROM legal_documents d WHERE d.id=v.document_id AND d.source_key=$1
                  AND NOT (v.source_version_id = ANY($2::text[]))
            """, SOURCE_KEY, [row["source_version_id"] for row in records])
            for row in records:
                row["raw_version_payload"]["coverage_revoked"] = False
                result = await upsert_legal_document(conn, row)
                if vectors is not None:
                    chunk_vectors = vectors[row["source_version_id"]]
                    if len(chunk_vectors) != result["chunks"]:
                        raise ValueError("Le nombre de vecteurs diffère du nombre de passages.")
                    await conn.executemany("""
                       UPDATE legal_chunks SET embedding_384=$3::vector,
                         embedding_384_model=$4, embedding_384_dimensions=384,
                         embedding_384_updated_at=now()
                       WHERE version_id=$1::uuid AND ordinal=$2 AND embedding_384 IS NULL
                    """, [(result["version_id"], index, vector, MODEL_NAME)
                          for index, vector in enumerate(chunk_vectors)])
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Local JSON of verified public XML records.")
    parser.add_argument("--checkpoint", type=Path, help="Trusted local XML resume file; omit for full rebuild.")
    parser.add_argument("--apply", action="store_true", help="Write via the dedicated ingest role.")
    parser.add_argument("--embed", action="store_true", help="Build MiniLM vectors locally before applying.")
    parser.add_argument("--cgfp-preview-prefix", type=int, choices=range(1, 9),
                        help="Read-only CGFP selection by article prefix; never applies to Neon.")
    args = parser.parse_args()
    if args.cgfp_preview_prefix is not None and (args.apply or args.embed):
        parser.error("Le mode prévisualisation CGFP interdit --apply et --embed.")
    today = datetime.now(timezone.utc).date()
    with urlopen(ARCHIVE_BASE, timeout=30) as stream:
        index = stream.read(1024 * 1024).decode()
        if stream.geturl() != ARCHIVE_BASE:
            raise ValueError("Index LEGI redirigé vers un autre emplacement.")
    chain = archive_chain(index, today)
    selection, provenance, resume_at = (
        load_checkpoint(args.checkpoint, chain, cgfp_preview_prefix=args.cgfp_preview_prefix)
        if args.checkpoint else ({}, {}, 0)
    )
    for name in chain[resume_at:]:
        url = ARCHIVE_BASE + name
        with urlopen(url, timeout=90) as stream:
            if stream.geturl() != url:
                raise ValueError("Archive LEGI redirigée vers un autre emplacement.")
            provenance[name] = update_selection(stream, name, selection, cgfp_preview_prefix=args.cgfp_preview_prefix)
        if args.checkpoint:
            save_checkpoint(args.checkpoint, selection, provenance, cgfp_preview_prefix=args.cgfp_preview_prefix)
    conflicts: set[str] = set()
    records = make_records(selection, today, conflicts=conflicts, cgfp_preview_prefix=args.cgfp_preview_prefix)
    for record in records:
        payload = record["raw_version_payload"]
        payload["archive_sha256"] = provenance[payload["archive_url"].removeprefix(ARCHIVE_BASE)]
    if args.apply:
        vectors = None
        if args.embed:
            from fastembed import TextEmbedding
            vectors = build_vectors(records, TextEmbedding(model_name=MODEL_NAME).embed)
        asyncio.run(apply_records(records, os.environ.get("LEGAL_CORPUS_INGEST_DATABASE_URL", ""), vectors))
    args.out.write_text(json.dumps({"archives": provenance, "articles": records,
                                   "cgfp_preview_prefix": args.cgfp_preview_prefix,
                                   "conflicting_version_ids": sorted(conflicts)}, default=str, ensure_ascii=False))
    numbered_instruments = {row["official_number"] for row in records if row["document_kind"] != "CODE"}
    print(json.dumps({"articles": len(records), "instruments": len({r["raw_metadata"]["instrument_id"] for r in records}),
                      "kinds": Counter(row["document_kind"] for row in records),
                      "cgfp_preview_prefix": args.cgfp_preview_prefix,
                      "missing_manifest_numbers": (sorted(NUMBERS - numbered_instruments)
                                                   if args.cgfp_preview_prefix is None else []),
                      "conflicting_versions": len(conflicts)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
