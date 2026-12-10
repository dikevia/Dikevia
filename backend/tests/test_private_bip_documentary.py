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


def test_private_bip_cards_rank_best_passage_and_respect_declared_status(monkeypatch):
    # Simulate permissive first-stage retrieval. Do not copy private BIP text.
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)

    def source(identifier, title, passage, page=1):
        return {
            "source_id": "BIP:" + identifier, "source_key": "CIG_PETITE_COURONNE",
            "version_id": "v1", "title": title,
            "raw_metadata": {"private_test_only": True},
            "content_kind": "FULL_TEXT",
            "citation_integrity": {"valid": True, "text_hash_verified": True},
            "excerpt": passage, "full_text": passage, "page_start": page,
        }

    first = source("defense", "Procédure disciplinaire", "Le document contient diverses informations administratives.")
    better = source("defense", "Procédure disciplinaire",
                    "La procédure disciplinaire comprend la préparation de la défense.", page=2)
    unrelated = source("pay", "Rémunération", "Un document traite du régime indemnitaire.")
    contract = source("contract", "Conseil de discipline des agents contractuels",
                      "La procédure disciplinaire des agents contractuels.")
    question = "Je suis fonctionnaire territorial titulaire. Comment préparer ma défense en procédure disciplinaire ?"
    cards = orchestrator._private_bip_cards(
        [[first, unrelated, contract], [better]], ["procédure disciplinaire"], "FPT",
        authorized=True, question=question, agent_status="TITULAIRE_EXPLICIT",
    )
    assert [card["title"] for card in cards] == ["Procédure disciplinaire"]
    assert cards[0]["page_start"] == 2
    assert cards[0]["excerpt"] == better["excerpt"]
    assert "_document_identity" not in cards[0]
    assert cards[0]["analysis_eligible"] is False
    # Keep contract guidance when the user explicitly requests a comparison.
    comparison = orchestrator._private_bip_cards(
        [[contract]], ["procédure disciplinaire"], "FPT",
        authorized=True,
        question="Comment se déroule le conseil de discipline des agents contractuels ?",
        agent_status="TITULAIRE_EXPLICIT",
    )
    assert len(comparison) == 1


def test_private_bip_schedule_question_rejects_unrelated_pay_and_career(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    def source(identifier, title, passage):
        return {"source_id": "BIP:" + identifier, "source_key": "CIG_PETITE_COURONNE",
                "version_id": "v1", "title": title, "raw_metadata": {"private_test_only": True},
                "content_kind": "FULL_TEXT", "citation_integrity": {"valid": True, "text_hash_verified": True},
                "excerpt": passage, "full_text": passage, "page_start": 1}
    pay = source("pay", "Complément de traitement indiciaire", "Le complément de traitement indiciaire concerne certains établissements.")
    career = source("career", "Avancement d’échelon", "Le tableau présente les cadres d’emplois et les durées d’avancement.")
    schedule = source("schedule", "Cycles de travail", "Les cycles de travail sont présentés au comité social territorial.")
    cards = orchestrator._private_bip_cards([[pay, career, schedule]], ["temps de travail"], "FPT",
        authorized=True, question="Mon employeur modifie mes horaires de travail sans consulter le CST.")
    assert [card["title"] for card in cards] == ["Cycles de travail"]


def test_private_bip_longer_reference_passage_stays_local_and_literal(monkeypatch):
    monkeypatch.setattr(orchestrator, "_source_relevant_for_target", lambda *args: True)
    prefix = "La procédure disciplinaire est abordée dans ce document. " * 9
    passage = prefix + "CGFP article L. 532-4. Décret n° 89-677."
    source = {
        "source_id": "BIP:synthetic", "source_key": "CIG_PETITE_COURONNE",
        "version_id": "v1", "title": "Procédure disciplinaire",
        "raw_metadata": {"private_test_only": True},
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "excerpt": passage, "full_text": passage, "page_start": 3,
    }
    reference_passages = []
    cards = orchestrator._private_bip_cards(
        [[source]], ["discipline"], "FPT", authorized=True,
        reference_passages=reference_passages,
    )
    assert len(cards) == 1
    assert len(cards[0]["excerpt"]) <= 400
    assert "L. 532-4" not in str(cards)
    assert reference_passages == [passage]
    assert orchestrator._private_bip_public_leads(reference_passages) == (
        ["article L532-4"], ["décret 89-677"],
    )
    reference_passages.clear()
    orchestrator._private_bip_cards(
        [[source]], ["discipline"], "FPT", authorized=False,
        reference_passages=reference_passages,
    )
    assert reference_passages == []
    orchestrator._private_bip_cards(
        [[{**source, "full_text": prefix}]], ["discipline"], "FPT",
        authorized=True, reference_passages=reference_passages,
    )
    assert reference_passages == [cards[0]["excerpt"]]
    assert orchestrator._private_bip_public_leads(reference_passages) == ([], [])
