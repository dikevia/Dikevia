from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import pytest
from fastapi import HTTPException
from pypdf import PdfReader

from app.config import settings
from app.dossier_export import ODT_MIME, render_legal_dossier_odt
from app.dossier_pdf import render_legal_dossier_pdf
from app.dossiers import build_dossier_content, refresh_dossier_content
from app.main import download_legal_dossier_odt


def test_editable_and_pdf_exports_keep_new_declarations_and_verification_across_refreshes():
    source = {"source_id": "test", "version_id": "v1", "title": "Source synthétique",
              "official_url": "https://example.org/ref?a=1&b=2", "excerpt": "Passage non cité"}
    messages = [{"role": "user", "content": "Déclaration initiale."},
                {"role": "assistant", "content": "Proposition réservée [source:test]", "metadata": {
                    "legal_verification_status": "CONDITIONNEL", "sources": [source]}}]
    saved = build_dossier_content({}, messages, union_workspace=True)
    saved.update(facts_summary="Synthèse éditée", defense_matrix="Objection à vérifier",
                 working_draft="Projet <à relire> & annoter")
    for question in ("La date est contestée.", "Le témoin doit être entendu."):
        messages.append({"role": "user", "content": question})
        saved = refresh_dossier_content(saved, build_dossier_content({}, messages))
    assert saved["initial_question_count"] == 1
    assert saved["facts_summary"] == "Synthèse éditée"
    with ZipFile(BytesIO(render_legal_dossier_odt(saved, "test"))) as archive:
        assert archive.infolist()[0].filename == "mimetype"
        assert archive.infolist()[0].compress_type == ZIP_STORED
        assert archive.read("mimetype").decode() == ODT_MIME
        assert set(archive.namelist()) == {"mimetype", "content.xml", "META-INF/manifest.xml"}
        root = ET.fromstring(archive.read("content.xml"))
        manifest = ET.fromstring(archive.read("META-INF/manifest.xml"))
        assert any("content.xml" in node.attrib.values() for node in manifest)
    odt = "\n".join(root.itertext())
    assert any(node.get("{http://www.w3.org/1999/xlink}href") == source["official_url"] for node in root.iter())
    pdf = "\n".join(p.extract_text() for p in PdfReader(BytesIO(render_legal_dossier_pdf(saved))).pages)
    for text in (odt, pdf):
        for expected in ("Déclarations ajoutées", "CONDITIONNEL", "Version v1", "Sources enregistrées pour cet échange",
                         "date est contestée", "témoin doit être entendu", "Projet <à relire> & annoter", "Synthèse éditée"):
            assert expected in text
        assert "Passage non cité" not in text


@pytest.mark.asyncio
async def test_editable_export_requires_flag_subscription_and_owned_row(monkeypatch):
    from app.main import app, require_syndicate_subscription
    route = next(r for r in app.routes if getattr(r, "endpoint", None) is download_legal_dossier_odt)
    assert require_syndicate_subscription in [dep.call for dep in route.dependant.dependencies]
    org, owner, conversation = (str(uuid4()) for _ in range(3))
    class OwnedRows:
        calls = 0

        async def fetchrow(self, sql, *args):
            self.calls += 1
            assert "organization_id=$2::uuid AND user_id=$3::uuid" in sql
            if args != (conversation, org, owner):
                return None
            now = datetime.now(timezone.utc)
            return {"id": uuid4(), "created_at": now, "updated_at": now, "content": {"status": "EN_REVISION"}}

    ctx = SimpleNamespace(organization_id=org, user_id=owner, conn=OwnedRows())
    monkeypatch.setattr(settings, "juris_union_dossier_workspace_enabled", False)
    with pytest.raises(HTTPException) as exc:
        await download_legal_dossier_odt(conversation, ctx)
    assert exc.value.status_code == 409 and ctx.conn.calls == 0
    monkeypatch.setattr(settings, "juris_union_dossier_workspace_enabled", True)
    response = await download_legal_dossier_odt(conversation, ctx)
    assert response.media_type == ODT_MIME
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-disposition"].endswith('.odt"')
    for field in ("organization_id", "user_id"):
        foreign = SimpleNamespace(**{**vars(ctx), field: str(uuid4())})
        with pytest.raises(HTTPException) as exc:
            await download_legal_dossier_odt(conversation, foreign)
        assert exc.value.status_code == 404
