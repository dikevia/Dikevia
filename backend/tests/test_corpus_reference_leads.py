from app import orchestrator


def test_corpus_reference_leads_include_public_guidance_and_exclude_private(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    source = {
        "source_id": "guide", "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "excerpt": "CGFP article L. 822-1. décret n° 2002-60.",
    }
    assert orchestrator._corpus_reference_leads([[source]], ["axe"], "FPT") == (
        ["article L822-1"], ["décret 2002-60"])
    assert orchestrator._corpus_reference_leads([[{**source, "private_test_only": True}]], ["axe"], "FPT") == ([], [])
    assert orchestrator._corpus_reference_leads([[{**source, "citation_integrity": {"valid": False}}]], ["axe"], "FPT") == ([], [])



def test_graph_adapter_keeps_corpus_scope_and_existing_gates(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, item, target: target == "FPT" and item["source_id"] != "irrelevant")
    text = "L'article 5 du décret n° 2004-777 et le CGFP article L612-1."
    source = {
        "source_id": "guide", "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT", "excerpt": text, "full_text": text,
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    assert orchestrator._legal_graph_queries([[source]], ["axe"], "FPT") == (
        ["Code général de la fonction publique — article L612-1", "décret 2004-777 article 5"],
        ["article L612-1"], ["décret 2004-777 article 5"])
    for patch in ({"source_id": "irrelevant"}, {"private_test_only": True},
                  {"citation_integrity": {"valid": False, "text_hash_verified": True}}):
        assert orchestrator._legal_graph_queries([[{**source, **patch}]], ["axe"], "FPT") == ([], [], [])
    assert orchestrator._legal_graph_queries([[source]], ["axe"], "FPH") == ([], [], [])


def test_corpus_reference_leads_keep_distinct_pages_from_same_guide(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    source = {
        "source_id": "guide-contractuel", "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    first = {**source, "excerpt": "Le guide présente les droits des contractuels."}
    second = {**source, "excerpt": "Le CGFP, article L. 332-8, encadre le recrutement."}
    third = {**source, "excerpt": "Le décret n° 88-145 concerne les contractuels territoriaux."}
    assert orchestrator._corpus_reference_leads(
        [[first, second], [second, third]], ["contractuels"], "FPT",
    ) == (["article L332-8"], ["décret 88-145"])


def test_corpus_reference_leads_distinct_pages_keep_existing_limits(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    source = {
        "source_id": "guide-contractuel", "source_type": "INSTITUTIONAL_GUIDANCE",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    rows = [{**source, "excerpt": f"CGFP article L. 332-{i}. décret n° 88-{i}."}
            for i in range(1, 6)]
    assert orchestrator._corpus_reference_leads([rows], ["contractuels"], "FPT") == (
        ["article L332-1", "article L332-2", "article L332-3"],
        ["décret 88-1", "décret 88-2", "décret 88-3"],
    )
