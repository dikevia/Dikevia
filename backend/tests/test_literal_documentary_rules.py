import pytest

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


def test_recorded_hour_balance_routes_to_cycle_rules_and_excludes_pension_only():
    from app.legal_search_plan import build_official_search_query
    from app.orchestrator import _indexed_research_queries, _semantic_hard_topic_exclusion

    question = "Ma mairie peut-elle effacer le solde d’heures au changement de planning ?"
    expanded = build_official_search_query(question)
    assert "2001-623 article 4" in expanded
    assert "temps non complet" not in expanded
    assert _indexed_research_queries(question, "FPT", [expanded])[:2] == [
        "LEGIARTI000043498472", "LEGIARTI000042560147",
    ]
    pension = {"source_type": "LEGIFRANCE_API", "article": "L613-5",
               "text": "Le fonctionnaire nommé à temps non complet est affilié au régime des retraites selon ses heures."}
    assert _semantic_hard_topic_exclusion(question, pension)
    assert not _semantic_hard_topic_exclusion(question + " Quel effet sur ma retraite à temps non complet ?", pension)
    assert not _semantic_hard_topic_exclusion(
        question, {**pension, "text": "Le règlement fixe les cycles de travail et la clôture du compteur."},
    )


def test_proof_questions_receive_a_distinct_document_checklist_with_cited_evidence():
    from app.orchestrator import _practical_evidence_note

    assert not _practical_evidence_note(["PREUVE"], [])
    assert not _practical_evidence_note(["DELAI"], [source()])
    assert "pointages" in _practical_evidence_note(["PREUVE"], [source()])
    note = _practical_evidence_note(["PREUVE"], [{"official_number": "85-1250"}])
    assert "originaux" in note and "pointages" not in note

def test_literal_answer_rejects_bad_scope_private_wrong_article_and_temporal_version():
    for changes in ({"claim_eligible": False}, {"analysis_eligible": False},
                    {"private_test_only": True}, {"article": "9"},
                    {"temporal_status": "NO_LONGER_IN_FORCE"},
                    {"research_axis_relevant": False}, {"full_text": PASSAGE[:-10]}):
        assert _literal_documentary_answer([{**source(), **changes}], QUESTION, "FPT") is None


def test_sunday_routes_to_article_eight_not_nine():
    leads = documentary_rule_leads("Les heures supplémentaires effectuées un dimanche sont-elles compensées différemment ?", "FPT")
    assert [lead[2] for lead in leads] == ["8", "3"]
    assert exact_documentary_rule_passage(source(), leads[0]) is None


def test_special_working_time_regimes_and_other_versants_not_conflated():
    leads = documentary_rule_leads("Heures supplémentaires à temps partiel : récupération ?", "FPT")
    assert {lead[1] for lead in leads} == {"2004-777"}
    assert not documentary_rule_leads("Heures supplémentaires à temps partiel thérapeutique", "FPT")
    assert not documentary_rule_leads("Heures complémentaires à temps non complet", "FPT")
    assert not documentary_rule_leads(QUESTION, "FPH")
    assert not documentary_rule_leads("Congés annuels", "FPT")


def test_literal_rule_accepts_only_unique_bounded_dated_loda_article():
    lead = documentary_rule_leads(QUESTION, "FPT")[0]
    full = "Article 2\nOther provision.\nArticle 3\n" + PASSAGE + "\nArticle 4\nOther provision."
    live = {**source(), "source_type": "LEGIFRANCE_LODA", "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
            "source_version_id": "LEGITEXT000005632103", "article": None,
            "requested_effective_date": "2026-12-04",
            "citation_integrity": {"valid": True, "verification_scope": "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT"},
            "full_text": full}
    assert exact_documentary_rule_passage(live, lead) == PASSAGE
    assert exact_documentary_rule_passage({**live, "full_text": full + "\nArticle 3\n" + PASSAGE}, lead) is None
    assert exact_documentary_rule_passage({**live, "full_text": "Article 3\n" + PASSAGE}, lead) is None
    assert exact_documentary_rule_passage({**live, "source_version_id": "LEGITEXT000000000001"}, lead) is None
    assert exact_documentary_rule_passage({**live, "version_status": "REPEALED"}, lead) is None


def test_specific_working_time_piste_routes_and_qpv_acronym():
    from app.orchestrator import _build_targeted_regulatory_queries
    part = _build_targeted_regulatory_queries("Je suis à temps partiel : comment sont décomptées les heures effectuées au-delà de mon horaire ?", "FPT")
    assert any("2004-777" in q for q in part)
    assert any("82-624" in q for q in part)
    non_full = _build_targeted_regulatory_queries("Temps non complet : comment rémunérer les heures complémentaires ?", "FPT")
    assert any("2020-592" in q for q in non_full)
    assert not any("2004-777" in q for q in non_full)
    assert any("2006-780" in q for q in _build_targeted_regulatory_queries("C'est quoi la NBI QPV ?", "FPT"))
    assert not any("2020-592" in q for q in _build_targeted_regulatory_queries("Temps non complet heures complémentaires", "FPH"))


def test_other_statutory_topics_use_distinct_exact_rules():
    cases = [
        ("Mon employeur peut-il refuser mes congés annuels ?", "85-1250"),
        ("C'est quoi la NBI QPV ?", "2006-780"),
        ("Quel délai de prescription pour mes heures supplémentaires ?", "68-1250"),
        ("Je suis à temps partiel : comment sont décomptées les heures effectuées au-delà de mon horaire ?", "2004-777"),
    ]
    for question, number in cases:
        assert number in {lead[1] for lead in documentary_rule_leads(question, "FPT")}
    assert [lead[2] for lead in documentary_rule_leads("Report de congés annuels après maladie", "FPT")] == ["5-1"]
    assert not documentary_rule_leads("Indemnisation des congés non pris après maladie", "FPT")
    assert [lead[2] for lead in documentary_rule_leads("Puis-je réclamer une prime impayée depuis trois ans ?", "FPT")] == ["1", "2"]


def test_literal_answer_never_uses_another_requested_date():
    from datetime import date
    s = {**source(), "requested_effective_date": "2026-12-04"}
    assert _literal_documentary_answer([s], QUESTION, "FPT", requested_date=date(2026, 12, 4))
    assert _literal_documentary_answer([s], QUESTION, "FPT", requested_date=date(2025, 12, 4)) is None


def test_exact_normative_article_leads_precede_broad_index_search():
    from app.orchestrator import _indexed_research_queries
    axes = ["IHTS", "temps de travail"]
    queries = _indexed_research_queries(QUESTION, "FPT", axes)
    # Compensation and the conditions defining overtime are complementary.
    assert queries == ["LEGIARTI000006207436", "LEGIARTI000006207437", *axes]
    assert _indexed_research_queries(QUESTION, "FPH", axes) == axes
    assert _indexed_research_queries("C'est quoi la NBI QPV ?", "FPT", axes)[-3:] == [
        "LEGIARTI000050864932", *axes,
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(("question", "expected", "failure"), [
    ("Je suis à temps partiel : comment décompter les heures au-delà de mon horaire ?", "2004-777", "unavailable"),
    ("Mon chef me demande de rester après mon horaire : quels justificatifs garder ?", "2002-60", "quota"),
    ("La mairie peut-elle instaurer des heures supplémentaires sans délibération ?", "2001-623", "timeout"),
    ("À la clôture du planning, mon solde d'heures disparaît : est-ce légal ?", "2001-623", "unavailable"),
])
async def test_verified_neon_article_survives_candidate_and_provider_selection(
    monkeypatch, caplog, question, expected, failure,
):
    from app import orchestrator as o
    from app.ai_provider import AIProviderQuotaUnavailable, AIProviderUnavailable

    texts = {
        "2004-777": "Les fonctionnaires territoriaux à temps partiel peuvent bénéficier des indemnités horaires pour travaux supplémentaires.",
        "2002-60": "Le règlement prévoit un contrôle automatisé du temps ou un décompte déclaratif contrôlable.",
        "2001-623": "L'organe délibérant de la collectivité détermine les conditions de mise en place des cycles de travail.",
    }
    lead = next(item for item in documentary_rule_leads(question, "FPT") if item[1] == expected)
    _, number, article, identifier, _ = lead
    targets = []
    provider_calls = []

    async def search(conn, query, requested_date, **kwargs):
        baseline = {**source(), "source_id": "LEGIARTI000000000001",
            "source_version_id": "LEGIARTI000000000001", "version_id": "decoy",
            "title": f"Décret n° {number} relatif à la fonction publique territoriale",
            "official_number": number, "full_text": texts[number], "excerpt": texts[number],
            "requested_date": requested_date.isoformat(), "raw_metadata": {"article": "3"}}
        if failure == "timeout":
            baseline.update(
                title="Décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires",
                official_number="2002-60", full_text=PASSAGE, excerpt=PASSAGE,
            )
        if query != identifier:
            return [baseline]
        targets.append(query)
        return [{**baseline, "source_id": identifier, "source_version_id": identifier, "version_id": "target",
            "title": f"Décret n° {number} relatif à la fonction publique territoriale — article {article}",
            "official_number": number, "raw_metadata": {"article": article},
            "full_text": texts[number], "excerpt": "Passage mal assemblé par la recherche par fragments."}]

    async def available():
        return {"status": "AVAILABLE"}

    async def failed_generation(**kwargs):
        # Simulate the evidence being unavailable to the generative branch.
        assert all(row["source_id"] != "CORPUS_VERSION_target" for row in kwargs["sources"])
        provider_calls.append(failure)
        if failure == "quota":
            raise AIProviderQuotaUnavailable("test")
        if failure == "timeout":
            raise TimeoutError
        raise AIProviderUnavailable("test")

    monkeypatch.setattr(o, "search_legal_corpus", search)
    monkeypatch.setattr(o.settings, "cgfp_enabled", False)
    monkeypatch.setattr(type(o.legifrance), "configured", property(lambda _: False))
    monkeypatch.setattr(o, "gemini_primary_in_cooldown", lambda: True)
    monkeypatch.setattr(o, "check_provider_availability", available)
    monkeypatch.setattr(o, "analyze_question", failed_generation)
    # Drop the target first at corpus interleaving, then at AI reranking.
    monkeypatch.setattr(o, "select_multi_source_chunks", lambda batches, **kw: [
        row for batch in batches for row in batch if row["version_id"] == "decoy"
    ][:1])
    real_rerank = o.rerank_legal_evidence_sources
    monkeypatch.setattr(o, "rerank_legal_evidence_sources", lambda sources, **kw: real_rerank(
        [row for row in sources if row["source_id"] != "CORPUS_VERSION_target"], **kw,
    ))

    response = await o.LegalOrchestrator().ask(
        o.AskRequest(question=question), "00000000-0000-0000-0000-000000000001", conn=object(),
    )
    assert targets == [identifier]
    assert provider_calls == [failure]
    assert response.diagnostic_reason == "VERIFIED_LITERAL_DOCUMENTARY"
    assert any(row["official_number"] == number and row["article"] == article for row in response.sources)
    assert texts[number] in response.answer
    assert "phase=documentary_pool" in caplog.text and "phase=documentary_cited" in caplog.text


def test_literal_complement_retains_only_uncovered_verified_axes():
    from app.orchestrator import _literal_complementary_documentary_cards

    literal = {**source(), "research_axis_matches": ["compensation"]}
    extra = {**source(), "source_id": "CORPUS_VERSION_extra",
             "research_axis_matches": ["procedure"]}
    duplicate_axis = {**source(), "source_id": "CORPUS_VERSION_duplicate",
                      "research_axis_matches": ["compensation"]}
    unrelated = {**source(), "source_id": "CORPUS_VERSION_unrelated",
                 "research_axis_matches": ["other"]}
    invalid = {**extra, "source_id": "CORPUS_VERSION_invalid", "claim_eligible": False}
    cards = _literal_complementary_documentary_cards(
        [literal, duplicate_axis, unrelated, invalid, extra], [literal],
        QUESTION, ["compensation", "procedure"],
    )
    assert [card["source_id"] for card in cards] == ["CORPUS_VERSION_extra"]
    assert cards[0]["reference_role"] == "DOCUMENTARY_LEAD_ONLY"
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
    assert not _literal_complementary_documentary_cards(
        [extra], [literal], QUESTION, ["compensation"],
    )
    assert not _literal_complementary_documentary_cards(
        [invalid], [literal], QUESTION, ["compensation", "procedure"],
    )
    assert not _literal_complementary_documentary_cards(
        [extra], [literal, duplicate_axis, unrelated], QUESTION, ["compensation", "procedure"],
    )


def test_partial_synthesis_gets_date_checked_leads_for_missing_axes_only():
    from app.orchestrator import _literal_complementary_documentary_cards

    cited = {**source(), "research_axis_matches": ["compensation", "procedure"]}
    more = {**source(), "source_id": "CORPUS_VERSION_more", "research_axis_matches": ["procedure"]}
    unrelated = {**source(), "source_id": "CORPUS_VERSION_other", "research_axis_matches": ["other"]}
    invalid = {**more, "source_id": "CORPUS_VERSION_bad", "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"}
    # A claim about compensation does not cover procedure by virtue of its
    # source having retrieved hits for both axes.
    cards = _literal_complementary_documentary_cards(
        [cited, invalid, unrelated, more], [cited], QUESTION, ["procedure"], limit=2,
    )
    assert [card["source_id"] for card in cards] == ["CORPUS_VERSION_more"]
    assert cards[0]["claim_eligible"] is False
    assert cards[0]["analysis_eligible"] is False
