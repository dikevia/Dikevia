from app import orchestrator


def test_private_bip_cards_are_founder_only_and_literal(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    source = {
        "source_id": "BIP:abc", "source_key": "CIG_PETITE_COURONNE",
        "version_id": "v1", "title": "Fiche",
        "raw_metadata": {"private_test_only": True},
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "excerpt": "Page 1: Un extrait documentaire suffisamment long.",
        "full_text": "Un extrait documentaire suffisamment long.",
        "page_start": 1,
    }
    assert not orchestrator._private_bip_cards([[source]], ["axe"], "FPT")
    cards = orchestrator._private_bip_cards([[source]], ["axe"], "FPT", authorized=True)
    assert len(cards) == 1
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["private_test_only"] is True
    assert cards[0]["excerpt"] == source["full_text"]
    assert not orchestrator._private_bip_cards([[{**source, "excerpt": "Un passage inventé suffisamment long."}]], ["axe"], "FPT", authorized=True)
