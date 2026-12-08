import inspect

import pytest

from app.main import app
from app.personal_documents import (
    get_personal_user_context,
    list_personal_documents,
    search_personal_documents,
    upload_personal_document,
)


def test_personal_document_routes_are_registered():
    paths = set(app.openapi()["paths"])
    assert "/api/v1/personal-documents" in paths
    assert "/api/v1/personal-documents/search" in paths
    assert "/api/v1/personal-documents/import-zip" in paths
    assert "/api/v1/personal-documents/{document_id}/download" in paths
    assert "/api/v1/personal-documents/{document_id}" in paths


def test_personal_document_identity_is_resolved_from_oidc_not_email_or_tenant():
    source = inspect.getsource(get_personal_user_context)
    assert "principal.issuer" in source
    assert "principal.subject" in source
    assert "WHERE oidc_issuer=$1 AND oidc_subject=$2" in source
    assert "email" not in source.lower().split("where oidc_issuer", 1)[-1]
    assert "app.current_user_id" in source


def test_personal_document_queries_always_filter_by_owner():
    sources = [
        inspect.getsource(list_personal_documents),
        inspect.getsource(search_personal_documents),
        inspect.getsource(upload_personal_document),
    ]
    combined = "\n".join(sources)
    assert "owner_user_id=$1::uuid" in combined
    assert "ctx.user_id" in combined
    assert "scan_status='CLEAN'" in combined
    assert "extraction_status IN ('EXTRACTED','OCR_EXTRACTED')" in combined


def test_personal_document_migration_has_forced_owner_rls_and_no_org_scope():
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[2]
        / "database"
        / "migrations"
        / "028_personal_user_documents.sql"
    ).read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "owner_user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid" in migration
    assert "GRANT SELECT, INSERT, DELETE ON personal_documents TO cfdt_juris_app" in migration
    assert "organization_id" not in migration



def test_personal_zip_import_is_bounded_and_rejects_unsafe_archive_entries():
    from app.personal_documents import import_personal_documents_zip
    source = inspect.getsource(import_personal_documents_zip)
    assert "MAX_ZIP_BYTES" in source
    assert "MAX_ARCHIVE_DOCUMENTS" in source
    assert "MAX_ARCHIVE_UNCOMPRESSED_BYTES" in source
    assert "path.is_absolute()" in source
    assert "part in {\"\", \".\", \"..\"}" in source
    assert "scan_with_clamav" in source
    assert "owner_user_id" in source



def test_personal_zip_import_streams_entries_and_scans_with_bounded_concurrency():
    from app.personal_documents import import_personal_documents_zip
    source = inspect.getsource(import_personal_documents_zip)
    assert "archive.open(info)" in source
    assert "asyncio.to_thread" in source
    assert "asyncio.Semaphore(8)" in source
    assert "MAX_ARCHIVE_DOCUMENTS = 50" in inspect.getsource(__import__("app.personal_documents", fromlist=["MAX_ARCHIVE_DOCUMENTS"]))



def test_personal_documents_are_retrieved_only_with_verified_owner_scope():
    from app.orchestrator import LegalOrchestrator
    from app.personal_documents import search_personal_document_hits
    from app.main import _ai_safe_conversation_history
    import inspect

    source = inspect.getsource(LegalOrchestrator._ask_with_deadline)
    assert "personal_user_id" in source
    assert "owner_user_id=$1::uuid" in inspect.getsource(search_personal_document_hits)
    assert "PERSONAL_DOCUMENT" in source
    assert "claim_eligible" in source
    assert "sources.extend(personal_sources)" in source

    history = _ai_safe_conversation_history([{
        "role": "assistant",
        "content": "Private local document answer",
        "metadata": {
            "contains_local_documents": True,
            "sources": [{"source_type": "PERSONAL_DOCUMENT"}],
        },
    }])
    assert history == []


@pytest.mark.asyncio
async def test_personal_search_batches_all_axes_in_one_owner_scoped_query():
    from app.personal_documents import search_personal_document_hits

    class Connection:
        async def fetch(self, sql, *args):
            calls.append((sql, args))
            return []

    calls = []
    owner = "00000000-0000-0000-0000-000000000001"
    await search_personal_document_hits(Connection(), owner, ["dépôt dossier", "recours administratif"])
    assert len(calls) == 1
    sql, args = calls[0]
    assert "scan_status='CLEAN'" in sql and "extraction_status IN ('EXTRACTED','OCR_EXTRACTED')" in sql
    assert args == (owner, ["dépôt dossier", "recours administratif"], 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("error_name, expected_status", [("MalwareDetected", 422), ("ScannerUnavailable", 503)])
async def test_zip_import_rejects_archive_before_text_extraction(monkeypatch, error_name, expected_status):
    from io import BytesIO
    from types import SimpleNamespace
    import zipfile
    from fastapi import HTTPException, UploadFile
    from app import personal_documents as module

    archive = BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("decision.pdf", b"%PDF-1.4 fake document")
        bundle.writestr("lettre.pdf", b"%PDF-1.4 other document")
    archive.seek(0)
    events = []

    def scan(data, *args):
        events.append("scan")
        if b"other" in data:
            raise getattr(module, error_name)("test failure")
        return SimpleNamespace(engine="test")

    def forbidden(*args, **kwargs):
        pytest.fail("No extraction or storage is allowed before all scans succeed")

    monkeypatch.setattr(module, "scan_with_clamav", scan)
    monkeypatch.setattr(module, "extract_document_text", forbidden)
    monkeypatch.setattr(module, "store_private_file", forbidden)
    with pytest.raises(HTTPException) as exc:
        await module.import_personal_documents_zip(
            file=UploadFile(filename="pieces.zip", file=archive),
            ctx=SimpleNamespace(),
        )
    assert exc.value.status_code == expected_status
    assert len(events) == 2
