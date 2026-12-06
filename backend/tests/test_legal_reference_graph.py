import pytest

from app.legal_reference_graph import build_reference_graph, graph_queries


def source(text, **overrides):
    return dict({
        "source_id": "guide-public", "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT", "excerpt": text, "full_text": text,
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }, **overrides)


def test_graph_connects_guides_to_specific_public_articles():
    passage = "CGFP : article L. 612-1. Voir aussi l'article 5 du décret n° 2004-777 et l'article 10 du décret n° 2004-777."
    edges = build_reference_graph([source(passage)])
    assert [(e.origin, e.kind, e.target) for e in edges] == [
        ("guide-public", "CGFP_ARTICLE", "L612-1"),
        ("guide-public", "REGULATORY_ARTICLE", "décret 2004-777 article 5"),
        ("guide-public", "REGULATORY_ARTICLE", "décret 2004-777 article 10"),
    ]
    local, code, regulatory = graph_queries(edges)
    assert local == ["Code général de la fonction publique — article L612-1", "décret 2004-777 article 5"]
    assert code == ["article L612-1"]
    assert regulatory == ["décret 2004-777 article 5", "décret 2004-777 article 10"]


def test_explicit_code_attribution_and_identifier_only():
    passage = "CGFP. Article L. 123-4 du code du travail. Article L. 822-1 du code général de la fonction publique. LEGIARTI000000000001"
    edges = build_reference_graph([source(passage)])
    assert {e.target for e in edges} == {"L822-1", "LEGIARTI000000000001"}
    assert all("code du travail" not in str(e) for e in edges)


@pytest.mark.parametrize("patch", [
    {"private_test_only": True}, {"raw_metadata": {"private_test_only": "true"}},
    {"source_type": "LOCAL_DOCUMENT"}, {"source_type": "PERSONAL_DOCUMENT"},
    {"reference_role": "FACTUAL_CONTEXT_ONLY"}, {"transfer_status": "RESTRICTED"},
    {"content_kind": "METADATA"}, {"citation_integrity": {"valid": True}},
    {"citation_integrity": {"valid": False, "text_hash_verified": True}},
    {"full_text": "unrelated"},
])
def test_graph_rejects_noncanonical_or_private_sources(patch):
    assert build_reference_graph([source("CGFP article L612-1", **patch)]) == ()


def test_duplicates_cycles_and_budget():
    passage = "CGFP article L612-1. CGFP article L612-1. LEGIARTI000000000001."
    edges = build_reference_graph([
        source(passage, source_id="LEGIARTI000000000001"),
        source(passage, source_id="another-public-guide"),
    ])
    assert len(edges) == 3
    assert graph_queries(edges, searched=["article L612-1"], limit=1)[1] == []
    many = [source(f"CGFP article L612-{i}", source_id=f"guide-{i}") for i in range(1, 100)]
    assert len(build_reference_graph(many)) == 24
    assert len(graph_queries(build_reference_graph(many), limit=50)[0]) == 3
    assert graph_queries(edges, limit=0) == ([], [], [])



def test_explicit_article_lists_not_ranges_or_mixed_codes():
    text = "Articles L. 612-1, L. 612-2 et L. 612-3 du CGFP. Articles 1 et 5 du décret n° 2004-777. Articles L. 123-1 et L. 123-2 du code du travail."
    edges = build_reference_graph([source(text)])
    assert {e.target for e in edges} == {
        "L612-1", "L612-2", "L612-3", "décret 2004-777 article 1", "décret 2004-777 article 5",
    }
    assert build_reference_graph([source("Articles 1 à 5 du décret n° 2004-777.")]) == ()
