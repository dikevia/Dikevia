from app.documentary_rules import documentary_rule_leads, exact_documentary_rule_passage
from app.orchestrator import _literal_documentary_answer

QUESTION = "Puis-je récupérer mes heures supplémentaires plutôt que demander leur indemnisation ?"
PASSAGE = "La compensation des heures supplémentaires peut être réalisée, en tout ou partie, sous la forme d'un repos compensateur. Une même heure supplémentaire ne peut donner lieu à la fois à un repos compensateur et à une indemnisation au titre du présent décret."


def source():
    return dict(
        source_id="CORPUS_VERSION_test", official_source_id="LEGIARTI000006207436",
        source_version_id="LEGIARTI000006207436", source_type="LEGIFRANCE_LEGI",
        title="Décret 2002-60 — article 3", official_number="2002-60", article="3",
        source_key="DILA_LEGI_OPEN_DATA", source_registry_status="VERIFIED",
        source_full_text_ingestion_allowed=True, official_source=True,
        document_kind="DECREE", content_kind="FULL_TEXT", version_status="IN_FORCE",
        temporal_status="IN_FORCE_ON_REQUESTED_DATE",
        citation_integrity=dict(valid=True, text_hash_verified=True,
                                dila_legi_provenance_verified=True,
                                verification_scope="SOURCE_ID_AND_STORED_VERSION"),
        analysis_eligible=True, claim_eligible=True, research_axis_relevant=True,
        semantic_relevance="DIRECT", full_text=PASSAGE, excerpt=PASSAGE,
    )


def test_literal_answer_retrieves_complete_verified_article_without_gemini():
    result = _literal_documentary_answer([source()], QUESTION, "FPT")
    assert result is not None
    answer, cards = result
    assert PASSAGE in answer and "[source:CORPUS_VERSION_test]" in answer
    assert cards[0]["excerpt"] == PASSAGE
    assert cards[0]["reference_role"] == "VERIFIED_LITERAL_RULE"
    assert "full_text" not in cards[0]
    assert "aucune validation humaine" in answer


def test_literal_answer_rejects_bad_scope_private_wrong_article_and_temporal_version():
    for changes in ({"claim_eligible": False}, {"analysis_eligible": False},
                    {"private_test_only": True}, {"article": "9"},
                    {"temporal_status": "NO_LONGER_IN_FORCE"},
                    {"research_axis_relevant": False}, {"full_text": PASSAGE[:-10]}):
        assert _literal_documentary_answer([{**source(), **changes}], QUESTION, "FPT") is None


def test_sunday_routes_to_article_eight_not_nine():
    leads = documentary_rule_leads("Les heures supplémentaires effectuées un dimanche sont-elles compensées différemment ?", "FPT")
    assert len(leads) == 1 and leads[0][2] == "8"
    assert exact_documentary_rule_passage(source(), leads[0]) is None


def test_special_working_time_regimes_and_other_versants_not_conflated():
    assert not documentary_rule_leads("Heures supplémentaires à temps partiel : récupération ?", "FPT")
    assert not documentary_rule_leads(QUESTION, "FPH")
    assert not documentary_rule_leads("Congés annuels", "FPT")
