from app.orchestrator import _build_targeted_regulatory_queries


def test_fpt_overtime_adds_territorial_and_ihts_official_searches():
    question = (
        "Je suis titulaire de la FPT. Mon chef me demande deux heures "
        "supplémentaires, non payées mais récupérées. Peut-il refuser les IHTS ?"
    )

    queries = _build_targeted_regulatory_queries(question, "FPT")
    joined = " ".join(queries).casefold()

    assert any("2001-623" in query for query in queries)
    assert any("2002-60" in query and "repos compensateur" in query for query in queries)
    assert any("91-875" in query and "délibération" in query for query in queries)
    assert "repos compensateur" in joined
    assert "ihts" in joined


def test_fpt_overtime_templates_are_not_applied_to_other_public_service_branches():
    question = "Je suis agent et j'effectue des heures supplémentaires avec récupération."

    assert _build_targeted_regulatory_queries(question, "FPE") == []
    assert _build_targeted_regulatory_queries(question, "FPH") == []


def test_common_everyday_overtime_wording_triggers_fpt_regulatory_searches():
    questions = [
        "Mon chef me demande de faire des heures sup après mes horaires.",
        "Est-ce que mes heures en plus doivent être récupérées ?",
    ]

    for question in questions:
        queries = _build_targeted_regulatory_queries(question, "FPT")
        assert any("2002-60" in query for query in queries)

def test_fpt_overtime_search_uses_currently_relevant_article_numbers():
    queries = _build_targeted_regulatory_queries(
        "Mon chef me demande des heures supplémentaires après mon cycle de travail.",
        "FPT",
    )
    joined = " ".join(queries).casefold()

    assert any("2000-815" in query and "articles 3 et 4" in query for query in queries)
    territorial = next(query for query in queries if "2001-623" in query)
    assert "articles 1 et 4" in territorial
    assert "article 5" not in territorial
    reference = next(query for query in queries if "2002-60" in query)
    assert "articles 3 4 5 6 7 8 et 9" in reference
    assert "astreintes" in reference
    assert "majorations nuit dimanche" in reference
    assert any("91-875" in query and "article 2" in query for query in queries)
    assert "2002-437" not in joined



def test_fpt_medico_social_ihts_queries_retrieve_specific_20_hour_equivalence_sources():
    queries = _build_targeted_regulatory_queries(
        "Je suis cadre de santé paramédical territorial. Quel est mon contingent mensuel d'IHTS ?",
        "FPT",
    )
    joined = " ".join(queries).casefold()
    assert any("91-875" in query and "annexes 1 et 2" in query for query in queries)
    assert any("98-1057" in query for query in queries)
    assert any("2002-598" in query and "20 heures" in query for query in queries)
    assert any("arrêté du 25 avril 2002" in query for query in queries)
    assert "20 heures" in joined


def test_medico_social_specific_ihts_exception_is_not_added_to_other_versants():
    question = "Je suis cadre de santé paramédical et j'effectue des heures supplémentaires."
    assert _build_targeted_regulatory_queries(question, "FPE") == []
    assert _build_targeted_regulatory_queries(question, "FPH") == []


def test_medico_social_ihts_detection_handles_official_territorial_cadre_wording():
    questions = [
        "Je suis cadre territorial de santé paramédical, quel contingent d'IHTS ?",
        "Je suis puéricultrice territoriale, quelles règles d'heures supplémentaires ?",
    ]
    for question in questions:
        queries = _build_targeted_regulatory_queries(question, "FPT")
        assert any("2002-598" in query for query in queries)
def test_dated_pay_claims_find_the_public_prescription_law_across_paraphrases():
    from app.legal_search_plan import build_official_search_queries

    for question in (
        "Ma prime de l'an dernier est restée impayée. Est-ce trop tard pour la réclamer ?",
        "On me doit des heures sup d'il y a 18 mois, je peux encore demander un rappel ?",
        "Puis-je faire régulariser mon traitement de 2022 ?",
    ):
        planned = build_official_search_queries(question)
        targeted = _build_targeted_regulatory_queries(question, "FPT")
        assert any("loi 68-1250" in query for query in planned)
        assert any("loi 68-1250" in query and "articles 1 et 2" in query and query in planned for query in targeted)


def test_dates_alone_do_not_trigger_public_pay_prescription():
    for question in (
        "Quel est le délai pour contester une sanction notifiée il y a deux ans ?",
        "Quel était le montant de ma prime en 2022 ?",
    ):
        assert not any("68-1250" in query for query in _build_targeted_regulatory_queries(question, "FPT"))
