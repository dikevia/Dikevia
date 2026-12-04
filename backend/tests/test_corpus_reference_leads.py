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
