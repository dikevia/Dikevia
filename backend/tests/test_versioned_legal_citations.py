import hashlib
import os
import uuid

import pytest

from app.legal_reference_graph import version_citation_keys


def test_version_keys_require_hash_and_public_reuse_policy():
    text = "Introduction. " + "x" * 2500 + " Article L612-1 du CGFP."
    source = {
        "source_id": "guide", "source_type": "INSTITUTIONAL_GUIDANCE",
        "source_registry_status": "CONDITIONAL",
        "source_full_text_ingestion_allowed": True,
        "raw_metadata": {"source_registry_status": "APPROVED", "reuse_status": "REUSE_APPROVED"},
        "full_text": text, "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    assert version_citation_keys(source) == (("CGFP_ARTICLE", "L612-1"),)
    for patch in (
        {"source_registry_status": "RESTRICTED"},
        {"source_full_text_ingestion_allowed": False},
        {"text_sha256": "a" * 64}, {"full_text": text + " modifié"},
        {"raw_metadata": {"private_test_only": True}},
        {"raw_payload": {"private_test_only": True}},
        {"source_type": "LOCAL_COLLECTIVITY_DOCUMENT"},
    ):
        assert version_citation_keys({**source, **patch}) == ()


@pytest.mark.asyncio
@pytest.mark.skipif(not (os.getenv("TEST_DATABASE_ADMIN_URL") and os.getenv("TEST_DATABASE_URL")),
                    reason="Disposable PostgreSQL test URLs required")
async def test_version_citations_runtime_cannot_write_or_read_private_or_stale_edges():
    import asyncpg

    admin = await asyncpg.connect(os.environ["TEST_DATABASE_ADMIN_URL"])
    runtime = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
    documents, versions = [uuid.uuid4() for _ in range(3)], [uuid.uuid4() for _ in range(3)]
    digest = hashlib.sha256(b"Article L612-1 du CGFP.").hexdigest()
    try:
        for index, (doc, version) in enumerate(zip(documents, versions)):
            await admin.execute("""
                INSERT INTO legal_documents(id,source_type,source_id,source_key,title,document_kind,raw_metadata)
                VALUES($1,'LEGIFRANCE_LEGI',$2,'LEGIFRANCE_PISTE','Test graph','CODE',$3::jsonb)
            """, doc, str(doc), '{"private_test_only":true}' if index == 1 else '{}')
            await admin.execute("""
                INSERT INTO legal_document_versions(id,document_id,version_key,full_text,text_sha256)
                VALUES($1,$2,'test','Article L612-1 du CGFP.',$3)
            """, version, doc, digest)
            await admin.execute("""
                INSERT INTO legal_version_citations(origin_version_id,origin_text_sha256,target_kind,target_key)
                VALUES($1,$2,'CGFP_ARTICLE','L612-1')
            """, version, "b" * 64 if index == 2 else digest)
        rows = await runtime.fetch("""
            SELECT origin_version_id FROM legal_version_citations WHERE origin_version_id=ANY($1::uuid[])
        """, versions)
        assert [row["origin_version_id"] for row in rows] == [versions[0]]
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await runtime.execute("""
                INSERT INTO legal_version_citations(origin_version_id,origin_text_sha256,target_kind,target_key)
                VALUES($1,$2,'CGFP_ARTICLE','L612-2')
            """, versions[0], digest)
        assert await admin.fetchval("SELECT has_table_privilege('cfdt_juris_ingest','legal_version_citations','INSERT')")
        await admin.execute("UPDATE legal_document_versions SET text_sha256=$2 WHERE id=$1", versions[0], "c"*64)
        assert await runtime.fetchval("""
            SELECT count(*) FROM legal_version_citations WHERE origin_version_id=ANY($1::uuid[])
        """, versions) == 0
    finally:
        await admin.execute("DELETE FROM legal_documents WHERE id=ANY($1::uuid[])", documents)
        await runtime.close()
        await admin.close()
