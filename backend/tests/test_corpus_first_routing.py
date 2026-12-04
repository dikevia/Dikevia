from app import orchestrator


def test_local_coverage_requires_verified_normative_version(monkeypatch):
    monkeypatch.setattr(orchestrator, "_classify_permanent_source_scope",
                        lambda *args: {"analysis_eligible": True, "claim_eligible": True})
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target",
                        lambda axes, item, target: axes[0] == "covered")
    source = {
        "source_id": "official", "source_type": "LEGIFRANCE_LODA",
        "document_kind": "DECREE", "official_source": True,
        "version_status": "IN_FORCE", "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "content_kind": "FULL_TEXT", "excerpt": "Official excerpt",
        "full_text": "Official excerpt", "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    assert orchestrator._local_normative_coverage([[source]], ["covered"], "FPT")
    assert not orchestrator._local_normative_coverage([[source]], ["covered", "missing"], "FPT")
    for patch in (
        {"source_type": "INSTITUTIONAL_GUIDANCE"},
        {"version_status": "UNKNOWN"},
        {"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"},
        {"private_test_only": True},
        {"citation_integrity": {"valid": True, "text_hash_verified": False}},
    ):
        assert not orchestrator._local_normative_coverage([[{**source, **patch}]], ["covered"], "FPT")
