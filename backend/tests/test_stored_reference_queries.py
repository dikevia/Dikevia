import uuid

import pytest

from app.legal_reference_graph import stored_reference_queries


class Connection:
    def __init__(self, rows=()):
        self.rows = rows
        self.calls = []

    async def fetch(self, query, *args):
        self.calls.append(args)
        return self.rows


def source(**patch):
    return dict({
        "version_id": uuid.uuid4(), "source_id": "guide",
        "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT",
        "full_text": "Article L612-1 du CGFP.",
        "excerpt": "Article L612-1 du CGFP.",
        "text_sha256": "a" * 64,
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }, **patch)


def edge(origin, kind, key, digest=None):
    return {"origin_version_id": origin["version_id"],
            "origin_text_sha256": digest or origin["text_sha256"],
            "target_kind": kind, "target_key": key}


@pytest.mark.asyncio
async def test_stored_edges_bound_to_retrieved_version_and_hash():
    origin = source()
    conn = Connection([
        edge(origin, "CGFP_ARTICLE", "L612-2"),
        edge(origin, "CGFP_ARTICLE", "L999-1", "b" * 64),
        edge(source(), "CGFP_ARTICLE", "L999-2"),
        edge(origin, "CGFP_ARTICLE", "not a reference"),
        edge(origin, "REGULATORY_ARTICLE", "décret 2004-777 article 5"),
    ])
    result = await stored_reference_queries(conn, [origin])
    assert result == (["Code général de la fonction publique — article L612-2", "décret 2004-777 article 5"],
                      ["article L612-2"], ["décret 2004-777 article 5"])
    assert conn.calls == [([origin["version_id"]], ["a" * 64])]


@pytest.mark.asyncio
async def test_stored_edges_never_query_private_or_unverified_origins():
    conn = Connection()
    records = [
        source(private_test_only=True),
        source(source_type="LOCAL_COLLECTIVITY_DOCUMENT"),
        source(citation_integrity={"valid": False, "text_hash_verified": True}),
        source(text_sha256="invalid"),
        source(version_id="invalid"),
    ]
    assert await stored_reference_queries(conn, records) == ([], [], [])
    assert not conn.calls


@pytest.mark.asyncio
async def test_stored_queries_limit_and_deduplicate():
    origin = source()
    conn = Connection([edge(origin, "CGFP_ARTICLE", f"L612-{i}") for i in range(1, 8)])
    result = await stored_reference_queries(conn, [origin], searched=[
        "Code général de la fonction publique — article L612-1", "article L612-1"], limit=1)
    assert result == (["Code général de la fonction publique — article L612-2"],
                      ["article L612-2"], [])
