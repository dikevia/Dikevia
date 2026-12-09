from datetime import date
import pytest

from app.legal_corpus import (clean_text, sha256_text, split_text, temporal_status, safe_official_url,
                              expand_legal_query, select_multi_source_chunks)
from app.legal_assurance import classify_legal_source, validate_claim_evidence
from app.legal_ingestion import parse_circulaires_xml
from app.legifrance import LegifranceConnector


def test_rqth_question_expands_permanent_corpus_query_to_primary_legal_sources():
    variants = expand_legal_query(
        "J'ai une reconnaissance RQTH, puis-je demander un aménagement de poste ?"
    )
    assert variants[0].startswith("J'ai une reconnaissance RQTH")
    assert any("L131-8" in variant for variant in variants)
    assert any("85-603" in variant and "24" in variant for variant in variants)


def test_unverified_fallback_displays_relevant_leads_without_claiming_validation():
    from app.orchestrator import _fallback_sources_for_display

    sources = [
        {
            "source_id": "official-current",
            "source_type": "LEGIFRANCE_LODA",
            "research_axis_relevant": True,
            "analysis_eligible": True,
            "citation_integrity": {"valid": True},
        },
        {
            "source_id": "cgfp-snapshot",
            "source_type": "CGFP_SNAPSHOT",
            "research_axis_relevant": True,
            "analysis_eligible": False,
            "citation_integrity": {"valid": False},
            "verification_status": "SNAPSHOT_NOT_LIVE_VERIFIED",
        },
        {
            "source_id": "repealed-version",
            "source_type": "LEGIFRANCE_LEGI",
            "research_axis_relevant": True,
            "analysis_eligible": False,
            "version_status": "REPEALED",
        },
        {
            "source_id": "unrelated",
            "source_type": "LEGIFRANCE_LODA",
            "research_axis_relevant": False,
        },
    ]

    selected = _fallback_sources_for_display(sources)

    assert [source["source_id"] for source in selected] == [
        "official-current", "cgfp-snapshot", "repealed-version",
    ]
    assert selected[1]["verification_status"] == "SNAPSHOT_NOT_LIVE_VERIFIED"
    assert selected[2]["version_status"] == "REPEALED"


def test_split_text_keeps_all_text_and_overlap():
    text = ("A paragraph.\n" * 900).strip()
    chunks = split_text(text, size=1000, overlap=100)
    assert len(chunks) > 1
    assert all(chunks)
    assert chunks[0][-100:] in chunks[1]


def test_clean_text_and_hash_are_deterministic():
    assert clean_text("<p>Bonjour&nbsp;monde</p>") == "Bonjour monde"
    assert sha256_text("juris") == sha256_text("juris")
    assert sha256_text("juris") != sha256_text("JURIS")


def test_short_definition_questions_use_deterministic_research_without_llm_planning():
    from app.orchestrator import _is_simple_definition_question

    assert _is_simple_definition_question("C'est quoi la NBI ?")
    assert _is_simple_definition_question("C'est quoi l'IFSE ?")
    assert _is_simple_definition_question("Qu'est-ce que le RIFSEEP ?")
    assert _is_simple_definition_question("Qu'est-ce qu'une NBI ?")
    assert _is_simple_definition_question("Que signifie la NBI ?")
    assert not _is_simple_definition_question("Ai-je droit à la NBI dans ma situation ?")
    assert not _is_simple_definition_question("Comment contester un refus de NBI ?")
    assert not _is_simple_definition_question("C'est quoi la NBI et comment la faire reconnaître dans mon cas ?")


def test_ifse_definition_prompt_requires_territorial_scope_and_explanation():
    from app.ai_provider import SYSTEM_PROMPT

    assert "Pour l'IFSE" in SYSTEM_PROMPT
    assert "décret n° 91-875" in SYSTEM_PROMPT
    assert "délibération locale" in SYSTEM_PROMPT
    assert "ne te contente pas d'énumérer des références" in SYSTEM_PROMPT


def test_integrated_answer_renderer_weaves_verified_claims_into_prose():
    from app.orchestrator import _render_integrated_claims

    answer, source_titles = _render_integrated_claims([
        {"text": "Le CGFP pose le principe applicable.", "source_id": "cgfp-v1",
         "source_title": "CGFP — article L1", "axis": "Cadre juridique"},
        {"text": "Le décret précise les conditions de mise en œuvre.", "source_id": "decret-v1",
         "source_title": "Décret n° 1", "axis": "Cadre juridique"},
        {"text": "La jurisprudence éclaire l'interprétation de ces conditions.",
         "source_id": "case-v1", "source_title": "Conseil d'État", "axis": "Portée jurisprudentielle"},
    ])

    paragraphs = answer.split("\n\n")
    assert len(paragraphs) == 2
    assert "Le CGFP pose le principe applicable. [source:cgfp-v1] Le décret précise" in paragraphs[0]
    assert "[source:decret-v1]" in paragraphs[0]
    assert "La jurisprudence éclaire" in paragraphs[1]
    assert "[source:case-v1]" in paragraphs[1]
    assert "Textes et références à consulter" not in answer
    assert source_titles == {
        "cgfp-v1": "CGFP — article L1",
        "decret-v1": "Décret n° 1",
        "case-v1": "Conseil d'État",
    }


def test_multi_source_selection_reserves_cgfp_decree_and_case_law_when_available():
    results_by_query = [
        [
            {"source_id": "code-1", "version_id": "v-code-1", "source_type": "LEGIFRANCE_LEGI", "document_kind": "CODE"},
            {"source_id": "code-2", "version_id": "v-code-2", "source_type": "LEGIFRANCE_LEGI", "document_kind": "CODE"},
            {"source_id": "decree-1", "version_id": "v-decree-1", "source_type": "LEGIFRANCE_LODA", "document_kind": "DECREE"},
        ],
        [
            {"source_id": "decree-2", "version_id": "v-decree-2", "source_type": "LEGIFRANCE_LODA", "document_kind": "DECREE"},
            {"source_id": "case-1", "version_id": "v-case-1", "source_type": "LEGIFRANCE_CETAT", "document_kind": "ADMIN_CASELAW"},
        ],
    ]

    selected = select_multi_source_chunks(results_by_query, limit=4)
    families = {
        ("CGFP" if item["document_kind"] == "CODE" else
         "REGULATORY" if item["document_kind"] == "DECREE" else
         "JURISPRUDENCE" if item["document_kind"] == "ADMIN_CASELAW" else "OTHER")
        for item in selected
    }
    assert {"CGFP", "REGULATORY", "JURISPRUDENCE"} <= families
    assert len({item["version_id"] for item in selected}) == len(selected)


def test_date_filtered_version_requires_matching_consulted_and_stored_ids():
    requested = date(2025, 1, 1)
    payload = {
        "requested_date": "2025-01-01",
        "date_filter": "DATE_VERSION",
        "matching_consulted_id": "LEGITEXT000000000099",
    }
    assert temporal_status(
        None, None, requested, "DECREE", raw_payload=payload,
        version_status="UNKNOWN",
    ) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(
        None, None, requested, "DECREE", raw_payload=payload,
        version_status="UNKNOWN", source_version_id="LEGITEXT000000000100",
    ) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(
        None, None, requested, "DECREE", raw_payload=payload,
        version_status="UNKNOWN", source_version_id="LEGITEXT000000000099",
    ) == "VERSION_RETRIEVED_AT_REQUESTED_DATE"


def test_temporal_status_is_conservative_when_dates_missing():
    requested = date(2025, 1, 1)
    assert temporal_status(date(2024, 1, 1), date(2025, 1, 1), requested) == "IN_FORCE_ON_REQUESTED_DATE"
    assert temporal_status(date(2025, 2, 1), None, requested) == "NOT_YET_EFFECTIVE"
    assert temporal_status(None, None, requested) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(None, None, requested, "DECREE", version_status="REPEALED") == "NO_LONGER_IN_FORCE"
    assert temporal_status(None, None, requested, "CODE", raw_payload={"temporal_scope": "CURRENT_CODE_SNAPSHOT"}, version_status="IN_FORCE") == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(None, None, requested, "ADMIN_CASELAW", date(2024, 6, 1)) == "DECISION_AVAILABLE_BY_REQUESTED_DATE"
    assert temporal_status(None, None, requested, "ADMIN_CASELAW", date(2025, 6, 1)) == "DECISION_POSTERIOR_TO_REQUESTED_DATE"
    assert temporal_status(None, None, requested, "DECREE", raw_payload={"requested_date": "2025-01-01"}, version_status="IN_FORCE") == "IN_FORCE_ON_REQUESTED_DATE"
    assert temporal_status(None, None, requested, "DECREE", raw_payload='{"requested_date":"2025-01-01"}', version_status="IN_FORCE") == "IN_FORCE_ON_REQUESTED_DATE"
    assert temporal_status(
        None, None, requested, "DECREE",
        raw_payload={"requested_date": "2024-12-31"}, version_status="IN_FORCE",
    ) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(
        None, None, requested, "DECREE",
        raw_payload={
            "requested_date": "2024-12-31",
            "date_filter": "DATE_VERSION",
            "matching_consulted_id": "LEGITEXT000000000099",
        },
        version_status="UNKNOWN", source_version_id="LEGITEXT000000000099",
    ) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(
        date(2024, 1, 1), date(2025, 12, 31), requested,
        "DECREE", version_status="UNKNOWN",
    ) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(
        date(2024, 1, 1), date(2025, 12, 31), requested,
        "LAW", version_status="UNKNOWN",
    ) == "TEMPORAL_SCOPE_INCOMPLETE"
    assert temporal_status(
        date(2024, 1, 1), date(2025, 12, 31), requested,
        "DECREE", version_status="IN_FORCE",
    ) == "IN_FORCE_ON_REQUESTED_DATE"


def test_guidance_sources_are_context_only_and_never_ground_legal_claims():
    for source in (
        {"source_type": "SERVICE_PUBLIC_PART", "document_kind": "ADMIN_GUIDANCE"},
        {"source_type": "INSTITUTIONAL_GUIDANCE", "document_kind": "PROFESSIONAL_GUIDANCE"},
    ):
        result = classify_legal_source({
            **source, "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        })
        assert result["normative"] is False
        assert result["claim_eligible"] is False
        assert result["usable_for_conclusion"] is False
        assert result["reference_role"] == "NON_NORMATIVE_CONTEXT_ONLY"

    guide = {
        "source_type": "SERVICE_PUBLIC_PART", "source_id": "service-public:F123",
        "title": "Fiche d'information", "excerpt": "Les agents peuvent consulter les informations relatives à leur congé.",
        "content_kind": "FULL_TEXT", "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "general_info_eligible": True, "citation_integrity": {"valid": True},
        "official_source": True, "claim_eligible": False,
        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY",
    }
    result = validate_claim_evidence({
        "claims": [{
            "text": "Les agents peuvent consulter les informations relatives à leur congé.",
            "source_id": "service-public:F123",
            "quote": "Les agents peuvent consulter les informations relatives à leur congé.",
        }]
    }, [guide])
    assert result["valid"] is False
    assert result["claims"] == []


def test_institutional_guidance_preserves_union_identity_and_non_normative_label():
    union = classify_legal_source({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "document_kind": "ADMIN_GUIDANCE",
        "publisher": "Fédération CFDT Interco",
        "raw_metadata": {
            "source_id": "cfdt-interco",
            "authority_level": "TRADE_UNION_POSITION",
        },
    })
    assert union["publisher_type"] == "TRADE_UNION"
    assert union["authority_level"] == "PROFESSIONAL_GUIDANCE"
    assert union["source_family_label"] == "Doctrine syndicale — non normative"
    assert union["normative"] is False
    assert union["claim_eligible"] is False
    assert union["usable_for_conclusion"] is False
    assert union["reference_role"] == "NON_NORMATIVE_CONTEXT_ONLY"


def test_dgafp_guidance_remains_official_but_non_normative():
    source = classify_legal_source({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "document_kind": "ADMIN_GUIDANCE",
        "publisher": "Direction générale de l'administration et de la fonction publique",
        "raw_metadata": {
            "source_id": "dgafp",
            "authority_level": "OFFICIAL_ADMIN_GUIDANCE",
        },
    })
    assert source["publisher_type"] == "PUBLIC_ADMINISTRATION"
    assert source["authority_level"] == "OFFICIAL_ADMIN_GUIDANCE"
    assert source["normative"] is False
    assert source["claim_eligible"] is False
    assert source["usable_for_conclusion"] is False
    assert source["reference_role"] == "NON_NORMATIVE_CONTEXT_ONLY"


def test_imported_cgfp_snapshot_can_support_bounded_general_claim_with_provenance():
    source = {
        "source_type": "CGFP_SNAPSHOT", "source_id": "CGFP:article:L1234-1",
        "title": "Code général de la fonction publique — article L1234-1",
        "article": "L1234-1",
        "excerpt": "Le présent article fixe les dispositions applicables aux agents publics concernés.",
        "content_kind": "FULL_TEXT", "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "general_info_eligible": True, "citation_integrity": {"valid": True},
        "reference_role": "CGFP_SNAPSHOT_FALLBACK_EVIDENCE",
        "public_service_scope": "FPT",
        "snapshot_modified_at": "2026-10-31",
        "snapshot_verification_status": "SNAPSHOT_NOT_LIVE_VERIFIED",
        "source_status": "IMPORTED_UNVERIFIED",
    }
    result = validate_claim_evidence({
        "claims": [{
            "text": "L'article L1234-1 fixe les dispositions applicables aux agents publics concernés.",
            "source_id": "CGFP:article:L1234-1",
            "quote": "Le présent article fixe les dispositions applicables aux agents publics concernés.",
        }]
    }, [source])
    assert result["valid"] is True
    assert result["claims"][0]["source_id"] == "CGFP:article:L1234-1"


def test_only_allowlisted_public_legal_and_institutional_source_urls_are_kept():
    assert safe_official_url("https://www.legifrance.gouv.fr/loda/id/LEGITEXT000000000000")
    assert safe_official_url("https://opendata.justice-administrative.fr/")
    assert safe_official_url("https://www.service-public.gouv.fr/particuliers/vosdroits/F123")
    assert safe_official_url("https://www.data.gouv.fr/datasets/example")
    assert safe_official_url("https://www.fonction-publique.gouv.fr/")
    assert safe_official_url("https://www.collectivites-locales.gouv.fr/")
    assert safe_official_url("https://www.cnfpt.fr/")
    assert safe_official_url("https://wikiterritorial.cnfpt.fr/")
    assert safe_official_url("https://info.gouv.fr/")
    assert safe_official_url("https://www.cdg35.fr/")
    assert safe_official_url("https://www.cdg44.fr/")
    assert safe_official_url("https://www.cdg59.fr/")
    assert safe_official_url("https://www.cdg69.fr/")
    assert safe_official_url("https://www.cig929394.fr/")
    assert safe_official_url("https://www.cdg35.bzh/")
    assert safe_official_url("https://uffa.cfdt.fr/")
    assert safe_official_url("https://www.cfdt-interco31.fr/")
    assert safe_official_url("https://cfdtinterco35.fr/")
    assert safe_official_url("https://www.cgtservicespublics.fr/")
    assert safe_official_url("https://interco.cfdt.fr/")
    assert safe_official_url("https://www.cgtetat.fr/")
    assert safe_official_url("https://sante.cgt.fr/")
    assert safe_official_url("https://www.fo-fonctionnaires.fr/")
    assert safe_official_url("https://www.cftc.fr/")
    assert safe_official_url("https://ledecodeur.cftc.fr/")
    assert safe_official_url("https://www.unsa-fp.org/")
    assert safe_official_url("https://fonctionpublique.solidaires.org/")
    assert safe_official_url("https://evil.example/legifrance") is None
    assert safe_official_url("https://service-public.gouv.fr.evil.example/") is None
    assert safe_official_url("https://cdg59.fr.evil.example/") is None
    assert safe_official_url("https://user@www.cnfpt.fr/") is None
    assert safe_official_url("https://www.cnfpt.fr:8443/") is None
    assert safe_official_url("http://legifrance.gouv.fr") is None


def test_parse_dila_circular_metadata_and_optional_body():
    xml = b'''<?xml version="1.0" encoding="UTF-8"?>
    <CIRCULAIRES><CIRCULAIRE><ID>circulaire-2026-001</ID>
    <TITRE>Organisation du temps de travail</TITRE><NOR>TFPF2600001C</NOR>
    <DATE_SIGNATURE>2026-02-01</DATE_SIGNATURE>
    <URL>https://www.legifrance.gouv.fr/circulaire/id/123</URL>
    </CIRCULAIRE></CIRCULAIRES>'''
    items = parse_circulaires_xml(xml)
    assert len(items) == 1
    assert items[0]["source_type"] == "DILA_CIRCULAIRES"
    assert items[0]["official_number"] == "TFPF2600001C"
    assert items[0]["source_status"] == "IMPORTED_UNVERIFIED"
    assert items[0]["full_text"] == ""
    assert items[0]["valid_from"] is None


def test_parse_dila_rejects_doctype():
    with pytest.raises(ValueError):
        parse_circulaires_xml(b'<!DOCTYPE x [<!ENTITY y "z">]><x/>')


@pytest.mark.asyncio
async def test_loda_search_uses_official_search_then_consult_workflow(monkeypatch):
    connector = LegifranceConnector()
    calls = []

    async def fake_request(method, path, *, json_body=None):
        calls.append((path, json_body))
        if path == "/search":
            return {"results": [{"id": "LEGITEXT000000000001", "titre": "Décret relatif à la FPT",
                "nor": "TFPF2600001D", "etat": "VIGUEUR", "dateDebut": "2024-01-01", "dateFin": "2027-01-01"}]}
        return {"text": {"id": "LEGITEXT000000000001", "texte": "<p>Texte officiel complet du décret relatif à la fonction publique territoriale et aux agents territoriaux de la fonction publique.</p>"}}

    monkeypatch.setattr(connector, "_request", fake_request)
    results = await connector.search_regulatory_texts("fonction publique territoriale", date(2026, 1, 1), 5)
    assert len(results) == 1
    assert results[0]["source_id"] == "LEGITEXT000000000001"
    assert results[0]["source_status"] == "OFFICIAL_TEXT_ID_VERIFIED"
    assert results[0]["full_text"].startswith("Texte officiel")
    assert calls[0][0] == "/search"
    assert calls[0][1]["fond"] == "LODA_DATE"
    assert calls[0][1]["recherche"]["filtres"][0]["facette"] == "DATE_VERSION"
    assert calls[1][0] == "/consult/legiPart"
    assert calls[1][1]["textId"] == "LEGITEXT000000000001"
    assert calls[1][1]["date"] == connector._date_epoch_ms(date(2026, 1, 1))

@pytest.mark.asyncio
async def test_upsert_persists_text_as_fulltext_chunks_and_hash():
    from uuid import uuid4
    from app.legal_corpus import upsert_legal_document

    class FakeConn:
        def __init__(self):
            self.calls = []
        async def fetchrow(self, query, *args):
            self.calls.append((query, args))
            if "FROM legal_source_registry" in query:
                return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}
            return {"id": uuid4()}
        async def execute(self, query, *args):
            self.calls.append((query, args))

    conn = FakeConn()
    result = await upsert_legal_document(conn, {
        "source_type": "LEGIFRANCE_LODA", "source_id": "LEGITEXT000000000001",
        "title": "Décret test", "document_kind": "DECREE",
        "official_url": "https://www.legifrance.gouv.fr/loda/id/LEGITEXT000000000001",
        "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
        "full_text": "Texte intégral officiel de test. " * 10,
        "valid_from": date(2024, 1, 1), "valid_to": date(2027, 1, 1),
        "version_key": "v2024", "version_status": "IN_FORCE",
    })
    assert result["text_imported"] is True
    assert result["chunks"] >= 1
    import json
    chunk_insert = next(call for call in conn.calls if "INSERT INTO legal_chunks" in call[0])
    chunks = json.loads(chunk_insert[1][1])
    assert chunks and all(chunk["content_kind"] == "FULL_TEXT" for chunk in chunks)
    assert "ON CONFLICT(version_id,ordinal) DO NOTHING" in chunk_insert[0]
    chunk_delete = next(call for call in conn.calls if "DELETE FROM legal_chunks" in call[0])
    assert "expected.content=c.content" in chunk_delete[0]
    assert "expected.anchor IS NOT DISTINCT FROM c.anchor" in chunk_delete[0]
    assert json.loads(chunk_delete[1][1]) == chunks


@pytest.mark.asyncio
async def test_search_marks_unknown_temporal_range_as_incomplete():
    from app.legal_corpus import search_legal_corpus
    full_text = "Texte intégral officiel conservé et contrôlé par son empreinte SHA-256."
    class FakeConn:
        query = ""
        async def fetch(self, sql, *args):
            self.query = sql
            return [{"document_id": "d", "version_id": "v", "source_type": "LEGIFRANCE_LODA",
                "source_id": "LEGITEXT000000000001", "title": "Décret test", "document_kind": "DECREE",
                "official_number": "2024-100", "jurisdiction": None,
                "official_url": "https://www.legifrance.gouv.fr/loda/id/LEGITEXT000000000001",
                "signature_date": None, "publication_date": None, "document_status": "UNKNOWN",
                "source_status": "OFFICIAL_TEXT_ID_VERIFIED", "raw_metadata": '{"publication_code":"B"}',
                "valid_from": None, "valid_to": None,
                "version_status": "UNKNOWN", "full_text": full_text,
                "text_sha256": sha256_text(full_text), "anchor": None, "content": full_text,
                "content_kind": "FULL_TEXT", "rank": 0.5}]
    conn = FakeConn()
    result = await search_legal_corpus(conn, "decret fonction publique", date(2026, 1, 1))
    assert "c.content_kind='FULL_TEXT'" in conn.query
    assert "final_chunk" not in conn.query
    assert "selected_passages" in conn.query
    assert result[0]["temporal_status"] == "TEMPORAL_SCOPE_INCOMPLETE"
    assert result[0]["citation_integrity"]["text_hash_verified"] is True
    assert result[0]["citation_integrity"]["valid"] is True
    assert result[0]["raw_metadata"]["publication_code"] == "B"


def test_ai_authority_references_must_exist_in_retrieved_sources():
    from app.ai_provider import answer_references_are_grounded
    assert answer_references_are_grounded("Le décret n° 2024-100 est pertinent.", set(), {"2024-100"})
    assert not answer_references_are_grounded("Le décret n° 2024-999 est pertinent.", set(), {"2024-100"})


def test_production_requires_distinct_ingestion_database_role():
    from app.config import Settings, validate_runtime_configuration
    base = dict(app_env="production", oidc_provider="auth0", oidc_client_id="test-auth0-client", oidc_authorization_audience="cfdt-juris-api", oidc_identity_compat_issuer="https://legacy-issuer.example", oidc_identity_subject_prefix="auth0|", database_url="postgresql://cfdt_juris_app:app@db/cfdt_juris",
        oidc_issuer="https://id.example", oidc_audience="cfdt-juris-api",
        oidc_jwks_url="https://id.example/jwks", cors_origins="https://juris.example",
        aws_endpoint_url_s3="https://storage.example", aws_region="us-east-2",
        aws_access_key_id="test-access", aws_secret_access_key="test-secret",
        document_storage_bucket="cfdt-juris-documents",
        platform_admin_database_url="postgresql://cfdt_juris_platform_admin:platform@db/cfdt_juris")
    with pytest.raises(RuntimeError, match="LEGAL_CORPUS_INGEST_DATABASE_URL"):
        validate_runtime_configuration(Settings(**base))
    with pytest.raises(RuntimeError, match="rôle PostgreSQL dédié"):
        validate_runtime_configuration(Settings(**base,
            legal_corpus_ingest_database_url="postgresql://cfdt_juris_app:app@db/cfdt_juris"))
    validate_runtime_configuration(Settings(**base,
        legal_corpus_ingest_database_url="postgresql://cfdt_juris_ingest:ingest@db/cfdt_juris"))



@pytest.mark.asyncio
async def test_loda_consult_rejects_mismatched_identifier_and_short_text():
    connector = LegifranceConnector()

    async def fake_request(method, path, *, json_body=None):
        if path == "/search":
            return {"results": [{"id": "LEGITEXT000000000001", "titre": "Décret test"}]}
        return {"text": {
            "id": "LEGITEXT000000000002",
            "texte": "Texte trop court."
        }}

    connector._request = fake_request
    assert await connector.search_regulatory_texts(
        "décret fonction publique", date(2024, 1, 1), limit=3
    ) == []



@pytest.mark.asyncio
async def test_loda_date_filtered_consult_preserves_unknown_status_and_marks_retrieved_version():
    connector = LegifranceConnector()

    async def fake_request(method, path, *, json_body=None):
        if path == "/search":
            return {"results": [{"id": "LEGITEXT000000000099", "titre": "Décret de test"}]}
        return {"text": {
            "id": "LEGITEXT000000000099",
            "texte": "Texte officiel du décret applicable à la date demandée. " * 4,
        }}

    connector._request = fake_request
    result = await connector.search_regulatory_texts(
        "décret fonction publique", date(2024, 6, 1), limit=3
    )
    assert len(result) == 1
    assert result[0]["status"] == "UNKNOWN"
    assert result[0]["version_status"] == "UNKNOWN"
    assert result[0]["raw_version_payload"]["date_filter"] == "DATE_VERSION"
    assert temporal_status(
        result[0]["valid_from"], result[0]["valid_to"], date(2024, 6, 1),
        document_kind=result[0]["document_kind"],
        signature_date=result[0]["signature_date"],
        raw_payload=result[0]["raw_version_payload"],
        version_status=result[0]["version_status"],
        source_version_id=result[0]["source_version_id"],
    ) == "VERSION_RETRIEVED_AT_REQUESTED_DATE"
    assert result[0]["raw_version_payload"]["matching_consulted_id"] == "LEGITEXT000000000099"


def test_legal_query_expansion_preserves_original_and_adds_fpt_terms():
    expanded = expand_legal_query("Je ne suis pas payé pour mes heures supplémentaires")
    assert expanded[0] == "Je ne suis pas payé pour mes heures supplémentaires"
    assert "IHTS" in expanded
    assert "indemnités horaires pour travaux supplémentaires" in expanded
    assert len(expanded) <= 6
    assert expand_legal_query("question sans terme juridique connu") == ["question sans terme juridique connu"]


def test_legal_query_expansion_is_accent_and_case_insensitive():
    expanded = expand_legal_query("CONGE MALADIE")
    assert "congé de maladie" in expanded
    assert "CMO" in expanded


@pytest.mark.parametrize(("query", "expected"), [
    ("Je voudrais une mise en disponnibilité", "mise en disponibilité"),
    ("Je pense demander un détachemnet", "détachement"),
    ("Puis-je prendre un congé‑maladie ?", "congé de maladie"),
    ("L’aménagement‑du‑poste est-il possible ?", "CGFP article L131-8"),
])
def test_query_expansion_recovers_legal_spelling_without_replacing_user_query(query, expected):
    variants = expand_legal_query(query)
    assert variants[0] == query
    assert any(expected in variant for variant in variants[1:])


def test_query_expansion_distinguishes_demonstrative_from_savings_account_acronym():
    assert expand_legal_query("Que signifie cet article ?") == ["Que signifie cet article ?"]
    assert "compte épargne temps" in expand_legal_query("Puis-je utiliser mon CET ?")


def test_query_expansion_does_not_guess_at_short_acronyms():
    assert expand_legal_query("Quelles suites pour un RQTF ?") == ["Quelles suites pour un RQTF ?"]


def test_query_expansion_does_not_guess_when_spelling_is_ambiguous(monkeypatch):
    from app import legal_corpus

    monkeypatch.setattr(legal_corpus, "_LEGAL_SPELLING_TERMS", {"abcdefgi", "abcdefgj"})
    assert legal_corpus._single_spelling_variant("abcdefgh") is None

@pytest.mark.asyncio
async def test_search_prioritizes_original_terms_over_fpt_expansions():
    from app.legal_corpus import search_legal_corpus

    class FakeConn:
        query = ""
        args = ()
        async def fetch(self, sql, *args):
            self.query = sql
            self.args = args
            return []

    conn = FakeConn()
    original = "Je ne suis pas payé pour mes heures supplémentaires"
    await search_legal_corpus(conn, original, date(2026, 1, 1))

    assert "2.0 * ts_rank_cd(c.search_vector,st.original_query)" in conn.query
    assert "ts_rank_cd(c.search_vector,st.expansion_query, 1)" in conn.query
    assert "c.search_vector @@ st.original_query" in conn.query
    assert "c.search_vector @@ st.loose_query" in conn.query
    assert "c.search_vector @@ st.expansion_query" in conn.query
    assert conn.args[0] == original
    assert "IHTS" in conn.args[1]
    assert len(conn.args) == 11
    assert conn.args[10] is False  # Topic anchor remains enabled in the baseline.
    assert conn.args[9] is False
    assert conn.args[8] is False
    assert conn.args[3] is None
    assert conn.args[4] == date(2026, 1, 1)
    assert conn.args[5] is None
    assert '"heures supplementaires"' in conn.args[6]


@pytest.mark.asyncio
async def test_corpus_prioritizes_title_matching_confirmed_spelling_without_removing_raw_query():
    from app.legal_corpus import search_legal_corpus

    class CaptureQuery:
        async def fetch(self, sql, *args):
            assert args[0] == "Je voudrais une mise en disponnibilité"
            assert "mise en disponibilité" in args[1]
            assert args[5] == "disponibilite"
            assert "ORDER BY exact_match DESC,spelling_title_match DESC,topic_title_match DESC" in sql
            assert "OR c.search_vector @@ st.loose_query" in sql
            return []

    await search_legal_corpus(CaptureQuery(), "Je voudrais une mise en disponnibilité", date(2026, 12, 2))


def test_saint_etienne_local_sources_require_explicit_city_mention():
    from app.orchestrator import _question_mentions_saint_etienne

    assert _question_mentions_saint_etienne("Quels sont les accords de la ville de Saint-Étienne ?")
    assert _question_mentions_saint_etienne("Pour Saint Etienne, quelle délibération s'applique ?")
    assert _question_mentions_saint_etienne("Les règles de St-Etienne sont-elles applicables ?")
    assert not _question_mentions_saint_etienne("Quelles sont les règles de ma collectivité ?")
    assert not _question_mentions_saint_etienne("Quels sont les droits des agents territoriaux ?")


def test_general_guidance_can_prevent_false_no_source_refusal_without_grounding_legal_claims():
    from app.orchestrator import _is_usable_general_guidance_source
    from app.legal_assurance import classify_legal_source

    source = {
        "source_type": "SERVICE_PUBLIC_PART",
        "source_id": "service-public:F32515",
        "document_kind": "ADMIN_GUIDANCE",
        "content_kind": "FULL_TEXT",
        "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "general_info_eligible": True,
        "citation_integrity": {"valid": True},
        "research_axis_relevant": True,
        "version_status": "UNKNOWN",
    }
    source["legal_assurance"] = classify_legal_source(source)
    assert source["legal_assurance"]["claim_eligible"] is False
    assert source["legal_assurance"]["usable_for_interpretation"] is True
    assert _is_usable_general_guidance_source(source) is True

    # Missing integrity, missing general-information eligibility, or a repealed
    # source must not turn a failed legal search into an apparently usable answer.
    assert _is_usable_general_guidance_source({
        **source, "citation_integrity": {"valid": False},
    }) is False
    assert _is_usable_general_guidance_source({
        **source, "general_info_eligible": False,
    }) is False
    assert _is_usable_general_guidance_source({
        **source, "version_status": "REPEALED",
    }) is False


def test_incomplete_dates_allow_general_information_but_not_verified_conclusion():
    from app.legal_assurance import classify_legal_source, assess_source_set

    source = {
        "source_type": "CGFP_SNAPSHOT",
        "document_kind": "CODE",
        "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "general_info_eligible": True,
        "version_status": "UNKNOWN",
        "source_status": "IMPORTED_UNVERIFIED",
    }
    assurance = classify_legal_source(source)
    assert assurance["usable_for_general_information"] is True
    assert assurance["usable_for_conclusion"] is False
    assessed = assess_source_set([source])
    assert not any("statut temporel" in warning for warning in assessed["warnings"])

    repealed = {**source, "version_status": "REPEALED"}
    assert classify_legal_source(repealed)["usable_for_general_information"] is False


def test_query_expansion_uses_curated_fpt_referential_without_promoting_reference_leads():
    citis = expand_legal_query("CITIS")
    assert citis[0] == "CITIS"
    assert "congé pour invalidité temporaire imputable au service" in citis
    tpt = expand_legal_query("ma demande de TPT")
    assert tpt[0] == "ma demande de TPT"
    assert any("temps partiel pour raison thérapeutique" in item for item in tpt)
    assert len(tpt) <= 8
    assert all("L823-" not in item and "2026-705" not in item for item in tpt)


def test_query_expansion_rejects_invalid_limits():
    with pytest.raises(ValueError):
        expand_legal_query("CITIS", max_variants=0)
    assert expand_legal_query("CITIS", max_variants=1) == ["CITIS"]


@pytest.mark.asyncio
async def test_search_uses_vector_candidates_only_when_a_valid_query_embedding_is_supplied():
    from app.legal_corpus import search_legal_corpus

    class FakeConn:
        query = ""
        args = ()
        async def fetch(self, sql, *args):
            self.query = sql
            self.args = args
            return []

    conn = FakeConn()
    vector = [1.0] + [0.0] * 383
    await search_legal_corpus(conn, "temps partiel thérapeutique", date(2026, 11, 23),
                              limit=6, query_embedding=vector)
    assert "vector_ranked AS" in conn.query
    assert "to_tsquery('french', array_to_string(" in conn.query
    assert "tsvector_to_array(to_tsvector('french',public.unaccent($2)))" in conn.query
    assert "c.embedding_384 <=> $4::vector" in conn.query
    assert conn.args[3].startswith("[1.00000000,")
    assert len(conn.args[3].split(",")) == 384


@pytest.mark.asyncio
async def test_search_rejects_invalid_query_embedding_dimensions_and_non_finite_values():
    from app.legal_corpus import search_legal_corpus

    class FakeConn:
        async def fetch(self, sql, *args):
            raise AssertionError("SQL ne doit pas être exécuté avec un vecteur invalide")

    with pytest.raises(ValueError, match="384 valeurs finies"):
        await search_legal_corpus(FakeConn(), "question juridique", date(2026, 11, 23), query_embedding=[0.1])
    with pytest.raises(ValueError, match="384 valeurs finies"):
        await search_legal_corpus(FakeConn(), "question juridique", date(2026, 11, 23),
                                  query_embedding=[float("nan")] + [0.0] * 383)


def test_ask_request_validates_optional_client_embedding_shape_and_values():
    from app.schemas import AskRequest

    base = {"employer": "NATIONAL", "question": "Question juridique suffisamment longue"}
    model = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"
    valid = AskRequest(**base, query_embedding_model=model, query_embedding=[0.0] * 383 + [1.0])
    assert len(valid.query_embedding) == 384
    assert AskRequest(**base).query_embedding is None
    with pytest.raises(ValueError):
        AskRequest(**base, query_embedding=[0.0] * 383 + [1.0])
    with pytest.raises(ValueError):
        AskRequest(**base, query_embedding_model="unknown/model", query_embedding=[0.0] * 383 + [1.0])
    with pytest.raises(ValueError):
        AskRequest(**base, query_embedding_model=model)
    with pytest.raises(ValueError):
        AskRequest(**base, query_embedding=[0.0] * 383)
    with pytest.raises(ValueError):
        AskRequest(**base, query_embedding=[float("inf")] + [0.0] * 383)
    with pytest.raises(ValueError):
        AskRequest(**base, query_embedding=[0.0] * 384)



def test_source_classification_exposes_authority_publisher_and_union_doctrine():
    from app.legal_assurance import classify_legal_source

    official = classify_legal_source({
        "source_type": "SERVICE_PUBLIC_PART",
        "document_kind": "ADMIN_GUIDANCE",
        "publisher": "Service-Public.gouv.fr / DILA",
    })
    assert official["authority_level"] == "OFFICIAL_ADMIN_GUIDANCE"
    assert official["publisher"] == "Service-Public.gouv.fr / DILA"
    assert official["normative"] is False

    union = classify_legal_source({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "document_kind": "PROFESSIONAL_GUIDANCE",
        "raw_metadata": {
            "source_id": "cfdt-fonctions-publiques",
            "source_name": "CFDT Fonctions publiques",
            "authority_level": "PROFESSIONAL_GUIDANCE",
        },
    })
    assert union["authority_level"] == "PROFESSIONAL_GUIDANCE"
    assert union["publisher"] == "CFDT Fonctions publiques"
    assert union["publisher_type"] == "TRADE_UNION"
    assert union["source_family_label"] == "Doctrine syndicale — non normative"
    assert union["claim_eligible"] is False
    assert union["usable_for_interpretation"] is True


def test_unknown_source_is_not_mislabelled_as_primary_legal_authority():
    from app.legal_assurance import classify_legal_source

    result = classify_legal_source({
        "source_type": "UNRECOGNIZED_SOURCE",
        "document_kind": "OTHER",
        "source_id": "unknown-source-001",
    })
    assert result["authority_level"] == "UNCLASSIFIED"
    assert result["authority_label"] == "Nature et autorité de la source à qualifier"
    assert result["claim_eligible"] is False
    assert result["normative"] is False


def test_official_guidance_keeps_public_administration_publisher_type():
    from app.legal_assurance import classify_legal_source

    result = classify_legal_source({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "document_kind": "PROFESSIONAL_GUIDANCE",
        "raw_metadata": {
            "source_id": "dgafp",
            "source_name": "Direction générale de l'administration et de la fonction publique",
            "authority_level": "OFFICIAL_ADMIN_GUIDANCE",
        },
    })
    assert result["authority_level"] == "OFFICIAL_ADMIN_GUIDANCE"
    assert result["publisher_type"] == "PUBLIC_ADMINISTRATION"
    assert result["source_family_label"] == "Information administrative officielle — non normative"
    assert result["normative"] is False
    assert result["claim_eligible"] is False



def test_institutional_guidance_source_type_cannot_be_promoted_by_document_kind():
    from app.legal_assurance import classify_legal_source

    result = classify_legal_source({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "document_kind": "CODE",
        "source_id": "cnfpt-resource-001",
    })
    assert result["source_family"] == "PROFESSIONAL_GUIDANCE"
    assert result["normative"] is False
    assert result["claim_eligible"] is False


@pytest.mark.parametrize(
    ("document_kind", "expected_authority", "expected_normative"),
    [
        ("CODE", "PRIMARY_LEGAL", True),
        ("LAW", "PRIMARY_LEGAL", True),
        ("DECREE", "PRIMARY_LEGAL", True),
        ("DECRET", "PRIMARY_LEGAL", True),
        ("ORDER", "PRIMARY_LEGAL", True),
        ("ARRETE", "PRIMARY_LEGAL", True),
        ("ADMIN_CASELAW", "JURISPRUDENCE", False),
        ("CIRCULAR", "OFFICIAL_INTERPRETIVE", False),
        ("LOCAL_DELIBERATION", "LOCAL_NORMATIVE", True),
        ("LOCAL_REGULATION", "LOCAL_NORMATIVE", True),
    ],
)
def test_known_legal_document_kinds_receive_correct_authority_level(
    document_kind, expected_authority, expected_normative,
):
    result = classify_legal_source({
        "source_type": "LEGIFRANCE_API" if document_kind in {"CODE", "LAW", "DECREE", "DECRET", "ORDER", "ARRETE"} else "OTHER",
        "document_kind": document_kind,
        "source_id": "authority-test-001",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    })
    assert result["authority_level"] == expected_authority
    assert result["claim_eligible"] is True
    assert result["normative"] is expected_normative


def test_unknown_document_kind_remains_unclassified_and_not_claim_eligible():
    result = classify_legal_source({
        "source_type": "UNRECOGNIZED_SOURCE",
        "document_kind": "UNKNOWN_DOCUMENT_KIND",
        "source_id": "unknown-authority-test",
    })
    assert result["authority_level"] == "UNCLASSIFIED"
    assert result["claim_eligible"] is False
    assert result["normative"] is False


@pytest.mark.parametrize(
    ("source_type", "document_kind", "publisher_type", "expected_authority"),
    [
        ("SERVICE_PUBLIC_PART", "CODE", "PUBLIC_ADMINISTRATION", "OFFICIAL_ADMIN_GUIDANCE"),
        ("INSTITUTIONAL_GUIDANCE", "CODE", "TRADE_UNION", "PROFESSIONAL_GUIDANCE"),
        ("INSTITUTIONAL_GUIDANCE", "CODE", "PUBLIC_ADMINISTRATION", "OFFICIAL_ADMIN_GUIDANCE"),
    ],
)
def test_guidance_provenance_cannot_be_promoted_to_primary_law_by_raw_metadata(
    source_type, document_kind, publisher_type, expected_authority,
):
    result = classify_legal_source({
        "source_type": source_type,
        "document_kind": document_kind,
        "publisher_type": publisher_type,
        "authority_level": "PRIMARY_LEGAL",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    })
    assert result["authority_level"] == expected_authority
    assert result["normative"] is False
    assert result["claim_eligible"] is False
    assert result["usable_for_conclusion"] is False


def test_corpus_result_interleaving_preserves_each_research_axis_before_depth():
    from app.legal_corpus import interleave_legal_corpus_results

    axes = [
        [{"source_id": f"axis-a-{n}"} for n in range(1, 4)],
        [{"source_id": f"axis-b-{n}"} for n in range(1, 4)],
        [{"source_id": f"axis-c-{n}"} for n in range(1, 4)],
    ]
    result = interleave_legal_corpus_results(axes, limit=6)
    assert [item["source_id"] for item in result] == [
        "axis-a-1", "axis-b-1", "axis-c-1",
        "axis-a-2", "axis-b-2", "axis-c-2",
    ]


def test_corpus_candidate_overfetch_budget_stays_bounded_for_post_retrieval_guards():
    from app.orchestrator import (
        LEGAL_CORPUS_CANDIDATE_LIMIT,
        LEGAL_CORPUS_INTERLEAVED_LIMIT,
    )

    assert LEGAL_CORPUS_CANDIDATE_LIMIT == 12
    assert LEGAL_CORPUS_INTERLEAVED_LIMIT == 18
    assert LEGAL_CORPUS_INTERLEAVED_LIMIT <= 30


def test_ihts_query_expansion_covers_colloquial_recovery_and_payment_wording():
    question = (
        "Je suis titulaire de la FPT. Mon chef me demande de faire 2 heures supplémentaires, "
        "mais me dit qu'elles ne seront pas payées et que je les récupérerai. "
        "Peut-il faire cela même si je veux qu'il me les paie ?"
    )
    variants = expand_legal_query(question)
    normalized = " ".join(variants).casefold()
    assert variants[0] == question
    assert "ihts" in normalized
    assert "indemnités horaires pour travaux supplémentaires" in normalized
    assert "repos compensateur" in normalized
    assert "indemnisation des heures supplémentaires" in normalized
    assert len(variants) <= 6


def test_multi_source_selector_interleaves_independent_research_axes():
    axes = [
        [
            {"source_id": "decree-ihts", "source_type": "LEGIFRANCE_LODA", "rank": 0.04},
            {"source_id": "decree-other", "source_type": "LEGIFRANCE_LODA", "rank": 0.03},
        ],
        [
            {"source_id": "service-public-overtime", "source_type": "SERVICE_PUBLIC_PART", "rank": 0.02},
            {"source_id": "cdg-ihts", "source_type": "INSTITUTIONAL_GUIDANCE", "rank": 0.01},
        ],
    ]
    selected = select_multi_source_chunks(axes, limit=4)
    assert [item["source_id"] for item in selected] == [
        "decree-ihts", "service-public-overtime", "decree-other", "cdg-ihts",
    ]
    # Preserve the real retrieval metadata; do not fabricate normalized vector scores.
    assert selected[0]["rank"] == 0.04
    assert selected[1]["source_type"] == "SERVICE_PUBLIC_PART"


def test_fpt_scope_guard_does_not_accept_fph_only_source_as_fpt_evidence():
    from app.fpt_scope import classify_public_service_scope

    source = {
        "title": "Dispositions propres à la fonction publique hospitalière",
        "document_kind": "DECREE",
        "text": "Les personnels de la fonction publique hospitalière sont concernés.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "FPH"
    assert result["analysis_eligible"] is False
    assert result["claim_eligible"] is False


@pytest.mark.parametrize(
    ("document_kind", "expected_family", "minimum_priority"),
    [
        ("DECRET", "DECREE", 65),
        ("ARRETE", "ORDER", 60),
        ("LOI", "LAW", 80),
    ],
)
def test_french_document_kind_aliases_keep_canonical_source_rank(
    document_kind, expected_family, minimum_priority,
):
    result = classify_legal_source({
        "source_type": "LEGIFRANCE_API",
        "document_kind": document_kind,
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    })
    assert result["source_family"] == expected_family
    assert result["review_priority"] >= minimum_priority
    assert result["normative"] is True


@pytest.mark.parametrize(
    ("source_type", "document_kind", "expected_authority", "expected_normative"),
    [
        ("LEGIFRANCE_CETAT_FULL_TEXT", "ADMIN_CASELAW", "JURISPRUDENCE", False),
        ("DILA_CIRCULAIRES", "CIRCULAR", "OFFICIAL_INTERPRETIVE", False),
        ("LOCAL_COLLECTIVITY_DOCUMENT", "LOCAL_DOCUMENT", "LOCAL_NORMATIVE", True),
        ("LEGIFRANCE_API", "DECRET", "PRIMARY_LEGAL", True),
    ],
)
def test_trusted_source_provenance_overrides_contradictory_authority_metadata(
    source_type, document_kind, expected_authority, expected_normative,
):
    source = {
        "source_type": source_type,
        "document_kind": document_kind,
        "authority_level": "PRIMARY_LEGAL" if source_type != "LEGIFRANCE_API" else "PROFESSIONAL_GUIDANCE",
        "raw_metadata": {"authority_level": "PRIMARY_LEGAL"},
        "local_document_type": "REGLEMENT_TEMPS_TRAVAIL",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    }
    result = classify_legal_source(source)
    assert result["authority_level"] == expected_authority
    assert result["normative"] is expected_normative
    if source_type == "LEGIFRANCE_CETAT_FULL_TEXT":
        assert result["claim_eligible"] is True
        assert result["usable_for_interpretation"] is True


def test_unrecognized_document_cannot_be_promoted_by_raw_authority_metadata():
    result = classify_legal_source({
        "source_type": "UNRECOGNIZED_CONNECTOR",
        "document_kind": "UNKNOWN_DOCUMENT_KIND",
        "authority_level": "PRIMARY_LEGAL",
        "raw_metadata": {"authority_level": "PRIMARY_LEGAL"},
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    })
    assert result["authority_level"] == "UNCLASSIFIED"
    assert result["normative"] is False
    assert result["claim_eligible"] is False

def test_admin_case_law_ingestion_rejects_competing_fpt_and_fpe_scope_even_with_local_employer():
    from app.legal_ingestion import _public_service_employment_case_law_scope

    title = "Décision relative au temps de travail"
    body = (
        "Un agent territorial de la commune et un agent de l'État contestent "
        "l'organisation du temps de travail. Le litige concerne leurs conditions "
        "de travail et la rémunération des agents publics."
    )
    assert _public_service_employment_case_law_scope(title, body) is None


@pytest.mark.parametrize(
    ("title", "body", "expected_scope"),
    [
        (
            "Décision relative à la gestion des agents",
            "Un agent contractuel de l'État conteste son temps de travail dans une administration centrale.",
            "FPE",
        ),
        (
            "Décision relative à la gestion des agents",
            "Un agent contractuel hospitalier conteste son temps de travail dans un centre hospitalier.",
            "FPH",
        ),
    ],
)
def test_admin_case_law_ingestion_preserves_unambiguous_fpe_and_fph_scope(
    title, body, expected_scope,
):
    from app.legal_ingestion import _public_service_employment_case_law_scope

    result = _public_service_employment_case_law_scope(title, body)
    assert result is not None
    assert result["scope"] == expected_scope
    assert result["analysis_eligible"] is True


def test_displayed_sources_match_inline_source_citations():
    from app.orchestrator import _sources_cited_in_answer

    sources = [
        {"source_id": "code-v1", "title": "CGFP — article L712-12"},
        {"source_id": "decree-v1", "title": "Décret n° 2006-779"},
        {"source_id": "unreferenced-v1", "title": "Source récupérée mais non citée"},
    ]
    answer = (
        "La règle générale est posée par le code [source:code-v1]. "
        "Le décret précise les fonctions éligibles [source:decree-v1]."
    )

    visible = _sources_cited_in_answer(answer, sources)

    assert [source["source_id"] for source in visible] == ["code-v1", "decree-v1"]
    assert _sources_cited_in_answer("Aucune citation explicite.", sources) == []


@pytest.mark.parametrize(("query", "expected"), [
    ("Puis-je reprendre en temps partiel terapeutique ?", "temps partiel pour raison thérapeutique"),
    ("Comment calculer la nouvelle bonification indiciiare ?", "nouvelle bonification indiciaire"),
])
def test_contextual_typo_recovers_legal_phrase(query, expected):
    variants = expand_legal_query(query)
    assert variants[0] == query
    assert any(expected in value.lower() for value in variants[1:])


def test_contextual_spelling_requires_matching_neighbor_and_unique_correction():
    from app.legal_corpus import _contextual_spelling_variant
    assert _contextual_spelling_variant("temps partiel terapeutique") == (
        "temps partiel therapeutique", "therapeutique",
    )
    assert _contextual_spelling_variant("terapeutique") is None
    assert _contextual_spelling_variant("temps partiel terapeutique et nouvelle bonification indiciiare") is None


def test_corpus_ignores_ambiguous_everyday_demonstratives():
    assert expand_legal_query("Que signifie cet article ?") == ["Que signifie cet article ?"]
    assert expand_legal_query("Comment ça marche ?") == ["Comment ça marche ?"]
    assert "compte épargne temps" in expand_legal_query("Comment utiliser mon C.E.T. ?")
