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
    assert graph_queries(edges, searched=["article L612-1"], limit=1)[1] == ["LEGIARTI000000000001"]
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



def test_second_hop_only_follows_exact_retrieved_target():
    from app.legal_reference_graph import second_hop_queries
    first = "Code général de la fonction publique — article L612-1"
    exact = source("Article L612-2 du CGFP.", source_id="resolved", title=first)
    unrelated = source("Article L999-9 du CGFP.", source_id="unrelated",
                       title="Code général de la fonction publique — article L612-3")
    result = second_hop_queries([unrelated, exact], [first])
    assert result == (["Code général de la fonction publique — article L612-2"],
                      ["article L612-2"], [])
    assert second_hop_queries([unrelated], [first]) == ([], [], [])
    assert second_hop_queries([exact], [first], searched=result[0] + result[1]) == ([], [], [])


def test_second_hop_rejects_private_and_wrong_regulatory_article():
    from app.legal_reference_graph import second_hop_queries
    exact = source("Article L612-2 du CGFP.", document_kind="DECREE",
                   official_number="2004-777", raw_metadata={"article": "5"})
    attempted = ["décret 2004-777 article 5"]
    assert second_hop_queries([exact], attempted)[1] == ["article L612-2"]
    for patch in ({"raw_metadata": {"article": "1"}},
                  {"source_type": "LOCAL_COLLECTIVITY_DOCUMENT"},
                  {"citation_integrity": {"valid": False, "text_hash_verified": True}}):
        assert second_hop_queries([{**exact, **patch}], attempted) == ([], [], [])


def test_second_hop_bounded_and_no_self_cycle():
    from app.legal_reference_graph import second_hop_queries
    first = "Code général de la fonction publique — article L612-1"
    exact = source("CGFP article L612-1. CGFP article L612-2. CGFP article L612-3.",
                   title=first)
    local, code, regulatory = second_hop_queries([exact], [first], searched=["article L612-1"])
    assert local == ["Code général de la fonction publique — article L612-2"]
    assert code == ["article L612-2"]
    assert regulatory == []


def test_official_id_reserves_one_live_lookup_within_existing_budget():
    edges = build_reference_graph([source(
        "CGFP article L612-1. CGFP article L612-2. LEGIARTI000000000001."
    )])
    assert graph_queries(edges)[1] == ["article L612-1", "LEGIARTI000000000001"]
    assert graph_queries(edges, searched=["LEGIARTI000000000001"])[1] == [
        "article L612-1", "article L612-2"
    ]


def test_trusted_snapshot_discovers_internal_references_without_certifying_law():
    text = ("Voir l'article D. 124-24 et les articles L. 132-9-5, L. 231-1. "
            "Les articles L. 123-1 et L. 123-2 du code du travail. "
            "Les articles D. 132-34 à D. 132-40. "
            "Voir l'article D. 124-25.")
    item = source(text, source_type="CGFP_SNAPSHOT", source_key="CGFP_SNAPSHOT",
                  raw_metadata={"owner_trust_status": "TRUSTED_BY_PROJECT_OWNER",
                                "article": "D124-25"})
    assert {edge.target for edge in build_reference_graph([item])} == {
        "D124-24", "L132-9-5", "L231-1",
    }
    assert not build_reference_graph([{**item, "source_key": "OTHER"}])
    assert not build_reference_graph([{**item, "raw_metadata": {"article": "D124-25"}}])
    assert not build_reference_graph([{**item, "private_test_only": True}])


def test_persistent_snapshot_keys_bound_to_exact_snapshot_and_text():
    import hashlib
    from app.legal_reference_graph import cgfp_snapshot_citation_keys

    text = "Voir l'article D. 124-24 et l'article L. 123-1 du code du travail."
    meta = {
        "owner_trust_status": "TRUSTED_BY_PROJECT_OWNER",
        "article": "D124-25",
        "snapshot_sha256": "4752c5a89453b53784bd074d427dfca9253b161369eb960f0082757dbd12d113",
    }
    item = source(text, source_type="CGFP_SNAPSHOT", source_key="CGFP_SNAPSHOT",
                  raw_metadata=meta, raw_payload=dict(meta),
                  text_sha256=hashlib.sha256(text.encode()).hexdigest())
    assert cgfp_snapshot_citation_keys(item) == (("CGFP_ARTICLE", "D124-24"),)
    for patch in (
        {"text_sha256": "a" * 64},
        {"raw_payload": {**meta, "article": "D124-26"}},
        {"raw_payload": {**meta, "private_test_only": True}},
        {"raw_metadata": {**meta, "snapshot_sha256": "b" * 64}},
    ):
        assert cgfp_snapshot_citation_keys({**item, **patch}) == ()


def test_second_hop_resolves_verified_dila_version_alias_not_internal_citation_key():
    from app.legal_reference_graph import second_hop_queries

    version = "LEGIARTI000000000001"
    exact = source(
        "Article L612-2 du CGFP.",
        source_id="CORPUS_VERSION_fixture",
        source_type="LEGIFRANCE_LEGI",
        source_key="DILA_LEGI_OPEN_DATA",
        source_version_id=version,
        citation_integrity={"valid": True, "text_hash_verified": True,
                            "dila_legi_provenance_verified": True},
    )
    assert second_hop_queries([exact], [version])[1] == ["article L612-2"]
    for patch in (
        {"source_version_id": "LEGIARTI000000000002"},
        {"source_key": "OTHER"},
        {"source_type": "INSTITUTIONAL_GUIDANCE"},
        {"citation_integrity": {"valid": True, "text_hash_verified": True}},
        {"private_test_only": True},
        {"source_id": "LEGIARTI000000000002"},
    ):
        assert second_hop_queries([{**exact, **patch}], [version]) == ([], [], [])


def test_literal_selected_fragments_recover_links_without_crossing_fragment_boundaries():
    first = "Le texte définit les conditions de la procédure territoriale. Voir l’article L. 612-2"
    second = "du CGFP. La décision est prise dans les cas de l'article L. 612-3 du CGFP."
    selected = source(first + "\n\n" + second, full_text=first + " pour le contexte. " + second)
    assert build_reference_graph([selected]) == ()
    assert [edge.target for edge in build_reference_graph([selected], allow_fragmented=True)] == ["L612-3"]
    swapped = {**selected, "excerpt": first + "\n\n" + second.replace("612-3", "612-4")}
    assert build_reference_graph([swapped], allow_fragmented=True) == ()


def test_second_hop_recovers_reference_in_a_separate_literal_fragment():
    from app.legal_reference_graph import second_hop_queries

    title = "Code général de la fonction publique — article L612-1"
    first = "Le premier paragraphe fixe les conditions de la procédure."
    last = "Cette formalité est régie par l'article L612-2 du CGFP."
    target = source(first + "\n\n" + last, full_text=first + " Un paragraphe omis. " + last, title=title)
    assert second_hop_queries([target], [title]) == ([], [], [])
    assert second_hop_queries([target], [title], allow_fragmented=True)[1] == ["article L612-2"]


def test_verified_dila_cgfp_resolves_present_code_without_importing_foreign_articles():
    passage = "Les articles L. 612-2 et L. 612-3 du présent code s'appliquent. L'article L. 123-1 du code du travail est exclu."
    document = source(
        passage, source_type="LEGIFRANCE_LEGI", source_key="DILA_LEGI_OPEN_DATA", document_kind="CODE",
        raw_metadata={"instrument_id": "LEGITEXT000044416551", "article": "L612-1"},
        citation_integrity={"valid": True, "text_hash_verified": True, "dila_legi_provenance_verified": True},
    )
    assert build_reference_graph([document]) == ()
    assert [edge.target for edge in build_reference_graph([document], allow_fragmented=True)] == ["L612-2", "L612-3"]
    document["raw_metadata"]["instrument_id"] = "LEGITEXT000006072050"
    assert build_reference_graph([document], allow_fragmented=True) == ()


def test_extra_passage_links_cannot_displace_existing_bounded_local_leads():
    prefix = "Le premier paragraphe fixe les conditions de la procédure."
    suffix = "Cette formalité est régie par l'article L612-7 du CGFP."
    fragmented = source(prefix + "\n\n" + suffix, full_text=prefix + " Passage omis. " + suffix)
    legacy = source("Article L612-2 du CGFP. Article L612-3 du CGFP.", source_id="legacy")
    previous, _, _ = graph_queries(build_reference_graph([fragmented, legacy]), limit=2)
    expanded, _, _ = graph_queries(build_reference_graph([fragmented, legacy], allow_fragmented=True), limit=2)
    assert previous == expanded
