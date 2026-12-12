from datetime import date

import pytest

from app.local_corpus import search_local_documents


class FakeConn:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def fetch(self, query, *args):
        self.calls.append((query, args))
        return self.rows


def local_row(**overrides):
    row = {
        "id": "00000000-0000-0000-0000-000000000123",
        "title": "Délibération sur le temps de travail",
        "document_type": "DELIBERATION",
        "official_number": "DEL-2024-12",
        "official_url": None,
        "adopted_at": date(2023, 12, 15),
        "published_at": date(2023, 12, 20),
        "effective_from": date(2024, 1, 1),
        "effective_to": None,
        "validation_status": "VERIFIED_APPLICABLE",
        "scan_status": "CLEAN",
        "sha256": "a" * 64,
        "extracted_sha256": "a" * 64,
        "extraction_status": "EXTRACTED",
        "collectivity_name": "Ville de Saint-Étienne",
        "collectivity_code": "VILLE_SAINT_ETIENNE",
        "relevance": 0.8,
        "excerpt": "Extrait contrôlé de la délibération.",
    }
    row.update(overrides)
    return row


@pytest.mark.asyncio
async def test_local_search_is_tenant_scoped_clean_and_validated():
    conn = FakeConn([local_row()])
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2024, 6, 1),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    assert len(results) == 1
    assert results[0]["source_type"] == "LOCAL_DOCUMENT"
    assert results[0]["temporal_status"] == "VERIFIED_APPLICABLE"
    assert results[0]["citation_integrity"]["valid"] is True
    sql, args = conn.calls[0]
    assert "dt.organization_id=$1::uuid" in sql
    assert "d.scan_status='CLEAN'" in sql
    assert "dv.scan_status='CLEAN'" in sql
    assert args[0] == "00000000-0000-0000-0000-000000000001"


@pytest.mark.asyncio
async def test_local_search_marks_unverified_and_out_of_date_documents_unusable():
    conn = FakeConn([
        local_row(validation_status="COLLECTED_UNVERIFIED"),
        local_row(id="00000000-0000-0000-0000-000000000124",
                  effective_to=date(2023, 12, 31)),
    ])
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2024, 6, 1),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    assert results[0]["temporal_status"] == "LOCAL_VALIDATION_INCOMPLETE"
    assert results[1]["temporal_status"] == "NOT_APPLICABLE_ON_REQUESTED_DATE"


@pytest.mark.asyncio
async def test_local_search_refuses_employer_name_without_selected_collectivity_id():
    conn = FakeConn([local_row()])
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2024, 6, 1)
    )
    assert results == []
    assert conn.calls == []


@pytest.mark.asyncio
async def test_local_search_does_not_mix_local_documents_into_national_employer():
    conn = FakeConn([local_row()])
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "NATIONAL", "temps de travail", date(2024, 6, 1)
    )
    assert results == []
    assert conn.calls == []


@pytest.mark.asyncio
async def test_local_search_refuses_hash_mismatch():
    conn = FakeConn([local_row(extracted_sha256="b" * 64)])
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2024, 6, 1),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    assert results[0]["citation_integrity"]["valid"] is False



def test_local_document_temporal_status_can_be_checked_at_multiple_period_dates():
    from app.local_corpus import local_document_temporal_status

    start = date(2024, 1, 1)
    end = date(2024, 12, 31)
    assert local_document_temporal_status(
        start, end, "VERIFIED_HISTORICAL", date(2024, 6, 30)
    ) == "VERIFIED_APPLICABLE"
    assert local_document_temporal_status(
        start, end, "VERIFIED_HISTORICAL", date(2025, 1, 1)
    ) == "NOT_APPLICABLE_ON_REQUESTED_DATE"
    assert local_document_temporal_status(
        None, end, "VERIFIED_APPLICABLE", date(2024, 6, 30)
    ) == "TEMPORAL_SCOPE_INCOMPLETE"


@pytest.mark.asyncio
async def test_local_search_strips_ts_headline_markup_from_evidence_excerpt():
    conn = FakeConn([
        local_row(excerpt="Extrait <b>contrôlé</b> de la <B>délibération</B>."),
    ])
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2024, 6, 1),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    assert results[0]["excerpt"] == "Extrait contrôlé de la délibération."
    assert results[0]["text"] == results[0]["excerpt"]


@pytest.mark.asyncio
async def test_local_search_uses_exact_selected_collectivity_for_any_fpt_employer():
    conn = FakeConn([local_row(collectivity_name="Ville de Lyon", collectivity_code="VILLE_LYON")])
    selected_id = "00000000-0000-0000-0000-000000000456"
    results = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Lyon", "temps de travail", date(2024, 6, 1),
        collectivity_id=selected_id,
    )
    assert len(results) == 1
    sql, args = conn.calls[0]
    assert "c.id=$5::uuid" in sql
    assert args[0] == "00000000-0000-0000-0000-000000000001"
    assert args[4] == selected_id
    assert args[1] == "temps de travail"
    assert len(args) == 5


@pytest.mark.asyncio
async def test_pending_local_document_diagnostic_is_count_only_and_tenant_scoped():
    from app.local_corpus import count_pending_local_documents

    conn = FakeConn([{"pending_count": 3}])
    org = "00000000-0000-0000-0000-000000000001"
    collectivity = "00000000-0000-0000-0000-000000000456"
    assert await count_pending_local_documents(conn, org, None, ["temps de travail"]) == 0
    assert conn.calls == []
    assert await count_pending_local_documents(conn, org, collectivity, ["", "ab"]) == 0
    assert conn.calls == []
    assert await count_pending_local_documents(
        conn, org, collectivity, ["temps de travail", "temps de travail", "congés"]
    ) == 3
    sql, args = conn.calls[0]
    assert "dt.organization_id=$1::uuid" in sql
    assert "d.collectivity_id=$2::uuid" in sql
    assert "count(DISTINCT d.id)" in sql
    assert "d.scan_status IN ('NOT_SCANNED','CLEAN')" in sql
    assert "dv.scan_status IN ('NOT_SCANNED','CLEAN')" in sql
    assert "extracted_text" not in sql
    assert "d.title" not in sql
    assert args == (org, collectivity, ["temps de travail", "congés"])


@pytest.mark.asyncio
async def test_founder_archive_approval_is_context_only_and_bound_to_hashes():
    from app.orchestrator import _approved_local_documentary_section

    conn = FakeConn([local_row(
        document_type="LOCAL_REFERENCE",
        validation_status="COLLECTED_UNVERIFIED",
        effective_from=None,
        scan_status="NOT_SCANNED",
        founder_approved_text=True,
    )])
    result = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2026, 12, 3),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    source = result[0]
    assert source["founder_approved_text"] is True
    assert source["claim_eligible"] is False
    assert source["analysis_eligible"] is False
    assert source["reference_role"] == "FACTUAL_CONTEXT_ONLY"
    assert source["temporal_status"] == "TEMPORAL_SCOPE_INCOMPLETE"
    assert source["validation_status"] == "COLLECTED_UNVERIFIED"
    assert source["citation_integrity"]["verification_scope"] == "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND"
    sql, _ = conn.calls[0]
    assert "d.scan_engine=dv.scan_engine" in sql
    assert "FOUNDER_TEXT_V1:" in sql
    assert "digest(dt.extracted_text, 'sha256')" in sql
    assert "c.code='VILLE_SAINT_ETIENNE'" in sql
    assert "d.sha256=dt.sha256" in sql
    assert "dv.sha256=dt.sha256" in sql
    assert source["excerpt"] in _approved_local_documentary_section([source])
    for changed in (
        {"founder_approved_text": False},
        {"analysis_eligible": True},
        {"claim_eligible": True},
        {"semantic_relevance": "UNRELATED"},
        {"research_axis_relevant": False},
        {"temporal_status": "NOT_APPLICABLE_ON_REQUESTED_DATE"},
        {"validation_status": "REPEALED"},
        {"citation_integrity": {"valid": False}},
        {"source_type": "PERSONAL_DOCUMENT"},
    ):
        assert _approved_local_documentary_section([{**source, **changed}]) == ""
    conn.rows = [local_row(
        scan_status="NOT_SCANNED", founder_approved_text=True,
        extracted_sha256="b" * 64,
    )]
    invalid = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001",
        "Ville de Saint-Étienne", "temps de travail", date(2026, 12, 3),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    assert invalid[0].get("founder_approved_text") is not True
    assert _approved_local_documentary_section(invalid) == ""


@pytest.mark.asyncio
async def test_selected_collectivity_resolution_is_exact_and_tenant_scoped():
    from app.local_corpus import resolve_selected_collectivity

    org = "00000000-0000-0000-0000-000000000001"
    selected = "00000000-0000-0000-0000-000000000456"
    conn = FakeConn([{"id": selected}])
    assert await resolve_selected_collectivity(conn, org, "NATIONAL") is None
    assert conn.calls == []
    assert await resolve_selected_collectivity(conn, org, "VILLE_SAINT_ETIENNE") == selected
    sql, args = conn.calls[-1]
    assert "organization_id=$1::uuid" in sql
    assert "lower(name)=lower($2)" in sql
    assert "upper(code)=upper($2)" in sql
    assert "LIMIT 2" in sql
    assert args == (org, "VILLE_SAINT_ETIENNE")
    conn.rows = []
    assert await resolve_selected_collectivity(conn, org, "Ville inconnue") is None
    conn.rows = [{"id": selected}, {"id": org}]
    assert await resolve_selected_collectivity(conn, org, "Nom ambigu") is None


@pytest.mark.asyncio
async def test_local_crosscheck_links_only_supported_public_axes(monkeypatch):
    from app import orchestrator

    monkeypatch.setattr(orchestrator.settings, "juris_corpus_crosscheck_enabled", True)
    monkeypatch.setattr(orchestrator, "_is_public_documentary_source",
                        lambda s: s.get("source_type") == "LEGIFRANCE_API")
    conn = FakeConn([local_row(document_type="LOCAL_REFERENCE",
                              scan_status="NOT_SCANNED", founder_approved_text=True,
                              effective_from=None, validation_status="COLLECTED_UNVERIFIED")])
    sources = await search_local_documents(
        conn, "00000000-0000-0000-0000-000000000001", "VILLE_SAINT_ETIENNE",
        "temps de travail", date(2026, 12, 10),
        collectivity_id="00000000-0000-0000-0000-000000000456",
    )
    local = sources[0]
    local["research_axis_matches"] = ["temps de travail", "congés"]
    public = {"source_id": "law", "source_type": "LEGIFRANCE_API"}
    claims = [{"source_id": "law", "axis": "temps de travail"},
              {"source_id": local["source_id"], "axis": "congés"}]
    answer = orchestrator._approved_local_documentary_section([local, public], validated_claims=claims)
    assert "Point de rapprochement avec les règles nationales : temps de travail." in answer
    assert "congés" not in answer
    assert "ne démontre ni leur applicabilité ni leur conformité" in answer
    assert local["analysis_eligible"] is False and local["claim_eligible"] is False
    assert "Point de rapprochement" not in orchestrator._approved_local_documentary_section([local, public])


@pytest.mark.asyncio
async def test_batched_local_search_preserves_per_axis_limit_and_same_security_predicates():
    from app.local_corpus import search_local_document_hits

    rows = [local_row(), local_row(extracted_sha256="b" * 64)]
    org = "00000000-0000-0000-0000-000000000001"
    coll = "00000000-0000-0000-0000-000000000456"
    when = date(2024, 6, 1)
    original = FakeConn(rows)
    expected = await search_local_documents(original, org, "Ville", "temps de travail", when, collectivity_id=coll)
    conn = FakeConn(rows)
    result = await search_local_document_hits(
        conn, org, "Ville", ["temps de travail", "congés", "temps de travail"], when, collectivity_id=coll,
    )
    assert result == expected
    assert len(conn.calls) == 1
    sql, args = conn.calls[0]
    assert original.calls[0][0].replace("plainto_tsquery('french', $2)", "plainto_tsquery('french', axes.query)") in sql
    assert "CROSS JOIN LATERAL" in sql and "LIMIT $3" in sql
    assert args == (org, ["temps de travail", "congés"], 5, original.calls[0][1][3], coll)
    assert result[1]["citation_integrity"]["valid"] is False


@pytest.mark.asyncio
async def test_batched_local_search_requires_collectivity_and_bounded_axes():
    from app.local_corpus import search_local_document_hits

    conn = FakeConn([])
    when = date(2024, 6, 1)
    assert await search_local_document_hits(conn, "org", "NATIONAL", ["congés"], when) == []
    assert await search_local_document_hits(conn, "org", "Ville", ["", "ab"], when, collectivity_id="coll") == []
    with pytest.raises(ValueError):
        await search_local_document_hits(conn, "org", "Ville", [f"axe {i}" for i in range(6)], when, collectivity_id="coll")
    assert not conn.calls
