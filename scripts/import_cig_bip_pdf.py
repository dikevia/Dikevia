"""Index CIG BIP PDFs; private-test mode never asserts commercial reuse rights."""
import argparse
import asyncio
import hashlib
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
from app.legal_corpus import clean_text, split_text, upsert_legal_document  # noqa: E402
from import_service_public_to_legal_corpus import validate_ingest_dsn  # noqa: E402
import fitz  # noqa: E402

def prepare(path):
    items = []
    seen = set()
    with zipfile.ZipFile(path) as archive:
        entries = [x for x in archive.infolist() if not x.is_dir()]
        if len(entries) != 100 or sum(x.file_size for x in entries) > 200 * 1024**2:
            raise ValueError("Unexpected archive inventory")
        for entry in entries:
            if not entry.filename.lower().endswith(".pdf") or entry.file_size > 30 * 1024**2:
                raise ValueError("Unexpected archive member")
            raw = archive.read(entry)
            digest = hashlib.sha256(raw).hexdigest()
            if digest in seen:
                raise ValueError("Duplicate PDF")
            seen.add(digest)
            with fitz.open(stream=raw, filetype="pdf") as pdf:
                if pdf.needs_pass or len(pdf) > 2000:
                    raise ValueError("Unsupported PDF")
                pages = [clean_text(p.get_text() or "") for p in pdf]
                title = str((pdf.metadata or {}).get("title") or Path(entry.filename).stem)
            if not pages or not all(pages):
                raise ValueError("Missing page text: " + entry.filename)
            items.append((dict(source_type="INSTITUTIONAL_GUIDANCE",
                source_key="CIG_PETITE_COURONNE", source_id="BIP:"+digest,
                title=title[:1000], document_kind="PROFESSIONAL_GUIDANCE",
                jurisdiction="FPT", publisher="CIG Petite Couronne",
                status="UNKNOWN", source_status="IMPORTED_UNVERIFIED",
                version_key=digest, version_status="UNKNOWN",
                full_text="\n\n".join(pages),
                raw_metadata=dict(source_id="cig-petite-couronne",
                    filename=entry.filename, pdf_sha256=digest, page_count=len(pages),
                    corpus_role="PROFESSIONAL_GUIDANCE_NOT_PRIMARY_LEGAL_AUTHORITY"),
                raw_version_payload=dict(pdf_sha256=digest)), pages))
    return items

async def apply(items, dsn, *, private_test_only=False):
    import asyncpg
    validate_ingest_dsn(dsn)
    conn = await asyncpg.connect(dsn, command_timeout=180)
    try:
        async with conn.transaction():
            policy = await conn.fetchrow("SELECT * FROM legal_source_registry WHERE source_key='CIG_PETITE_COURONNE'")
            if not policy or not policy["full_text_ingestion_allowed"] or not policy["metadata_ingestion_allowed"]:
                raise ValueError("CIG registry does not permit import")
            if not private_test_only and (
                policy["verification_status"] != "VERIFIED" or not policy["commercial_reuse_allowed"]
            ):
                raise ValueError("Commercial CIG import requires verified source rights and commercial reuse permission")
            for item, pages in items:
                if private_test_only:
                    # Repeated cold starts must not erase already-indexed passages
                    # (or their eventual embeddings) for an unchanged PDF.
                    previous = await conn.fetchrow("""
                        SELECT EXISTS (
                            SELECT 1 FROM legal_documents d
                            JOIN legal_document_versions v ON v.document_id=d.id
                            JOIN legal_chunks c ON c.version_id=v.id
                            WHERE d.source_type=$1 AND d.source_id=$2
                              AND v.version_key=$3
                              AND d.raw_metadata ->> 'private_test_only'='true'
                        ) AS already_imported
                    """, item["source_type"], item["source_id"], item["version_key"])
                    if previous and previous["already_imported"]:
                        continue
                    item["raw_metadata"].update(
                        source_registry_status="CONDITIONAL",
                        reuse_status="PRIVATE_TEST_NOT_VERIFIED",
                        private_test_only=True,
                        ingest_scope="PRIVATE_FOUNDER_TEST_ONLY",
                    )
                else:
                    item["raw_metadata"].update(source_registry_status="REUSE_APPROVED", reuse_status="REUSE_APPROVED")
                result = await upsert_legal_document(conn, item, private_test_only=private_test_only)
                version = UUID(result["version_id"])
                await conn.execute("DELETE FROM legal_chunks WHERE version_id=$1", version)
                ordinal = 0
                for page, content in enumerate(pages, 1):
                    for chunk in split_text(content):
                        await conn.execute("INSERT INTO legal_chunks(version_id,ordinal,anchor,content_kind,content) VALUES($1,$2,$3,'FULL_TEXT',$4)", version, ordinal, f"page:{page}", chunk)
                        ordinal += 1
                print(json.dumps({"source_id":item["source_id"],"chunks":ordinal}))
    finally:
        await conn.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT / "ZipFile_20261130_232628.zip")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-resource-reuse", action="store_true")
    parser.add_argument("--private-test-only", action="store_true", help="Private founder test; does not certify reuse rights")
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("limit must be 1..100")
    items = prepare(args.archive)
    print(json.dumps({"documents":len(items),"pages":sum(len(p) for _,p in items),"selected":args.limit,"apply":args.apply}))
    if args.apply:
        if not args.private_test_only and not args.confirm_resource_reuse:
            parser.error("Individual resource reuse approval required")
        asyncio.run(apply(items[:args.limit], os.environ["LEGAL_CORPUS_INGEST_DATABASE_URL"],
            private_test_only=args.private_test_only))

if __name__ == "__main__":
    main()
