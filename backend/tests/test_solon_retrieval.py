from datetime import date

import pytest

from app.solon_retrieval import (
    SOLON_REVISION,
    fuse_document_ranks,
    search_solon_staging_candidates,
    solon_vector_literal,
)


class FakeConn:
    def __init__(self, marker="br-billowing-haze-bd5a1cns"):
        self.marker = marker
        self.calls = []

    async def fetchval(self, sql):
        assert "public.dikevia_staging_guard" in sql
        return self.marker

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return [{"document_id": "doc-1", "source_id": "F496", "distance": 0.1}]


def test_solon_vector_normalization_and_dimension():
    vector = solon_vector_literal([3, 4] + [0] * 766)
    assert vector.startswith("[0.60000000,0.80000000,")
    assert len(vector[1:-1].split(",")) == 768


@pytest.mark.parametrize("values", [[0] * 768, [1] * 384, [float("nan")] * 768,
                                     [float("inf")] * 768])
def test_solon_rejects_bad_vectors(values):
    with pytest.raises(ValueError):
        solon_vector_literal(values)


@pytest.mark.asyncio
async def test_solon_retrieval_preserves_public_policy_and_hash_scope():
    conn = FakeConn()
    result = await search_solon_staging_candidates(
        conn, [1] + [0] * 767, date(2026, 12, 3), 10,
    )
    assert result[0]["source_id"] == "F496"
    sql, args = conn.calls[0]
    assert "private_test_only" in sql
    assert "sr.verification_status='VERIFIED'" in sql
    assert "sr.reuse_basis='OPEN_LICENSE'" in sql
    assert "digest(c.content,'sha256')" in sql
    assert "v.valid_from <= $3::date" in sql
    assert "v.valid_to >= $3::date" in sql
    assert "ORDER BY c.embedding_solon_768 <=> $1::vector" in sql
    assert args[1:] == (SOLON_REVISION, date(2026, 12, 3), 10)


@pytest.mark.asyncio
async def test_solon_retrieval_refuses_other_branches():
    conn = FakeConn("production")
    with pytest.raises(RuntimeError):
        await search_solon_staging_candidates(conn, [1] + [0] * 767, date.today())
    assert conn.calls == []


def test_rank_fusion_deduplicates_and_preserves_consensus():
    result = fuse_document_ranks(
        [["lexical", "common", "common"], ["minilm", "common"], ["common", "solon"]],
        [2.0, 1.0, 1.0],
    )
    assert result[0] == "common"
    assert len(result) == len(set(result)) == 4
    assert fuse_document_ranks([["a", "a", "b"], ["b"]], [1.0, 1.0]) == ["b", "a"]
    assert fuse_document_ranks([], []) == []


@pytest.mark.parametrize("weights", [[0], [-1], [float("nan")], []])
def test_rank_fusion_refuses_invalid_weights(weights):
    with pytest.raises(ValueError):
        fuse_document_ranks([["a"]], weights)
