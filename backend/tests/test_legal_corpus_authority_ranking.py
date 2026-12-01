from datetime import date

import pytest

from app.legal_corpus import search_legal_corpus


class FakeConn:
    def __init__(self, rows=None):
        self.query = None
        self.args = None
        self.rows = rows or []

    async def fetch(self, query, *args):
        self.query = query
        self.args = args
        return self.rows


@pytest.mark.asyncio
async def test_corpus_search_applies_bounded_authority_weight_only_to_verified_official_text():
    conn = FakeConn()

    results = await search_legal_corpus(
        conn,
        "congé maladie fonction publique",
        date(2026, 11, 24),
        limit=12,
    )

    assert results == []
    assert conn.query is not None
    assert "authority_weight" in conn.query
    assert "v.source_version_id" in conn.query
    assert "LEFT JOIN legal_source_registry sr ON sr.source_key=d.source_key" in conn.query
    assert "source_registry_status" in conn.query
    assert "v.version_key" in conn.query
    assert "source_version_id,version_key" in conn.query
    assert "max(rank * authority_weight) AS rank" in conn.query
    # Selected passages retain per-page PDF provenance without changing
    # official authority weighting or promoting professional guides to law.
    assert "CASE WHEN anchor ~ '^page:[0-9]+$'" in conn.query
    assert "selected_chunks.page_start,selected_chunks.page_end,selected_chunks.page_numbers" in conn.query
    assert "AS page_numbers" in conn.query
    assert "DISTINCT substring(anchor from '^page:([0-9]+)
    assert "THEN 1.15" in conn.query
    assert "WHEN d.source_type IN ('LEGIFRANCE_CETAT','OTHER_OFFICIAL') AND d.document_kind='ADMIN_CASELAW'" in conn.query
    assert "THEN 1.10" in conn.query
    assert "THEN 1.05" in conn.query
    assert "ELSE 1.0" in conn.query
    assert "OFFICIAL_TEXT_RETRIEVED" in conn.query
    assert "MANUALLY_VERIFIED" in conn.query
    assert "SERVICE_PUBLIC_PART" not in conn.query.split("CASE", 1)[1].split("END AS authority_weight", 1)[0]
    assert "INSTITUTIONAL_GUIDANCE" not in conn.query.split("CASE", 1)[1].split("END AS authority_weight", 1)[0]


@pytest.mark.asyncio
async def test_corpus_search_preserves_verified_text_hash_and_version_provenance():
    from app.legal_corpus import sha256_text

    full_text = (
        "L'agent public bénéficie des dispositions applicables prévues par le présent article. "
        "Le texte précise les conditions et les garanties statutaires."
    )
    stored_hash = sha256_text(full_text)
    conn = FakeConn([{
        "document_id": "00000000-0000-0000-0000-000000000101",
        "version_id": "00000000-0000-0000-0000-000000000202",
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "LEGITEXT000000000001",
        "title": "Code général de la fonction publique",
        "document_kind": "CODE",
        "official_number": "CGFP",
        "jurisdiction": "FR",
        "official_url": "https://www.legifrance.gouv.fr/",
        "signature_date": None,
        "publication_date": date(2024, 1, 1),
        "document_status": "UNKNOWN",
        "source_status": "OFFICIAL_TEXT_RETRIEVED",
        "raw_metadata": {},
        "source_version_id": "LEGIARTI000000000001",
        "version_key": "2024-01-01",
        "valid_from": date(2024, 1, 1),
        "valid_to": date(2024, 12, 31),
        "version_status": "IN_FORCE",
        "raw_payload": {"requested_date": "2024-06-01"},
        "full_text": full_text,
        "text_sha256": stored_hash,
        "anchor": "Article L123-1",
        "content_kind": "FULL_TEXT",
        "ordinal": 0,
        "content": full_text,
        "rank": 0.5,
    }])

    results = await search_legal_corpus(
        conn, "conditions statutaires", date(2024, 6, 1), limit=12
    )

    assert len(results) == 1
    source = results[0]
    assert source["text_sha256"] == stored_hash
    assert source["source_version_id"] == "LEGIARTI000000000001"
    assert source["version_key"] == "2024-01-01"
    assert source["version_id"] == "00000000-0000-0000-0000-000000000202"
    assert source["full_text"] == full_text
    assert source["citation_integrity"]["valid"] is True
    assert source["citation_integrity"]["text_hash_verified"] is True


@pytest.mark.asyncio
async def test_upsert_fills_official_source_version_id_when_same_version_is_reingested():
    from app.legal_corpus import upsert_legal_document

    class WriteConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            if "FROM legal_source_registry" in query:
                return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}
            return {"id": "document-id" if "INSERT INTO legal_documents" in query else "version-id"}

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = WriteConn()
    result = await upsert_legal_document(conn, {
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "LEGITEXT000000000001",
        "source_version_id": "LEGIARTI000000000001",
        "title": "Code général de la fonction publique",
        "document_kind": "CODE",
        "version_key": "2024-01-01",
        "full_text": "Article L123-1. " + ("Texte juridique vérifié. " * 10),
        "source_status": "OFFICIAL_TEXT_RETRIEVED",
    })

    policy_query, policy_args = conn.fetchrow_calls[0]
    assert "FROM legal_source_registry" in policy_query
    assert policy_args == ("LEGIFRANCE_PISTE",)
    document_query, document_args = conn.fetchrow_calls[1]
    assert "source_key" in document_query
    assert document_args[2] == "LEGIFRANCE_PISTE"
    version_query, version_args = conn.fetchrow_calls[2]
    assert "source_version_id=COALESCE(EXCLUDED.source_version_id,legal_document_versions.source_version_id)" in version_query
    assert version_args[2] == "LEGIARTI000000000001"
    assert result["version_id"] == "version-id"
    assert conn.execute_calls


def test_corpus_interleaving_preserves_distinct_versions_of_the_same_document():
    from app.legal_corpus import interleave_legal_corpus_results

    first_version = {
        "source_id": "LEGITEXT000000000001",
        "version_id": "version-2024",
        "excerpt": "Ancienne rédaction",
    }
    second_version = {
        "source_id": "LEGITEXT000000000001",
        "version_id": "version-2025",
        "excerpt": "Nouvelle rédaction",
    }
    repeated_first_version = {**first_version, "retrieval_mode": "VECTOR"}

    selected = interleave_legal_corpus_results(
        [[first_version, second_version], [repeated_first_version]],
        limit=12,
    )

    assert selected == [first_version, second_version]


def test_corpus_interleaving_falls_back_to_stable_source_id_without_version_id():
    from app.legal_corpus import interleave_legal_corpus_results

    first = {"source_id": "LEGITEXT000000000001", "excerpt": "Passage lexical"}
    duplicate = {"source_id": "LEGITEXT000000000001", "excerpt": "Passage vectoriel"}

    selected = interleave_legal_corpus_results([[first], [duplicate]], limit=12)

    assert selected == [first]


def test_corpus_version_citation_ids_distinguish_versions_of_one_official_document():
    from app.legal_corpus import corpus_version_citation_id

    official_id = "LEGITEXT000000000001"
    first = corpus_version_citation_id(official_id, "11111111-1111-4111-8111-111111111111")
    second = corpus_version_citation_id(official_id, "22222222-2222-4222-8222-222222222222")

    assert first != second
    assert first.startswith("CORPUS_VERSION_")
    assert second.startswith("CORPUS_VERSION_")
    assert corpus_version_citation_id(official_id, None) == official_id
    assert corpus_version_citation_id(None, "11111111-1111-4111-8111-111111111111") is None

@pytest.mark.asyncio
async def test_corpus_search_uses_normalized_384d_query_vector_in_hybrid_ranking():
    conn = FakeConn()

    await search_legal_corpus(
        conn,
        "temps de travail fonction publique",
        date(2026, 11, 24),
        limit=12,
        query_embedding=[3.0] + [4.0] + [0.0] * 382,
    )

    assert "vector_ranked AS" in conn.query
    assert "c.embedding_384 <=> $4::vector" in conn.query
    assert "c.embedding_384_model='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'" in conn.query
    assert "c.embedding_384_dimensions=384" in conn.query
    assert conn.args[3].startswith("[0.60000000,0.80000000,")
    assert conn.args[3].endswith("0.00000000]")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "embedding",
    [
        [1.0] * 383,
        [0.0] * 384,
        [float("nan")] + [0.0] * 383,
        [float("inf")] + [0.0] * 383,
    ],
)
async def test_corpus_search_rejects_invalid_query_embeddings_before_database_access(embedding):
    conn = FakeConn()

    with pytest.raises(ValueError):
        await search_legal_corpus(
            conn,
            "temps de travail fonction publique",
            date(2026, 11, 24),
            query_embedding=embedding,
        )

    assert conn.query is None



def test_source_key_resolution_uses_registered_official_and_institutional_sources():
    from app.legal_corpus import resolve_legal_source_key

    assert resolve_legal_source_key({"source_type": "LEGIFRANCE_LEGI"}) == "LEGIFRANCE_PISTE"
    assert resolve_legal_source_key({
        "source_type": "OTHER_OFFICIAL",
        "raw_metadata": {"import_method": "JUSTICE_ADMINISTRATIVE_OPEN_DATA_XML"},
    }) == "JUSTICE_ADMIN_OPEN_DATA"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cdg-35"},
    }) == "CDG35"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cfdt-interco"},
    }) == "CFDT_INTERCO"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cnfpt"},
    }) == "CNFPT"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "dgafp"},
    }) == "DGAFP"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "info-gouv"},
    }) == "INFO_GOUV"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "dgcl"},
    }) == "DGCL"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cdg-44"},
    }) == "CDG44"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cig-grande-couronne"},
    }) == "CIG_GRANDE_COURONNE"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "wikiterritorial-cnfpt"},
    }) == "CNFPT_WIKITERRITORIAL"
    assert resolve_legal_source_key({
        "source_type": "LEGIFRANCE_LODA",
    }) == "LEGIFRANCE_PISTE"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "arianeweb"},
    }) == "ARIANEWEB"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "landot"},
    }) == "LANDOT"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "weka"},
    }) == "WEKA"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "delibia"},
    }) == "DELIBIA"
    assert resolve_legal_source_key({
        "source_type": "LEGIFRANCE_LODA",
        "source_key": "LEGIFRANCE_PISTE",
    }) == "LEGIFRANCE_PISTE"
    with pytest.raises(ValueError, match="incohérente"):
        resolve_legal_source_key({
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "LEGIFRANCE_PISTE",
            "raw_metadata": {"source_id": "weka"},
        })
    with pytest.raises(ValueError, match="incohérente"):
        resolve_legal_source_key({
            "source_type": "UNREGISTERED_SOURCE",
            "source_key": "LEGIFRANCE_PISTE",
        })
    assert resolve_legal_source_key({"source_type": "INSTITUTIONAL_GUIDANCE"}) is None



@pytest.mark.asyncio
async def test_corpus_import_rejects_full_text_when_source_registry_does_not_allow_it():
    from app.legal_corpus import upsert_legal_document

    class DeniedSourceConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            return {
                "metadata_ingestion_allowed": True,
                "full_text_ingestion_allowed": False,
                "verification_status": "CONDITIONAL",
            }

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = DeniedSourceConn()
    with pytest.raises(ValueError, match="texte intégral"):
        await upsert_legal_document(conn, {
            "source_type": "DILA_CIRCULAIRES",
            "source_id": "CIRCULAIRE_TEST_1",
            "title": "Circulaire de test",
            "document_kind": "CIRCULAR",
            "source_status": "IMPORTED_UNVERIFIED",
            "full_text": "Texte intégral non autorisé à l'ingestion. " * 10,
        })

    assert len(conn.fetchrow_calls) == 1
    assert conn.execute_calls == []



@pytest.mark.asyncio
async def test_institutional_guidance_import_requires_source_and_individual_seed_approval():
    from app.legal_corpus import upsert_legal_document

    class RegistryConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = RegistryConn()
    with pytest.raises(ValueError, match="source et la ressource individuelle"):
        await upsert_legal_document(conn, {
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_id": "unapproved-seed",
            "title": "Ressource non approuvée",
            "document_kind": "PROFESSIONAL_GUIDANCE",
            "full_text": "Contenu documentaire substantiel à titre de test. " * 20,
            "raw_metadata": {
                "source_id": "cnfpt",
                "source_registry_status": "REUSE_APPROVED",
                "reuse_status": "REVIEW_REQUIRED",
            },
        })
    assert len(conn.fetchrow_calls) == 1
    assert conn.execute_calls == []



@pytest.mark.asyncio
async def test_upsert_rejects_source_key_spoofing_before_database_access():
    from app.legal_corpus import upsert_legal_document

    class NeverCalledConn:
        async def fetchrow(self, query, *args):
            raise AssertionError("A spoofed source key must be rejected before database access.")

    with pytest.raises(ValueError, match="incohérente"):
        await upsert_legal_document(NeverCalledConn(), {
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "LEGIFRANCE_PISTE",
            "source_id": "WEKA_ARTICLE_1",
            "title": "Article professionnel",
            "document_kind": "PROFESSIONAL_GUIDANCE",
            "raw_metadata": {"source_id": "weka"},
            "full_text": "Texte éditorial de test non autorisé. " * 20,
        })
)::int" in conn.query
    assert "FILTER (WHERE anchor ~ '^page:[0-9]+
    assert "THEN 1.15" in conn.query
    assert "WHEN d.source_type IN ('LEGIFRANCE_CETAT','OTHER_OFFICIAL') AND d.document_kind='ADMIN_CASELAW'" in conn.query
    assert "THEN 1.10" in conn.query
    assert "THEN 1.05" in conn.query
    assert "ELSE 1.0" in conn.query
    assert "OFFICIAL_TEXT_RETRIEVED" in conn.query
    assert "MANUALLY_VERIFIED" in conn.query
    assert "SERVICE_PUBLIC_PART" not in conn.query.split("CASE", 1)[1].split("END AS authority_weight", 1)[0]
    assert "INSTITUTIONAL_GUIDANCE" not in conn.query.split("CASE", 1)[1].split("END AS authority_weight", 1)[0]


@pytest.mark.asyncio
async def test_corpus_search_preserves_verified_text_hash_and_version_provenance():
    from app.legal_corpus import sha256_text

    full_text = (
        "L'agent public bénéficie des dispositions applicables prévues par le présent article. "
        "Le texte précise les conditions et les garanties statutaires."
    )
    stored_hash = sha256_text(full_text)
    conn = FakeConn([{
        "document_id": "00000000-0000-0000-0000-000000000101",
        "version_id": "00000000-0000-0000-0000-000000000202",
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "LEGITEXT000000000001",
        "title": "Code général de la fonction publique",
        "document_kind": "CODE",
        "official_number": "CGFP",
        "jurisdiction": "FR",
        "official_url": "https://www.legifrance.gouv.fr/",
        "signature_date": None,
        "publication_date": date(2024, 1, 1),
        "document_status": "UNKNOWN",
        "source_status": "OFFICIAL_TEXT_RETRIEVED",
        "raw_metadata": {},
        "source_version_id": "LEGIARTI000000000001",
        "version_key": "2024-01-01",
        "valid_from": date(2024, 1, 1),
        "valid_to": date(2024, 12, 31),
        "version_status": "IN_FORCE",
        "raw_payload": {"requested_date": "2024-06-01"},
        "full_text": full_text,
        "text_sha256": stored_hash,
        "anchor": "Article L123-1",
        "content_kind": "FULL_TEXT",
        "ordinal": 0,
        "content": full_text,
        "rank": 0.5,
    }])

    results = await search_legal_corpus(
        conn, "conditions statutaires", date(2024, 6, 1), limit=12
    )

    assert len(results) == 1
    source = results[0]
    assert source["text_sha256"] == stored_hash
    assert source["source_version_id"] == "LEGIARTI000000000001"
    assert source["version_key"] == "2024-01-01"
    assert source["version_id"] == "00000000-0000-0000-0000-000000000202"
    assert source["full_text"] == full_text
    assert source["citation_integrity"]["valid"] is True
    assert source["citation_integrity"]["text_hash_verified"] is True


@pytest.mark.asyncio
async def test_upsert_fills_official_source_version_id_when_same_version_is_reingested():
    from app.legal_corpus import upsert_legal_document

    class WriteConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            if "FROM legal_source_registry" in query:
                return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}
            return {"id": "document-id" if "INSERT INTO legal_documents" in query else "version-id"}

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = WriteConn()
    result = await upsert_legal_document(conn, {
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "LEGITEXT000000000001",
        "source_version_id": "LEGIARTI000000000001",
        "title": "Code général de la fonction publique",
        "document_kind": "CODE",
        "version_key": "2024-01-01",
        "full_text": "Article L123-1. " + ("Texte juridique vérifié. " * 10),
        "source_status": "OFFICIAL_TEXT_RETRIEVED",
    })

    policy_query, policy_args = conn.fetchrow_calls[0]
    assert "FROM legal_source_registry" in policy_query
    assert policy_args == ("LEGIFRANCE_PISTE",)
    document_query, document_args = conn.fetchrow_calls[1]
    assert "source_key" in document_query
    assert document_args[2] == "LEGIFRANCE_PISTE"
    version_query, version_args = conn.fetchrow_calls[2]
    assert "source_version_id=COALESCE(EXCLUDED.source_version_id,legal_document_versions.source_version_id)" in version_query
    assert version_args[2] == "LEGIARTI000000000001"
    assert result["version_id"] == "version-id"
    assert conn.execute_calls


def test_corpus_interleaving_preserves_distinct_versions_of_the_same_document():
    from app.legal_corpus import interleave_legal_corpus_results

    first_version = {
        "source_id": "LEGITEXT000000000001",
        "version_id": "version-2024",
        "excerpt": "Ancienne rédaction",
    }
    second_version = {
        "source_id": "LEGITEXT000000000001",
        "version_id": "version-2025",
        "excerpt": "Nouvelle rédaction",
    }
    repeated_first_version = {**first_version, "retrieval_mode": "VECTOR"}

    selected = interleave_legal_corpus_results(
        [[first_version, second_version], [repeated_first_version]],
        limit=12,
    )

    assert selected == [first_version, second_version]


def test_corpus_interleaving_falls_back_to_stable_source_id_without_version_id():
    from app.legal_corpus import interleave_legal_corpus_results

    first = {"source_id": "LEGITEXT000000000001", "excerpt": "Passage lexical"}
    duplicate = {"source_id": "LEGITEXT000000000001", "excerpt": "Passage vectoriel"}

    selected = interleave_legal_corpus_results([[first], [duplicate]], limit=12)

    assert selected == [first]


def test_corpus_version_citation_ids_distinguish_versions_of_one_official_document():
    from app.legal_corpus import corpus_version_citation_id

    official_id = "LEGITEXT000000000001"
    first = corpus_version_citation_id(official_id, "11111111-1111-4111-8111-111111111111")
    second = corpus_version_citation_id(official_id, "22222222-2222-4222-8222-222222222222")

    assert first != second
    assert first.startswith("CORPUS_VERSION_")
    assert second.startswith("CORPUS_VERSION_")
    assert corpus_version_citation_id(official_id, None) == official_id
    assert corpus_version_citation_id(None, "11111111-1111-4111-8111-111111111111") is None

@pytest.mark.asyncio
async def test_corpus_search_uses_normalized_384d_query_vector_in_hybrid_ranking():
    conn = FakeConn()

    await search_legal_corpus(
        conn,
        "temps de travail fonction publique",
        date(2026, 11, 24),
        limit=12,
        query_embedding=[3.0] + [4.0] + [0.0] * 382,
    )

    assert "vector_ranked AS" in conn.query
    assert "c.embedding_384 <=> $4::vector" in conn.query
    assert "c.embedding_384_model='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'" in conn.query
    assert "c.embedding_384_dimensions=384" in conn.query
    assert conn.args[3].startswith("[0.60000000,0.80000000,")
    assert conn.args[3].endswith("0.00000000]")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "embedding",
    [
        [1.0] * 383,
        [0.0] * 384,
        [float("nan")] + [0.0] * 383,
        [float("inf")] + [0.0] * 383,
    ],
)
async def test_corpus_search_rejects_invalid_query_embeddings_before_database_access(embedding):
    conn = FakeConn()

    with pytest.raises(ValueError):
        await search_legal_corpus(
            conn,
            "temps de travail fonction publique",
            date(2026, 11, 24),
            query_embedding=embedding,
        )

    assert conn.query is None



def test_source_key_resolution_uses_registered_official_and_institutional_sources():
    from app.legal_corpus import resolve_legal_source_key

    assert resolve_legal_source_key({"source_type": "LEGIFRANCE_LEGI"}) == "LEGIFRANCE_PISTE"
    assert resolve_legal_source_key({
        "source_type": "OTHER_OFFICIAL",
        "raw_metadata": {"import_method": "JUSTICE_ADMINISTRATIVE_OPEN_DATA_XML"},
    }) == "JUSTICE_ADMIN_OPEN_DATA"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cdg-35"},
    }) == "CDG35"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cfdt-interco"},
    }) == "CFDT_INTERCO"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cnfpt"},
    }) == "CNFPT"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "dgafp"},
    }) == "DGAFP"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "info-gouv"},
    }) == "INFO_GOUV"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "dgcl"},
    }) == "DGCL"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cdg-44"},
    }) == "CDG44"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cig-grande-couronne"},
    }) == "CIG_GRANDE_COURONNE"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "wikiterritorial-cnfpt"},
    }) == "CNFPT_WIKITERRITORIAL"
    assert resolve_legal_source_key({
        "source_type": "LEGIFRANCE_LODA",
    }) == "LEGIFRANCE_PISTE"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "arianeweb"},
    }) == "ARIANEWEB"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "landot"},
    }) == "LANDOT"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "weka"},
    }) == "WEKA"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "delibia"},
    }) == "DELIBIA"
    assert resolve_legal_source_key({
        "source_type": "LEGIFRANCE_LODA",
        "source_key": "LEGIFRANCE_PISTE",
    }) == "LEGIFRANCE_PISTE"
    with pytest.raises(ValueError, match="incohérente"):
        resolve_legal_source_key({
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "LEGIFRANCE_PISTE",
            "raw_metadata": {"source_id": "weka"},
        })
    with pytest.raises(ValueError, match="incohérente"):
        resolve_legal_source_key({
            "source_type": "UNREGISTERED_SOURCE",
            "source_key": "LEGIFRANCE_PISTE",
        })
    assert resolve_legal_source_key({"source_type": "INSTITUTIONAL_GUIDANCE"}) is None



@pytest.mark.asyncio
async def test_corpus_import_rejects_full_text_when_source_registry_does_not_allow_it():
    from app.legal_corpus import upsert_legal_document

    class DeniedSourceConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            return {
                "metadata_ingestion_allowed": True,
                "full_text_ingestion_allowed": False,
                "verification_status": "CONDITIONAL",
            }

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = DeniedSourceConn()
    with pytest.raises(ValueError, match="texte intégral"):
        await upsert_legal_document(conn, {
            "source_type": "DILA_CIRCULAIRES",
            "source_id": "CIRCULAIRE_TEST_1",
            "title": "Circulaire de test",
            "document_kind": "CIRCULAR",
            "source_status": "IMPORTED_UNVERIFIED",
            "full_text": "Texte intégral non autorisé à l'ingestion. " * 10,
        })

    assert len(conn.fetchrow_calls) == 1
    assert conn.execute_calls == []



@pytest.mark.asyncio
async def test_institutional_guidance_import_requires_source_and_individual_seed_approval():
    from app.legal_corpus import upsert_legal_document

    class RegistryConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = RegistryConn()
    with pytest.raises(ValueError, match="source et la ressource individuelle"):
        await upsert_legal_document(conn, {
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_id": "unapproved-seed",
            "title": "Ressource non approuvée",
            "document_kind": "PROFESSIONAL_GUIDANCE",
            "full_text": "Contenu documentaire substantiel à titre de test. " * 20,
            "raw_metadata": {
                "source_id": "cnfpt",
                "source_registry_status": "REUSE_APPROVED",
                "reuse_status": "REVIEW_REQUIRED",
            },
        })
    assert len(conn.fetchrow_calls) == 1
    assert conn.execute_calls == []



@pytest.mark.asyncio
async def test_upsert_rejects_source_key_spoofing_before_database_access():
    from app.legal_corpus import upsert_legal_document

    class NeverCalledConn:
        async def fetchrow(self, query, *args):
            raise AssertionError("A spoofed source key must be rejected before database access.")

    with pytest.raises(ValueError, match="incohérente"):
        await upsert_legal_document(NeverCalledConn(), {
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "LEGIFRANCE_PISTE",
            "source_id": "WEKA_ARTICLE_1",
            "title": "Article professionnel",
            "document_kind": "PROFESSIONAL_GUIDANCE",
            "raw_metadata": {"source_id": "weka"},
            "full_text": "Texte éditorial de test non autorisé. " * 20,
        })
)" in conn.query
    assert "THEN 1.15" in conn.query
    assert "WHEN d.source_type IN ('LEGIFRANCE_CETAT','OTHER_OFFICIAL') AND d.document_kind='ADMIN_CASELAW'" in conn.query
    assert "THEN 1.10" in conn.query
    assert "THEN 1.05" in conn.query
    assert "ELSE 1.0" in conn.query
    assert "OFFICIAL_TEXT_RETRIEVED" in conn.query
    assert "MANUALLY_VERIFIED" in conn.query
    assert "SERVICE_PUBLIC_PART" not in conn.query.split("CASE", 1)[1].split("END AS authority_weight", 1)[0]
    assert "INSTITUTIONAL_GUIDANCE" not in conn.query.split("CASE", 1)[1].split("END AS authority_weight", 1)[0]


@pytest.mark.asyncio
async def test_corpus_search_preserves_verified_text_hash_and_version_provenance():
    from app.legal_corpus import sha256_text

    full_text = (
        "L'agent public bénéficie des dispositions applicables prévues par le présent article. "
        "Le texte précise les conditions et les garanties statutaires."
    )
    stored_hash = sha256_text(full_text)
    conn = FakeConn([{
        "document_id": "00000000-0000-0000-0000-000000000101",
        "version_id": "00000000-0000-0000-0000-000000000202",
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "LEGITEXT000000000001",
        "title": "Code général de la fonction publique",
        "document_kind": "CODE",
        "official_number": "CGFP",
        "jurisdiction": "FR",
        "official_url": "https://www.legifrance.gouv.fr/",
        "signature_date": None,
        "publication_date": date(2024, 1, 1),
        "document_status": "UNKNOWN",
        "source_status": "OFFICIAL_TEXT_RETRIEVED",
        "raw_metadata": {},
        "source_version_id": "LEGIARTI000000000001",
        "version_key": "2024-01-01",
        "valid_from": date(2024, 1, 1),
        "valid_to": date(2024, 12, 31),
        "version_status": "IN_FORCE",
        "raw_payload": {"requested_date": "2024-06-01"},
        "full_text": full_text,
        "text_sha256": stored_hash,
        "anchor": "Article L123-1",
        "content_kind": "FULL_TEXT",
        "ordinal": 0,
        "content": full_text,
        "rank": 0.5,
    }])

    results = await search_legal_corpus(
        conn, "conditions statutaires", date(2024, 6, 1), limit=12
    )

    assert len(results) == 1
    source = results[0]
    assert source["text_sha256"] == stored_hash
    assert source["source_version_id"] == "LEGIARTI000000000001"
    assert source["version_key"] == "2024-01-01"
    assert source["version_id"] == "00000000-0000-0000-0000-000000000202"
    assert source["full_text"] == full_text
    assert source["citation_integrity"]["valid"] is True
    assert source["citation_integrity"]["text_hash_verified"] is True


@pytest.mark.asyncio
async def test_upsert_fills_official_source_version_id_when_same_version_is_reingested():
    from app.legal_corpus import upsert_legal_document

    class WriteConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            if "FROM legal_source_registry" in query:
                return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}
            return {"id": "document-id" if "INSERT INTO legal_documents" in query else "version-id"}

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = WriteConn()
    result = await upsert_legal_document(conn, {
        "source_type": "LEGIFRANCE_LEGI",
        "source_id": "LEGITEXT000000000001",
        "source_version_id": "LEGIARTI000000000001",
        "title": "Code général de la fonction publique",
        "document_kind": "CODE",
        "version_key": "2024-01-01",
        "full_text": "Article L123-1. " + ("Texte juridique vérifié. " * 10),
        "source_status": "OFFICIAL_TEXT_RETRIEVED",
    })

    policy_query, policy_args = conn.fetchrow_calls[0]
    assert "FROM legal_source_registry" in policy_query
    assert policy_args == ("LEGIFRANCE_PISTE",)
    document_query, document_args = conn.fetchrow_calls[1]
    assert "source_key" in document_query
    assert document_args[2] == "LEGIFRANCE_PISTE"
    version_query, version_args = conn.fetchrow_calls[2]
    assert "source_version_id=COALESCE(EXCLUDED.source_version_id,legal_document_versions.source_version_id)" in version_query
    assert version_args[2] == "LEGIARTI000000000001"
    assert result["version_id"] == "version-id"
    assert conn.execute_calls


def test_corpus_interleaving_preserves_distinct_versions_of_the_same_document():
    from app.legal_corpus import interleave_legal_corpus_results

    first_version = {
        "source_id": "LEGITEXT000000000001",
        "version_id": "version-2024",
        "excerpt": "Ancienne rédaction",
    }
    second_version = {
        "source_id": "LEGITEXT000000000001",
        "version_id": "version-2025",
        "excerpt": "Nouvelle rédaction",
    }
    repeated_first_version = {**first_version, "retrieval_mode": "VECTOR"}

    selected = interleave_legal_corpus_results(
        [[first_version, second_version], [repeated_first_version]],
        limit=12,
    )

    assert selected == [first_version, second_version]


def test_corpus_interleaving_falls_back_to_stable_source_id_without_version_id():
    from app.legal_corpus import interleave_legal_corpus_results

    first = {"source_id": "LEGITEXT000000000001", "excerpt": "Passage lexical"}
    duplicate = {"source_id": "LEGITEXT000000000001", "excerpt": "Passage vectoriel"}

    selected = interleave_legal_corpus_results([[first], [duplicate]], limit=12)

    assert selected == [first]


def test_corpus_version_citation_ids_distinguish_versions_of_one_official_document():
    from app.legal_corpus import corpus_version_citation_id

    official_id = "LEGITEXT000000000001"
    first = corpus_version_citation_id(official_id, "11111111-1111-4111-8111-111111111111")
    second = corpus_version_citation_id(official_id, "22222222-2222-4222-8222-222222222222")

    assert first != second
    assert first.startswith("CORPUS_VERSION_")
    assert second.startswith("CORPUS_VERSION_")
    assert corpus_version_citation_id(official_id, None) == official_id
    assert corpus_version_citation_id(None, "11111111-1111-4111-8111-111111111111") is None

@pytest.mark.asyncio
async def test_corpus_search_uses_normalized_384d_query_vector_in_hybrid_ranking():
    conn = FakeConn()

    await search_legal_corpus(
        conn,
        "temps de travail fonction publique",
        date(2026, 11, 24),
        limit=12,
        query_embedding=[3.0] + [4.0] + [0.0] * 382,
    )

    assert "vector_ranked AS" in conn.query
    assert "c.embedding_384 <=> $4::vector" in conn.query
    assert "c.embedding_384_model='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'" in conn.query
    assert "c.embedding_384_dimensions=384" in conn.query
    assert conn.args[3].startswith("[0.60000000,0.80000000,")
    assert conn.args[3].endswith("0.00000000]")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "embedding",
    [
        [1.0] * 383,
        [0.0] * 384,
        [float("nan")] + [0.0] * 383,
        [float("inf")] + [0.0] * 383,
    ],
)
async def test_corpus_search_rejects_invalid_query_embeddings_before_database_access(embedding):
    conn = FakeConn()

    with pytest.raises(ValueError):
        await search_legal_corpus(
            conn,
            "temps de travail fonction publique",
            date(2026, 11, 24),
            query_embedding=embedding,
        )

    assert conn.query is None



def test_source_key_resolution_uses_registered_official_and_institutional_sources():
    from app.legal_corpus import resolve_legal_source_key

    assert resolve_legal_source_key({"source_type": "LEGIFRANCE_LEGI"}) == "LEGIFRANCE_PISTE"
    assert resolve_legal_source_key({
        "source_type": "OTHER_OFFICIAL",
        "raw_metadata": {"import_method": "JUSTICE_ADMINISTRATIVE_OPEN_DATA_XML"},
    }) == "JUSTICE_ADMIN_OPEN_DATA"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cdg-35"},
    }) == "CDG35"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cfdt-interco"},
    }) == "CFDT_INTERCO"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cnfpt"},
    }) == "CNFPT"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "dgafp"},
    }) == "DGAFP"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "info-gouv"},
    }) == "INFO_GOUV"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "dgcl"},
    }) == "DGCL"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cdg-44"},
    }) == "CDG44"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "cig-grande-couronne"},
    }) == "CIG_GRANDE_COURONNE"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "wikiterritorial-cnfpt"},
    }) == "CNFPT_WIKITERRITORIAL"
    assert resolve_legal_source_key({
        "source_type": "LEGIFRANCE_LODA",
    }) == "LEGIFRANCE_PISTE"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "arianeweb"},
    }) == "ARIANEWEB"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "landot"},
    }) == "LANDOT"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "weka"},
    }) == "WEKA"
    assert resolve_legal_source_key({
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "raw_metadata": {"source_id": "delibia"},
    }) == "DELIBIA"
    assert resolve_legal_source_key({
        "source_type": "LEGIFRANCE_LODA",
        "source_key": "LEGIFRANCE_PISTE",
    }) == "LEGIFRANCE_PISTE"
    with pytest.raises(ValueError, match="incohérente"):
        resolve_legal_source_key({
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "LEGIFRANCE_PISTE",
            "raw_metadata": {"source_id": "weka"},
        })
    with pytest.raises(ValueError, match="incohérente"):
        resolve_legal_source_key({
            "source_type": "UNREGISTERED_SOURCE",
            "source_key": "LEGIFRANCE_PISTE",
        })
    assert resolve_legal_source_key({"source_type": "INSTITUTIONAL_GUIDANCE"}) is None



@pytest.mark.asyncio
async def test_corpus_import_rejects_full_text_when_source_registry_does_not_allow_it():
    from app.legal_corpus import upsert_legal_document

    class DeniedSourceConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            return {
                "metadata_ingestion_allowed": True,
                "full_text_ingestion_allowed": False,
                "verification_status": "CONDITIONAL",
            }

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = DeniedSourceConn()
    with pytest.raises(ValueError, match="texte intégral"):
        await upsert_legal_document(conn, {
            "source_type": "DILA_CIRCULAIRES",
            "source_id": "CIRCULAIRE_TEST_1",
            "title": "Circulaire de test",
            "document_kind": "CIRCULAR",
            "source_status": "IMPORTED_UNVERIFIED",
            "full_text": "Texte intégral non autorisé à l'ingestion. " * 10,
        })

    assert len(conn.fetchrow_calls) == 1
    assert conn.execute_calls == []



@pytest.mark.asyncio
async def test_institutional_guidance_import_requires_source_and_individual_seed_approval():
    from app.legal_corpus import upsert_legal_document

    class RegistryConn:
        def __init__(self):
            self.fetchrow_calls = []
            self.execute_calls = []

        async def fetchrow(self, query, *args):
            self.fetchrow_calls.append((query, args))
            return {"metadata_ingestion_allowed": True, "full_text_ingestion_allowed": True}

        async def execute(self, query, *args):
            self.execute_calls.append((query, args))

    conn = RegistryConn()
    with pytest.raises(ValueError, match="source et la ressource individuelle"):
        await upsert_legal_document(conn, {
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_id": "unapproved-seed",
            "title": "Ressource non approuvée",
            "document_kind": "PROFESSIONAL_GUIDANCE",
            "full_text": "Contenu documentaire substantiel à titre de test. " * 20,
            "raw_metadata": {
                "source_id": "cnfpt",
                "source_registry_status": "REUSE_APPROVED",
                "reuse_status": "REVIEW_REQUIRED",
            },
        })
    assert len(conn.fetchrow_calls) == 1
    assert conn.execute_calls == []



@pytest.mark.asyncio
async def test_upsert_rejects_source_key_spoofing_before_database_access():
    from app.legal_corpus import upsert_legal_document

    class NeverCalledConn:
        async def fetchrow(self, query, *args):
            raise AssertionError("A spoofed source key must be rejected before database access.")

    with pytest.raises(ValueError, match="incohérente"):
        await upsert_legal_document(NeverCalledConn(), {
            "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "LEGIFRANCE_PISTE",
            "source_id": "WEKA_ARTICLE_1",
            "title": "Article professionnel",
            "document_kind": "PROFESSIONAL_GUIDANCE",
            "raw_metadata": {"source_id": "weka"},
            "full_text": "Texte éditorial de test non autorisé. " * 20,
        })
