from app.fpt_scope import classify_public_service_scope


def test_rqth_question_rejects_unrelated_fpt_source_and_keeps_disability_evidence():
    from app.fpt_scope import is_topic_relevant_source

    question = "J'ai une reconnaissance RQTH, puis-je demander un aménagement de poste ?"
    unrelated = {
        "title": "Code général de la fonction publique — article R252-44",
        "excerpt": "Chaque titulaire dispose de deux suppléants au comité social.",
    }
    relevant = {
        "title": "Égalité et handicap dans la fonction publique",
        "excerpt": (
            "L'employeur prend les mesures appropriées pour permettre aux personnes "
            "en situation de handicap de conserver un emploi, notamment par "
            "l'aménagement du poste et l'adaptation des conditions de travail."
        ),
    }
    assert is_topic_relevant_source(question, unrelated) is False
    assert is_topic_relevant_source(question, relevant) is True


def test_explicit_fpt_source_is_eligible():
    result = classify_public_service_scope({
        "title": "Fonction publique territoriale",
        "text": "Les agents territoriaux et les collectivités territoriales sont concernés.",
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True


def test_generic_public_service_wording_is_context_only_without_fpt_proof():
    result = classify_public_service_scope({
        "title": "Code général de la fonction publique",
        "text": "Le présent texte concerne les agents publics et les fonctionnaires.",
    })
    assert result["scope"] == "GENERAL_PUBLIC_SERVICE"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False


def test_explicit_three_branch_scope_is_eligible_for_fpt_analysis():
    result = classify_public_service_scope({
        "title": "Dispositions communes aux trois versants",
        "text": (
            "Les règles concernent les trois versants de la fonction publique : "
            "la fonction publique de l'État, territoriale et hospitalière."
        ),
    })
    assert result["scope"] == "COMMON_PUBLIC_SERVICE"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is True


def test_unclassified_source_is_not_eligible_for_fpt_analysis():
    result = classify_public_service_scope({
        "title": "Document administratif",
        "text": "Dispositions diverses sans indication de champ d'application.",
    })
    assert result["scope"] == "OUT_OF_SCOPE_OR_UNCONFIRMED"
    assert result["analysis_eligible"] is False


def test_european_union_instrument_is_out_of_scope():
    result = classify_public_service_scope({
        "title": "Directive européenne",
        "jurisdiction": "Union européenne",
        "source_type": "EU_DIRECTIVE",
        "text": "Texte relatif aux agents publics.",
    })
    assert result["scope"] == "OUT_OF_SCOPE_EUROPEAN_LAW"
    assert result["analysis_eligible"] is False


def test_fpe_and_fph_only_sources_are_not_eligible():
    fpe = classify_public_service_scope({
        "title": "Fonction publique de l'État",
        "text": "Les agents de l'État et les administrations centrales.",
    })
    fph = classify_public_service_scope({
        "title": "Fonction publique hospitalière",
        "text": "Les personnels hospitaliers des établissements publics de santé.",
    })
    assert fpe["analysis_eligible"] is False
    assert fph["analysis_eligible"] is False


def test_eu_instrument_is_excluded_from_title_even_without_jurisdiction_metadata():
    result = classify_public_service_scope({
        "title": "Règlement (UE) 2024/1234 relatif aux agents publics",
        "text": "Dispositions générales.",
    })
    assert result["scope"] == "OUT_OF_SCOPE_EUROPEAN_LAW"
    assert result["analysis_eligible"] is False


def test_french_transposition_decree_is_not_misclassified_as_eu_instrument():
    result = classify_public_service_scope({
        "title": "Décret portant transposition de la directive (UE) 2024/1234",
        "text": "Dispositions applicables aux agents de la fonction publique territoriale.",
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True


def test_european_treaty_source_family_is_out_of_scope():
    result = classify_public_service_scope({
        "title": "Convention européenne applicable aux agents publics",
        "jurisdiction": "UE",
        "document_kind": "EUROPEAN_TREATY",
        "text": "Dispositions relatives à la fonction publique.",
    })
    assert result["scope"] == "OUT_OF_SCOPE_EUROPEAN_LAW"
    assert result["analysis_eligible"] is False


def test_ihts_decree_2002_60_is_only_an_fpt_reference_when_its_subject_is_verified():
    result = classify_public_service_scope({
        "source_type": "LEGIFRANCE_LODA",
        "title": "Décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires",
        "full_text": (
            "Le décret fixe les modalités des indemnités horaires pour travaux supplémentaires "
            "et constitue une référence à vérifier avec le décret 91-875 et la délibération locale."
        ),
    })
    assert result["scope"] == "FPT_REFERENCE"
    assert result["analysis_eligible"] is True

    unrelated_fpe = classify_public_service_scope({
        "source_type": "LEGIFRANCE_LODA",
        "title": "Décret n° 2002-60",
        "full_text": "Les personnels civils de l'État et des administrations centrales.",
    })
    assert unrelated_fpe["scope"] == "FPE"
    assert unrelated_fpe["analysis_eligible"] is False


def test_decree_91_875_with_territorial_scope_is_eligible_for_fpt():
    result = classify_public_service_scope({
        "source_type": "LEGIFRANCE_LODA",
        "title": "Décret n° 91-875 relatif au régime indemnitaire des collectivités territoriales",
        "full_text": (
            "Les fonctionnaires territoriaux et les agents des collectivités territoriales "
            "peuvent bénéficier des indemnités dans les conditions prévues par les textes."
        ),
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True


def test_decree_2014_513_is_only_a_contextual_rifseep_reference_for_fpt():
    result = classify_public_service_scope({
        "source_type": "LEGIFRANCE_LODA",
        "title": (
            "Décret n° 2014-513 portant création d'un régime indemnitaire tenant compte "
            "des fonctions, des sujétions, de l'expertise et de l'engagement professionnel "
            "dans la fonction publique de l'État"
        ),
        "full_text": (
            "Les fonctionnaires de l'État peuvent bénéficier d'une indemnité de fonctions, "
            "de sujétions et d'expertise et d'un complément indemnitaire annuel."
        ),
    })
    assert result["scope"] == "FPT_REFERENCE"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is True
    assert "ne prouve pas une application directe" in result["evidence"][0]

    unrelated_fpe = classify_public_service_scope({
        "source_type": "LEGIFRANCE_LODA",
        "title": "Décret n° 2014-513",
        "full_text": "Les fonctionnaires de l'État sont concernés par ce texte.",
    })
    assert unrelated_fpe["scope"] == "FPE"
    assert unrelated_fpe["analysis_eligible"] is False


def test_ihts_filter_rejects_unrelated_article_mentioning_decree_2001_623():
    from app.fpt_scope import is_ihts_relevant_source

    source = {
        "source_type": "LEGIFRANCE_API",
        "article": "R431-3",
        "title": "Code général de la fonction publique — article R431-3",
        "text": (
            "Les périodes d'astreintes mentionnées à l'article 5 du décret "
            "n° 2001-623 du 12 juillet 2001 ne constituent pas du télétravail."
        ),
    }
    assert is_ihts_relevant_source("On me paie pas mes heures supplémentaires.", source) is False


def test_ihts_filter_keeps_the_ihts_decrees():
    from app.fpt_scope import is_ihts_relevant_source

    assert is_ihts_relevant_source(
        "On me paie pas mes heures supplémentaires.",
        {
            "title": "Décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires",
            "text": "Indemnités horaires pour travaux supplémentaires.",
        },
    ) is True
    assert is_ihts_relevant_source(
        "On me paie pas mes heures supplémentaires.",
        {
            "title": "Décret n° 91-875 relatif au régime indemnitaire des collectivités territoriales",
            "text": "Fonctionnaires territoriaux et collectivités territoriales.",
        },
    ) is True

def test_staffing_question_rejects_unrelated_code_articles():
    from app.fpt_scope import is_topic_relevant_source

    question = "Ma direction ne renforce pas des équipes en manque de personnel."
    unrelated = {
        "title": "Code général de la fonction publique — article R326-26",
        "excerpt": "La formation est dispensée par un organisme extérieur.",
    }
    relevant = {
        "title": "Prévention des risques professionnels",
        "excerpt": "L'autorité territoriale organise la prévention et l'évaluation des risques professionnels.",
    }
    assert is_topic_relevant_source(question, unrelated) is False
    assert is_topic_relevant_source(question, relevant) is True


def test_titular_termination_question_rejects_unrelated_cst_articles():
    from app.fpt_scope import is_topic_relevant_source

    question = "Je suis titulaire, ma collectivité peut-elle me virer ?"
    unrelated = {
        "title": "Code général de la fonction publique — article R252-44",
        "excerpt": "Chaque titulaire dispose de deux suppléants au comité social.",
    }
    relevant = {
        "title": "Cessation définitive de fonctions",
        "excerpt": "La radiation des cadres met fin à la qualité de fonctionnaire.",
    }
    assert is_topic_relevant_source(question, unrelated) is False
    assert is_topic_relevant_source(question, relevant) is True

def test_staffing_question_keeps_relevant_hygiene_and_preventive_medicine_sources():
    from app.fpt_scope import is_topic_relevant_source

    question = "Ma direction ne renforce pas des équipes en manque de personnel."
    hygiene_source = {
        "title": "Hygiène et sécurité au travail",
        "excerpt": "Les règles d'hygiène et de sécurité protègent les agents territoriaux.",
    }
    preventive_medicine_source = {
        "title": "Médecine préventive",
        "excerpt": "Le service de médecine préventive conseille l'autorité territoriale.",
    }
    assert is_topic_relevant_source(question, hygiene_source) is True
    assert is_topic_relevant_source(question, preventive_medicine_source) is True


def test_titular_query_activates_strict_relevance_filter_without_false_positive_on_cst_titular():
    from app.fpt_scope import is_topic_relevant_source

    question = "Je suis titulaire, ma collectivité peut-elle me virer ?"
    unrelated = {
        "title": "Code général de la fonction publique — article R252-44",
        "excerpt": "Chaque titulaire dispose de deux suppléants au comité social.",
    }
    assert is_topic_relevant_source(question, unrelated) is False



def test_plain_language_phrasing_activates_the_same_strict_relevance_filter():
    from app.fpt_scope import is_topic_relevant_source

    unrelated = {
        "title": "Code général de la fonction publique — article R326-26",
        "excerpt": "La formation est dispensée par un organisme extérieur.",
    }
    assert is_topic_relevant_source(
        "Dans mon service on n'est pas assez nombreux.", unrelated
    ) is False
    assert is_topic_relevant_source(
        "Ma collectivité veut me mettre dehors.", unrelated
    ) is False



def test_explicit_three_branch_scope_overrides_title_naming_only_two_branches():
    source = {
        "title": "Décret relatif à la fonction publique de l'État et à la fonction publique hospitalière",
        "text": (
            "Les dispositions du présent article s'appliquent aux agents des trois "
            "versants de la fonction publique."
        ),
    }
    for target in ("FPT", "FPE", "FPH"):
        result = classify_public_service_scope(source, target_versant=target)
        assert result["scope"] == "COMMON_PUBLIC_SERVICE"
        assert result["analysis_eligible"] is True
        assert result["claim_eligible"] is True


def test_title_explicitly_covering_fpe_and_fph_is_not_assigned_to_either_branch():
    source = {
        "title": "Décret relatif à la fonction publique de l'État et à la fonction publique hospitalière",
        "text": "Le texte traite des agents de l'État et des personnels hospitaliers.",
    }
    for target in ("FPT", "FPE", "FPH"):
        result = classify_public_service_scope(source, target_versant=target)
        assert result["scope"] == "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE"
        assert result["analysis_eligible"] is False
        assert result["claim_eligible"] is False


def test_fpe_title_is_not_overridden_by_incidental_fpt_reference_in_body():
    result = classify_public_service_scope({
        "title": "Décret relatif à la fonction publique de l'État",
        "text": (
            "Les agents de l'État sont concernés. Le texte mentionne également "
            "les collectivités territoriales à titre de comparaison."
        ),
    })
    assert result["scope"] == "FPE"
    assert result["analysis_eligible"] is False


def test_fph_title_is_not_overridden_by_incidental_fpt_reference_in_body():
    result = classify_public_service_scope({
        "title": "Dispositions relatives à la fonction publique hospitalière",
        "text": (
            "Les personnels hospitaliers sont concernés. Une référence aux "
            "agents territoriaux figure dans une disposition de coordination."
        ),
    })
    assert result["scope"] == "FPH"
    assert result["analysis_eligible"] is False


def test_fpe_and_fph_body_without_primary_title_is_rejected_as_ambiguous():
    source = {
        "title": "Document administratif",
        "text": (
            "Les agents de la fonction publique de l'État et les personnels "
            "de la fonction publique hospitalière sont concernés par des "
            "dispositions distinctes."
        ),
    }
    for target in ("FPT", "FPE", "FPH"):
        result = classify_public_service_scope(source, target_versant=target)
        assert result["scope"] == "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE"
        assert result["analysis_eligible"] is False
        assert result["claim_eligible"] is False


def test_mixed_versant_body_without_primary_scope_is_not_assumed_fpt():
    result = classify_public_service_scope({
        "title": "Dispositions communes aux agents publics",
        "text": (
            "Les fonctionnaires territoriaux et les agents de l'État "
            "sont mentionnés dans des dispositions distinctes."
        ),
    })
    assert result["scope"] == "OUT_OF_SCOPE_OR_UNCONFIRMED"
    assert result["analysis_eligible"] is False


def test_explicit_fpt_title_can_contain_cross_versant_reference():
    result = classify_public_service_scope({
        "title": "Décret relatif à la fonction publique territoriale",
        "text": (
            "Les fonctionnaires territoriaux sont concernés. Une disposition "
            "renvoie, pour comparaison, aux agents de l'État."
        ),
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True

def test_single_generic_public_service_marker_is_not_enough_even_for_context():
    result = classify_public_service_scope({
        "title": "Document administratif",
        "text": "Le texte concerne les agents publics.",
    })
    assert result["scope"] == "GENERAL_PUBLIC_SERVICE"
    assert result["analysis_eligible"] is False
    assert result["claim_eligible"] is False

def test_annual_evaluation_question_rejects_clearly_unrelated_topics():
    from app.fpt_scope import is_topic_relevant_source

    question = "Mon agent de maîtrise m'as fait une évaluation annuelle à charge, puis-je la contester ?"
    unrelated = {
        "title": "Protection fonctionnelle",
        "excerpt": "L'agent public bénéficie d'une protection contre les menaces et violences.",
    }
    relevant = {
        "title": "Appréciation de la valeur professionnelle",
        "excerpt": "L'entretien professionnel annuel donne lieu à un compte rendu d'évaluation.",
    }
    cross_cutting = {
        "title": "Recours administratif",
        "excerpt": "La décision administrative peut faire l'objet d'un recours préalable.",
    }

    assert is_topic_relevant_source(question, unrelated) is False
    assert is_topic_relevant_source(question, relevant) is True
    # Unrecognized procedural material remains eligible for review; the
    # topic guard must not discard potentially cross-cutting appeal provisions.
    assert is_topic_relevant_source(question, cross_cutting) is True



def test_cgfp_article_l521_3_is_classified_as_territorial():
    source = {
        "title": "Code général de la fonction publique — article L521-3",
        "text": (
            "Le compte rendu concernant un fonctionnaire territorial en fonction "
            "dans une collectivité ou un établissement mentionné à l'article L. 4 "
            "est visé par l'autorité territoriale."
        ),
        "document_kind": "CODE",
    }
    scope = classify_public_service_scope(source)
    assert scope["scope"] == "FPT"
    assert scope["analysis_eligible"] is True


def test_cgfp_permanent_contractual_employment_articles_are_classified_as_fpt():
    for article in ("L332-8", "L332-9", "L332-10", "L332-11", "L332-12", "L332-13", "L332-14"):
        result = classify_public_service_scope({
            "title": f"Code général de la fonction publique — article {article}",
            "article": article,
            "text": "Dispositions relatives aux agents contractuels recrutés sur un emploi permanent.",
            "document_kind": "CODE",
        })
        assert result["scope"] == "FPT"
        assert result["analysis_eligible"] is True



def test_citis_articles_remain_context_only_without_branch_implementation_proof():
    for number in range(18, 24):
        article = f"L822-{number}"
        result = classify_public_service_scope({
            "title": f"Code général de la fonction publique — article {article}",
            "article": article,
            "text": "Le fonctionnaire bénéficie des dispositions prévues au présent chapitre.",
            "document_kind": "CODE",
        })
        assert result["scope"] == "GENERAL_PUBLIC_SERVICE"
        assert result["analysis_eligible"] is True
        assert result["claim_eligible"] is False


def test_live_cgfp_tpt_articles_are_common_claim_evidence_but_snapshot_is_not():
    for number in range(1, 7):
        article = f"L823-{number}"
        common = {
            "title": f"Code général de la fonction publique — article {article}",
            "article": article,
            "text": "Le fonctionnaire bénéficie des dispositions prévues au présent chapitre.",
            "document_kind": "CODE",
        }
        snapshot = classify_public_service_scope({
            **common, "source_type": "CGFP_SNAPSHOT",
        }, target_versant="FPT")
        assert snapshot["scope"] == "COMMON_PUBLIC_SERVICE"
        assert snapshot["analysis_eligible"] is True
        assert snapshot["claim_eligible"] is False

        for versant in ("FPT", "FPE", "FPH"):
            live = classify_public_service_scope({
                **common, "source_type": "LEGIFRANCE_API",
            }, target_versant=versant, agent_status="TITULAIRE_EXPLICIT",
                agent_working_time_status="FULL_TIME_EXPLICIT")
            assert live["scope"] == "COMMON_PUBLIC_SERVICE"
            assert live["analysis_eligible"] is True
            assert live["claim_eligible"] is True


def test_public_service_scope_is_eligible_only_for_the_selected_versant():
    fpe = {
        "title": "Décret relatif à la fonction publique de l'État",
        "text": "Les agents de la fonction publique de l'État sont concernés.",
    }
    fph = {
        "title": "Décret relatif à la fonction publique hospitalière",
        "text": "Les personnels de la fonction publique hospitalière sont concernés.",
    }
    for target in ("FPT", "FPH"):
        assert classify_public_service_scope(fpe, target_versant=target)["analysis_eligible"] is False
    assert classify_public_service_scope(fpe, target_versant="FPE")["analysis_eligible"] is True
    for target in ("FPT", "FPE"):
        assert classify_public_service_scope(fph, target_versant=target)["analysis_eligible"] is False
    assert classify_public_service_scope(fph, target_versant="FPH")["analysis_eligible"] is True


def test_explicitly_common_public_service_rule_remains_available_to_each_versant():
    source = {
        "title": "Dispositions communes aux trois versants de la fonction publique",
        "text": "Les agents des trois versants de la fonction publique bénéficient de cette garantie.",
    }
    for target in ("FPT", "FPE", "FPH"):
        result = classify_public_service_scope(source, target_versant=target)
        assert result["scope"] == "COMMON_PUBLIC_SERVICE"
        assert result["analysis_eligible"] is True
        assert result["claim_eligible"] is True


def test_official_fpe_and_fph_contractual_decrees_are_classified_by_their_own_scope():
    fpe_decree = {
        "title": "Décret n° 86-83 du 17 janvier 1986 relatif aux dispositions générales applicables aux agents contractuels de l'État",
        "text": "Les dispositions du présent décret s'appliquent aux agents contractuels de l'État.",
    }
    fph_decree = {
        "title": "Décret n° 91-155 du 6 février 1991 relatif aux agents contractuels des établissements mentionnés à l'article 2 de la loi n° 86-33",
        "text": "Le présent décret concerne les agents contractuels hospitaliers.",
    }
    assert classify_public_service_scope(fpe_decree, target_versant="FPE")["analysis_eligible"] is True
    assert classify_public_service_scope(fpe_decree, target_versant="FPT")["analysis_eligible"] is False
    assert classify_public_service_scope(fph_decree, target_versant="FPH")["analysis_eligible"] is True
    assert classify_public_service_scope(fph_decree, target_versant="FPE")["analysis_eligible"] is False

def test_fpt_ihts_reference_marker_cannot_override_an_fpe_or_fph_title():
    fpe_source = {
        "title": "Décret relatif aux agents de la fonction publique de l'État",
        "text": (
            "Les agents de l'État sont concernés. Le texte cite le décret n° 2002-60 "
            "relatif aux indemnités horaires pour travaux supplémentaires à titre de comparaison."
        ),
    }
    fph_source = {
        "title": "Décret relatif aux personnels de la fonction publique hospitalière",
        "text": (
            "Les personnels hospitaliers sont concernés. Le texte cite le décret n° 2002-60 "
            "relatif aux indemnités horaires pour travaux supplémentaires à titre de comparaison."
        ),
    }

    assert classify_public_service_scope(fpe_source, "FPE")["scope"] == "FPE"
    assert classify_public_service_scope(fpe_source, "FPE")["analysis_eligible"] is True
    assert classify_public_service_scope(fpe_source, "FPT")["analysis_eligible"] is False

    assert classify_public_service_scope(fph_source, "FPH")["scope"] == "FPH"
    assert classify_public_service_scope(fph_source, "FPH")["analysis_eligible"] is True
    assert classify_public_service_scope(fph_source, "FPT")["analysis_eligible"] is False


def test_ihts_reference_remains_fpt_only_after_title_scope_precedence():
    source = {
        "title": "Décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires",
        "text": "Le régime est utilisé dans le cadre indemnitaire territorial.",
    }
    fpt = classify_public_service_scope(source, "FPT")
    fpe = classify_public_service_scope(source, "FPE")
    fph = classify_public_service_scope(source, "FPH")

    assert fpt["scope"] == "FPT_REFERENCE"
    assert fpt["analysis_eligible"] is True
    assert fpe["analysis_eligible"] is False
    assert fph["analysis_eligible"] is False

def test_incidental_ihts_citation_does_not_reclassify_a_mixed_scope_source():
    result = classify_public_service_scope({
        "title": "Note de service sur les régimes indemnitaires des agents publics",
        "text": (
            "Le décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires "
            "est cité à titre de comparaison. Le document mentionne les agents territoriaux "
            "et les agents de l'État dans des parties distinctes."
        ),
    })
    assert result["scope"] == "OUT_OF_SCOPE_OR_UNCONFIRMED"
    assert result["analysis_eligible"] is False

def test_unrelated_source_cannot_claim_common_tpt_scope_from_article_number_alone():
    result = classify_public_service_scope({
        "source_type": "LEGIFRANCE_API",
        "title": "Décret relatif à un régime de santé particulier",
        "article": "L823-4",
        "text": "Le fonctionnaire perçoit sa rémunération dans les conditions prévues.",
    }, target_versant="FPT")
    assert result["scope"] != "COMMON_PUBLIC_SERVICE"
    assert result.get("claim_eligible") is not True



def test_fpe_source_is_eligible_only_for_fpe_target():
    source = {
        "title": "Décret relatif à la fonction publique de l'État",
        "text": "Les agents de l'État et les administrations centrales sont concernés.",
    }
    fpe = classify_public_service_scope(source, target_versant="FPE")
    fpt = classify_public_service_scope(source, target_versant="FPT")
    fph = classify_public_service_scope(source, target_versant="FPH")

    assert fpe["scope"] == "FPE"
    assert fpe["analysis_eligible"] is True
    assert fpt["analysis_eligible"] is False
    assert fph["analysis_eligible"] is False


def test_fph_source_is_eligible_only_for_fph_target():
    source = {
        "title": "Dispositions relatives à la fonction publique hospitalière",
        "text": "Les personnels hospitaliers des établissements publics de santé sont concernés.",
    }
    fph = classify_public_service_scope(source, target_versant="FPH")
    fpt = classify_public_service_scope(source, target_versant="FPT")
    fpe = classify_public_service_scope(source, target_versant="FPE")

    assert fph["scope"] == "FPH"
    assert fph["analysis_eligible"] is True
    assert fpt["analysis_eligible"] is False
    assert fpe["analysis_eligible"] is False


def test_explicit_common_scope_is_eligible_for_all_three_versants():
    source = {
        "title": "Dispositions communes aux trois versants",
        "text": (
            "Les règles concernent les trois versants de la fonction publique : "
            "la fonction publique de l'État, territoriale et hospitalière."
        ),
    }
    for versant in ("FPT", "FPE", "FPH"):
        result = classify_public_service_scope(source, target_versant=versant)
        assert result["scope"] == "COMMON_PUBLIC_SERVICE"
        assert result["analysis_eligible"] is True
        assert result["claim_eligible"] is True


def test_mixed_fpt_and_fpe_instrument_is_not_classified_as_fpt_proof():
    result = classify_public_service_scope({
        "title": "Décret relatif aux agents territoriaux et aux agents de l'État",
        "text": "Les agents territoriaux et les agents de l'État sont concernés.",
    })
    assert result["scope"] == "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE"
    assert result["analysis_eligible"] is False
    assert result["claim_eligible"] is False


def test_scope_classification_uses_relevant_excerpt_before_unrelated_full_text():
    result = classify_public_service_scope({
        "title": "Dispositions statutaires des agents",
        "excerpt": "Les agents territoriaux et les collectivités territoriales sont concernés.",
        "full_text": "Les agents de l'État et les administrations centrales sont concernés.",
    })
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True

def test_generic_ministry_mention_does_not_establish_fpe_source_scope():
    result = classify_public_service_scope(
        {
            "title": "Document administratif",
            "text": "Les ministères sont invités à transmettre leurs observations.",
        },
        target_versant="FPE",
    )
    assert result["scope"] == "OUT_OF_SCOPE_OR_UNCONFIRMED"
    assert result["analysis_eligible"] is False


def test_generic_medical_personnel_mention_does_not_establish_fph_source_scope():
    result = classify_public_service_scope(
        {
            "title": "Document administratif",
            "text": "Les personnels médicaux sont invités à transmettre leurs observations.",
        },
        target_versant="FPH",
    )
    assert result["scope"] == "OUT_OF_SCOPE_OR_UNCONFIRMED"
    assert result["analysis_eligible"] is False

def test_ihts_hard_guard_cannot_be_bypassed_by_a_broad_secondary_query():
    from app.orchestrator import _source_relevant_to_any_research_axis

    unrelated = {
        "source_type": "LEGIFRANCE_API",
        "article": "R431-3",
        "title": "Code général de la fonction publique — article R431-3",
        "text": (
            "Les périodes d'astreintes mentionnées à l'article 5 du décret "
            "n° 2001-623 du 12 juillet 2001 ne constituent pas du télétravail."
        ),
    }
    queries = [
        "dispositions applicables aux agents territoriaux",
        "indemnités horaires pour travaux supplémentaires heures supplémentaires IHTS",
    ]

    assert _source_relevant_to_any_research_axis(queries, unrelated) is False


def test_general_tpt_framework_can_use_live_cgfp_articles_without_personal_status():
    for number in range(1, 7):
        source = {
            "source_type": "LEGIFRANCE_API",
            "title": f"Code général de la fonction publique — article L823-{number}",
            "article": f"L823-{number}",
            "text": "Dispositions relatives au temps partiel pour raison thérapeutique des fonctionnaires.",
            "document_kind": "CODE",
        }
        default = classify_public_service_scope(source, target_versant="FPT")
        general = classify_public_service_scope(
            source,
            target_versant="FPT",
            allow_general_framework_claims=True,
        )
        assert default["claim_eligible"] is False
        assert general["scope"] == "COMMON_PUBLIC_SERVICE"
        assert general["analysis_eligible"] is True
        assert general["claim_eligible"] is True


def test_general_tpt_framework_can_use_conditional_fpt_implementing_texts():
    sources = [
        {
            "source_type": "LEGIFRANCE_LODA",
            "title": "Décret n° 2021-1462 du 8 novembre 2021 relatif au temps partiel pour raison thérapeutique",
            "full_text": "Le temps partiel pour raison thérapeutique des fonctionnaires territoriaux.",
        },
        {
            "source_type": "LEGIFRANCE_LODA",
            "title": "Décret n° 88-145 du 15 février 1988 relatif aux agents contractuels de la fonction publique territoriale",
            "full_text": "Dispositions relatives au temps partiel pour raison thérapeutique des agents contractuels territoriaux.",
        },
        {
            "source_type": "LEGIFRANCE_LODA",
            "title": "Décret n° 91-298 du 20 mars 1991 relatif aux fonctionnaires territoriaux à temps non complet",
            "full_text": "Dispositions relatives au temps partiel pour raison thérapeutique des fonctionnaires à temps non complet.",
        },
    ]
    for source in sources:
        default = classify_public_service_scope(source, target_versant="FPT")
        general = classify_public_service_scope(
            source,
            target_versant="FPT",
            allow_general_framework_claims=True,
        )
        assert default["claim_eligible"] is False
        assert general["analysis_eligible"] is True
        assert general["claim_eligible"] is True


def test_tpt_topic_guard_rejects_generic_part_time_guides_but_keeps_tpt_sources():
    from app.fpt_scope import is_topic_relevant_source

    question = "Dans quelles conditions un agent peut-il bénéficier d'un temps partiel thérapeutique ?"
    assert is_topic_relevant_source(
        question,
        {
            "title": "Guide du temps de travail",
            "text": "Règles générales relatives au temps partiel et aux cycles de travail.",
        },
    ) is False
    assert is_topic_relevant_source(
        question,
        {
            "title": "Décret relatif au temps partiel pour raison thérapeutique",
            "text": "Conditions d'autorisation du temps partiel pour raison thérapeutique.",
        },
    ) is True
    assert is_topic_relevant_source(
        question,
        {
            "source_type": "LEGIFRANCE_API",
            "title": "Code général de la fonction publique — article L823-6",
            "article": "L823-6",
            "text": "Le fonctionnaire bénéficie du dispositif prévu au présent chapitre.",
        },
    ) is True


def test_general_tpt_mode_does_not_apply_to_personal_cases():
    from app.orchestrator import _is_general_tpt_framework_question

    question = "Dans quelles conditions un agent peut-il bénéficier d'un temps partiel thérapeutique ?"
    assert _is_general_tpt_framework_question(question, "GENERAL_INFORMATION") is True
    assert _is_general_tpt_framework_question(question, "PERSONAL_CASE") is False


def test_state_public_service_title_with_contracted_article_is_out_of_fpt_scope():
    source = {
        "source_type": "SERVICE_PUBLIC_PART",
        "title": "Formations statutaire et continue dans la fonction publique d’État (FPE)",
        "excerpt": "Les fonctionnaires ont accès à ces formations.",
    }

    territorial = classify_public_service_scope(source, target_versant="FPT")
    assert territorial["scope"] == "FPE"
    assert territorial["analysis_eligible"] is False
    assert classify_public_service_scope(source, target_versant="FPE")["analysis_eligible"] is True


def test_dated_91_875_is_territorial_despite_the_state_comparator():
    decree = {
        "source_type": "LEGIFRANCE_LODA",
        "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
        "official_number": "91-875",
        "document_kind": "DECREE",
        "title": (
            "Décret n°91-875 du 6 septembre 1991 pris pour l'application de l'article "
            "L. 714-4 du code général de la fonction publique — version consultée au 2026-12-03"
        ),
        "excerpt": (
            "Le régime indemnitaire fixé par les assemblées délibérantes des collectivités territoriales "
            "ne doit pas être plus favorable que celui dont bénéficient les fonctionnaires de l'État. "
            "Le tableau précise les équivalences avec les corps de la fonction publique de l'État."
        ),
    }
    territorial = classify_public_service_scope(decree)
    assert territorial["scope"] == "FPT"
    assert territorial["analysis_eligible"] and territorial["claim_eligible"]
    for versant in ("FPE", "FPH"):
        other = classify_public_service_scope(decree, versant)
        assert other["scope"] == "FPT"
        assert not other["analysis_eligible"] and not other["claim_eligible"]

    for changed in (
        {"source_type": "INSTITUTIONAL_GUIDANCE"},
        {"source_status": "METADATA_ONLY"},
        {"official_number": "91-876"},
        {"title": "Décret n° 91-8750 cité par une note"},
    ):
        result = classify_public_service_scope({**decree, **changed})
        assert result.get("claim_eligible") is not True
def test_complementary_legal_axis_keeps_direct_regulation_without_accepting_incidental_mention():
    from app.orchestrator import _source_relevant_to_any_research_axis

    queries = ["heures supplémentaires IHTS", "temps non complet heures complémentaires IHTS décret 2020-592"]
    regulation = {
        "source_type": "LEGIFRANCE_LODA",
        "official_number": "2020-592",
        "title": "Décret relatif aux heures complémentaires des agents à temps non complet",
        "text": "Dispositions relatives aux heures complémentaires des agents à temps non complet des collectivités territoriales.",
    }
    incidental = {
        "source_type": "LEGIFRANCE_API",
        "title": "Article relatif aux astreintes et au télétravail",
        "text": "Voir le décret 2020-592 cité dans la note de bas de page.",
    }
    assert _source_relevant_to_any_research_axis(queries, regulation)
    assert not _source_relevant_to_any_research_axis(queries, incidental)
def test_public_debt_prescription_requires_official_identity_and_territorial_text():
    source = {
        "source_type": "LEGIFRANCE_LODA",
        "document_kind": "LAW",
        "official_number": "68-1250",
        "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
        "title": "Loi n° 68-1250 du 31 décembre 1968 relative à la prescription des créances sur l'Etat, les départements, les communes et les établissements publics",
        "full_text": (
            "Sont prescrites, au profit de l'Etat, des départements et des communes, sans préjudice des "
            "déchéances particulières édictées par la loi, et sous réserve des dispositions de la présente loi, "
            "toutes créances qui n'ont pas été payées dans un délai de quatre ans à partir du premier jour "
            "de l'année suivant celle au cours de laquelle les droits ont été acquis."
        ),
    }
    scope = classify_public_service_scope(source, target_versant="FPT")
    assert scope["scope"] == "FPT"
    assert scope["claim_eligible"] is True
    for changed in (
        {**source, "source_status": "SEARCH_ONLY"},
        {**source, "full_text": "Sont prescrites les seules créances détenues contre l'État."},
    ):
        assert not classify_public_service_scope(changed, target_versant="FPT").get("claim_eligible", False)


def test_public_debt_interruption_requires_exact_verified_stored_article():
    source = {
        "source_type": "LEGIFRANCE_LEGI", "source_version_id": "LEGIARTI000006528554",
        "source_key": "DILA_LEGI_OPEN_DATA", "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True, "document_kind": "LAW", "official_source": True,
        "content_kind": "FULL_TEXT", "version_status": "IN_FORCE",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "citation_integrity": {"valid": True, "text_hash_verified": True,
                               "dila_legi_provenance_verified": True,
                               "verification_scope": "SOURCE_ID_AND_STORED_VERSION"},
        "official_number": "68-1250", "article": "2",
        "title": "Loi n° 68-1250 du 31 décembre 1968 — article 2",
        "full_text": "La prescription est interrompue par une demande de paiement.",
    }
    assert classify_public_service_scope(source, target_versant="FPT")["claim_eligible"]
    for modified in ({"source_version_id": "LEGIARTI000000000001"}, {"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"},
                     {"citation_integrity": {"valid": True}}, {"article": "3"}):
        assert not classify_public_service_scope({**source, **modified}, target_versant="FPT").get("claim_eligible", False)


def test_military_recruitment_cannot_be_civil_service_evidence_or_fallback():
    from app.orchestrator import _fallback_sources_for_display

    military = {
        "source_id": "military-training",
        "source_type": "LEGIFRANCE_LODA",
        "title": "Arrêté autorisant l'ouverture des concours militaires d'accès à la formation au diplôme d'Etat d'aide-soignant à l'école du personnel paramédical des armées",
        "excerpt": "Le recrutement concerne les candidats des communes et collectivités territoriales.",
        "research_axis_relevant": True,
    }
    scope = classify_public_service_scope(military, "FPT")
    assert scope["scope"] == "OUT_OF_SCOPE_MILITARY"
    assert scope["analysis_eligible"] is False
    assert scope["claim_eligible"] is False
    military["public_service_scope"] = scope["scope"]
    civilian = {"source_id": "civilian", "public_service_scope": "FPT", "research_axis_relevant": True}
    assert _fallback_sources_for_display([military, civilian]) == [civilian]


def test_military_mentions_do_not_exclude_explicit_civilian_scope():
    result = classify_public_service_scope({
        "title": "Décret relatif aux concours de la fonction publique territoriale et à la reconversion des militaires",
        "excerpt": "Les collectivités territoriales organisent les concours.",
    }, "FPT")
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True


def test_disciplinary_common_scope_and_named_subject_are_distinct_from_user_status():
    from app.fpt_scope import disciplinary_question_references_functionary

    for question in (
        "Quels sont les droits d'un fonctionnaire territorial faisant l'objet d'une procédure disciplinaire ?",
        "Un fonctionnaire territorial est accusé sans preuve. Il est convoqué sans conseil de discipline.",
    ):
        assert disciplinary_question_references_functionary(question, "NOT_SPECIFIED")
    assert not disciplinary_question_references_functionary(
        "Un fonctionnaire territorial ou un agent contractuel ?", "NOT_SPECIFIED",
    )
    assert not disciplinary_question_references_functionary(
        "Il n'est pas un fonctionnaire territorial.", "NOT_SPECIFIED",
    )
    assert not disciplinary_question_references_functionary(
        "Un fonctionnaire territorial", "CONTRACTUEL_EXPLICIT",
    )


def test_disciplinary_common_articles_require_verified_source_and_status():
    for article in ("L530-1", "L531-1", "L532-4", "L532-5", "L533-1"):
        source = {
            "source_type": "LEGIFRANCE_API",
            "title": f"Code général de la fonction publique — {article}",
            "article": article,
            "text": "Dispositions communes concernant les fonctionnaires, déplacement d'office dans la fonction publique de l'État.",
        }
        result = classify_public_service_scope(
            source, disciplinary_scope_enabled=True, disciplinary_subject_functionary=True,
        )
        assert result["scope"] == "COMMON_PUBLIC_SERVICE"
        assert result["claim_eligible"] is True
        assert classify_public_service_scope(
            source, disciplinary_scope_enabled=True, agent_status="CONTRACTUEL_EXPLICIT",
        )["claim_eligible"] is False
        assert classify_public_service_scope(
            {**source, "source_type": "CGFP_SNAPSHOT"},
            disciplinary_scope_enabled=True, disciplinary_subject_functionary=True,
        )["claim_eligible"] is False
        assert classify_public_service_scope(
            source, disciplinary_scope_enabled=True,
        )["claim_eligible"] is False


def test_disciplinary_subject_hint_cannot_unlock_unrelated_functionary_decrees():
    for number, expected in (("89-677", True), ("87-602", False)):
        source = {"source_type": "LEGIFRANCE_LODA", "title": f"Décret n° {number}"}
        result = classify_public_service_scope(
            source, disciplinary_scope_enabled=True, disciplinary_subject_functionary=True,
        )
        assert result["claim_eligible"] is expected
    assert not classify_public_service_scope(
        {"source_type": "LEGIFRANCE_API", "title": "Code du travail — L533-1",
         "article": "L533-1", "text": "Les salariés du secteur privé."},
        disciplinary_scope_enabled=True, disciplinary_subject_functionary=True,
    ).get("claim_eligible", False)


def test_accusation_of_aggression_does_not_veto_disciplinary_topic(monkeypatch):
    from app.config import settings
    from app.fpt_scope import is_topic_relevant_source

    question = "un fonctionnaire territorial es accusé sans preuve d'agression sexuelle , aucun dépot de plainte as été déposé. il es convoqué par sa direction pour le sanctionner sans conseil de discipline . comment axer sa défense ?"
    article = {"title": "Code général de la fonction publique — article L532-4",
               "article": "L532-4", "excerpt": "Le fonctionnaire a droit à la communication de son dossier individuel."}
    unrelated = {"title": "Décret relatif aux congés annuels", "excerpt": "Les congés annuels sont accordés."}
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", False)
    assert not is_topic_relevant_source(question, article)
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", True)
    assert is_topic_relevant_source(question, article)
    assert not is_topic_relevant_source(question, unrelated)
    assert not is_topic_relevant_source("Je suis victime d'une agression par un usager", article)
    assert not is_topic_relevant_source(question, {**article, "title": "Code du travail — article L532-4"})
