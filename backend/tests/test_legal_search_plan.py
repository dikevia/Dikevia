from app.legal_search_plan import (
    build_official_research_axes,
    build_official_search_query,
    build_official_search_queries,
    merge_ai_and_fallback_research_queries,
)


def test_hierarchical_report_without_known_use_gets_targeted_clarification():
    from app.legal_search_plan import clarification_for_hierarchical_report

    assert clarification_for_hierarchical_report(
        "Mon chef m as fait un rapport, puis-je le contester ?"
    ) == (
        "Pour vous répondre correctement, savez-vous si ce rapport est simplement "
        "un document interne, s'il a été versé à votre dossier individuel, ou s'il "
        "s'inscrit dans une enquête administrative ou une procédure disciplinaire ?"
    )
    assert clarification_for_hierarchical_report(
        "Mon supérieur m'a transmis un rapport dans une procédure disciplinaire."
    ) is None
    assert clarification_for_hierarchical_report(
        "Comment contester un rapport interne de mon chef ?"
    ) is None


def test_rqth_question_builds_cgfp_prevention_and_case_law_axes():
    question = "J'ai une reconnaissance RQTH, puis-je demander un aménagement de poste ?"
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)

    assert any("CGFP article L131-8" in query for query in queries)
    assert any("décret 85-603" in query and "article 24" in query for query in queries)
    assert any("jurisprudence administrative" in query for query in queries)
    assert any("L131-8" in axis for axis in axes)
    assert any("médecin de prévention" in axis for axis in axes)
    assert len(queries) <= 6


def test_disability_topic_matches_plain_language_and_acronym_variants():
    from app.legal_topic_registry import DISABILITY_WORKPLACE_TOPIC
    from app.legal_search_plan import _fold, _contains_trigger

    for question in (
        "J'ai une RQTH",
        "Je suis reconnu travailleur handicapé",
        "Je demande l'adaptation de mon poste",
    ):
        folded = _fold(question)
        assert any(_contains_trigger(folded, trigger) for trigger in DISABILITY_WORKPLACE_TOPIC["triggers"])


def test_nbi_question_targets_official_fpt_implementing_decrees():
    queries = build_official_search_queries("Qu'est-ce qu'une NBI ?")
    joined = " ".join(queries).casefold()

    assert any("décret 2006-779" in query for query in queries)
    assert any("décret 93-863" in query for query in queries)
    assert any("décret 2006-780" in query for query in queries)
    assert all(len(query) <= 500 for query in queries)


def test_ifse_definition_targets_the_official_decree_notice_and_fpt_equivalence():
    queries = build_official_search_queries("C'est quoi l'IFSE dans la fonction publique territoriale ?")
    joined = " ".join(queries).casefold()

    assert "notice du décret 2014-513" in joined
    assert "indemnité de fonctions de sujétions et d'expertise" in joined
    assert "complément indemnitaire annuel" in joined
    assert "décret 91-875" in joined
    assert "équivalence" in joined
    assert all(len(query) <= 500 for query in queries)


def test_annual_evaluation_contestation_targets_cgfp_and_territorial_implementing_decree():
    question = "Mon agent de maîtrise m'as fait une évaluation annuelle à charge, puis-je la contester ?"
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)
    assert "L521-1" in query
    assert "L521-5" in query
    assert "décret 2014-1526" in query
    assert any("CGFP L521-1 L521-3 L521-5" in item for item in queries)
    assert any("décret 2014-1526 articles 2 3 4 5 6 7" in item for item in queries)
    assert any("révision" in item or "revision" in item for item in queries)


def test_overtime_query_targets_fpt_ihts_decrees_and_local_deliberation():
    query = build_official_search_query("On ne me paie pas mes heures supplémentaires")
    assert "heures supplémentaires" in query
    assert "décret 2002-60" in query
    assert "décret 91-875" in query
    assert "délibération" in query


def test_contract_agent_query_targets_the_territorial_contractual_regime():
    query = build_official_search_query("Mon employeur ne renouvelle pas mon CDD")
    assert "agents contractuels territoriaux" in query
    assert "décret 88-145" in query


def test_disciplinary_query_targets_fpt_procedure_and_case_law():
    query = build_official_search_query("Je conteste une sanction disciplinaire")
    assert "fonction publique territoriale" in query
    assert "décret 89-677" in query
    assert "jurisprudence administrative" in query


def test_exact_article_lookup_is_not_broadened():
    question = "Que prévoit l'article L999-999 du CGFP ?"
    assert build_official_search_query(question) == question


def test_query_respects_official_connector_length_limit():
    question = "heures supplémentaires " + ("situation détaillée " * 40)
    assert len(build_official_search_query(question)) <= 500


def test_substantive_question_with_article_reference_still_searches_related_fpt_sources():
    question = "L'article L123-4 n'est pas respecté : mes heures supplémentaires restent impayées."
    query = build_official_search_query(question)
    assert query.startswith(question)
    assert "décret 2002-60" in query
    assert "décret 91-875" in query


def test_short_follow_up_keeps_prior_context_but_expands_current_topic():
    query = build_official_search_query(
        "Et pour les contractuels ?\nQue prévoit l'article L999-999 du CGFP ?"
    )
    assert query.startswith("Et pour les contractuels ?")
    assert "décret 88-145" in query


def test_union_rights_query_targets_current_cgfp_book_ii_and_local_rules():
    query = build_official_search_query(
        "Quels sont les droits syndicaux des représentants du personnel ?"
    )
    assert "CGFP livre II" in query
    assert "exercice du droit syndical" in query
    assert "crédit temps syndical" in query
    assert "délibération" in query
    # The 1985 implementing decree was repealed from 1 February 2025;
    # it must not be promoted as the current legal framework.
    assert "décret 85-397" not in query


def test_union_rights_search_expansion_is_applied_to_short_follow_up():
    query = build_official_search_query("Et pour les locaux syndicaux ?")
    assert query.startswith("Et pour les locaux syndicaux ?")
    assert "CGFP livre II" in query


def test_union_rights_search_expansion_recognizes_asa_and_union_time_credit():
    asa_query = build_official_search_query("Mon ASA syndicale est refusée.")
    credit_query = build_official_search_query("On me retire mon crédit d'heures syndical.")
    assert "CGFP livre II" in asa_query
    assert "CGFP livre II" in credit_query

 
def test_contractual_status_does_not_mask_working_time_search_expansion():
    query = build_official_search_query(
        "Je suis contractuel et mon employeur refuse de payer mes heures supplémentaires."
    )
    assert "décret 2002-60" in query
    assert "décret 88-145" not in query



def test_union_rights_builds_distinct_bounded_research_axes():
    queries = build_official_search_queries(
        "Quels sont les droits syndicaux des représentants du personnel ?"
    )
    assert 2 <= len(queries) <= 3
    assert len(queries) == len(set(queries))
    assert "CGFP livre II" in queries[1]
    assert "autorisations speciales absence syndicale" in queries[2]
    assert all(len(query) <= 500 for query in queries)


def test_unclassified_question_still_searches_the_fpt_framework_and_case_law():
    question = "Est-ce que mon employeur peut me convoquer demain ?"
    queries = build_official_search_queries(question)
    assert len(queries) == 3
    assert queries[0].startswith(question)
    assert "fonction publique territoriale" in queries[0]
    assert "CGFP" in queries[1]
    assert "agent territorial" in queries[2]
    assert "jurisprudence administrative" in queries[2]
    assert all(len(query) <= 500 for query in queries)


def test_research_axis_count_can_be_reduced_by_caller():
    queries = build_official_search_queries(
        "Quels sont les droits syndicaux des représentants du personnel ?",
        max_queries=2,
    )
    assert len(queries) == 2



def test_overtime_builds_fpt_ihts_and_local_implementation_axes():
    queries = build_official_search_queries(
        "Je suis contractuel et mes heures supplémentaires ne sont pas payées."
    )
    assert len(queries) == 3
    assert "décret 2002-60" in queries[0]
    assert "décret 91-875" in queries[1]
    assert "décret 2001-623" in queries[2]
    assert all(len(query) <= 500 for query in queries)


def test_contract_question_builds_specific_territorial_contract_axes():
    queries = build_official_search_queries("Mon employeur ne renouvelle pas mon CDD")
    assert len(queries) == 3
    assert "décret 88-145" in queries[1]
    assert "non renouvellement" in queries[2]


def test_working_time_question_builds_fpt_framework_axes():
    queries = build_official_search_queries("Comment fonctionne l annualisation du temps de travail ?")
    assert len(queries) == 3
    assert "décret 2001-623" in queries[1]
    assert "décret 2000-815" in queries[2]



def test_exact_article_request_does_not_trigger_additional_research_axes():
    question = "Que prévoit l'article L123-4 du CGFP sur les droits syndicaux ?"
    assert build_official_search_queries(question) == [question]



def test_short_follow_up_keeps_previous_legal_topic_for_official_research():
    contextual_question = (
        "Et pour les contractuels ?\n"
        "Quels sont les droits syndicaux des représentants du personnel ?"
    )
    queries = build_official_search_queries(contextual_question)
    assert len(queries) == 3
    assert "Et pour les contractuels ?" in queries[0]
    assert "CGFP livre II" in queries[0]
    assert "droit syndical" in queries[1]
    assert "autorisations speciales absence syndicale" in queries[2]



def test_overtime_does_not_count_as_a_second_generic_working_time_topic():
    queries = build_official_search_queries(
        "Je suis contractuel et mon employeur refuse de payer mes heures supplémentaires."
    )
    assert len(queries) == 3
    assert "IHTS" in " ".join(queries)
    assert "décret 2002-60" in " ".join(queries)
    assert "décret 2000-815" not in " ".join(queries)


def test_compound_question_keeps_union_rights_and_overtime_as_separate_issues():
    question = (
        "Je suis contractuel, mes heures supplémentaires ne sont pas payées "
        "et mon ASA syndicale est refusée."
    )
    queries = build_official_search_queries(question)
    assert len(queries) == 3
    assert "CGFP livre II" in queries[0]
    assert "droit syndical" in queries[1]
    assert "IHTS" in queries[2]
    assert "décret 2002-60" in queries[2]

def test_staffing_shortage_searches_health_safety_and_work_conditions():
    question = "Ma direction ne renforce pas des équipes en manque de personnel."
    queries = build_official_search_queries(question)
    assert len(queries) == 3
    assert "sante securite" in queries[1]
    assert "decret 85-603" in queries[1]
    assert "charge de travail" in queries[2]


def test_titular_termination_searches_radiation_and_cessation_of_functions():
    question = "Je suis titulaire, ma collectivité peut-elle me virer ?"
    queries = build_official_search_queries(question)
    assert len(queries) == 3
    assert "radiation des cadres" in queries[1]
    assert "insuffisance professionnelle" in queries[2]



def test_everyday_understaffing_and_termination_phrasing_builds_legal_queries():
    staffing = build_official_search_queries("Dans mon service on n'est pas assez nombreux.")
    termination = build_official_search_queries("Ma collectivité veut me mettre dehors.")
    assert len(staffing) == 3
    assert "decret 85-603" in staffing[1]
    assert "charge de travail" in staffing[2]
    assert len(termination) == 3
    assert "radiation des cadres" in termination[1]



def test_unfamiliar_plain_language_question_is_not_searched_as_private_sector_law():
    query = build_official_search_query("Mon chef me convoque sans explication.")
    assert "fonction publique territoriale" in query
    assert "agent territorial" in query
    assert "code du travail" not in query

def test_harassment_questions_build_distinct_fpt_and_case_law_search_axes():
    queries = build_official_search_queries("Je subis un harcèlement moral au travail.")
    assert len(queries) == 3
    assert "harcèlement moral" in queries[1]
    assert "agent public territorial" in queries[1]
    assert "jurisprudence administrative" in queries[2]
    assert all("fonction publique territoriale" in query or "territorial" in query for query in queries)


def test_functional_protection_question_builds_fpt_specific_axes():
    queries = build_official_search_queries("Ma collectivité refuse ma demande de protection fonctionnelle.")
    assert len(queries) == 3
    assert "protection fonctionnelle" in queries[1]
    assert "agent territorial" in queries[1]
    assert "Conseil d'État" in queries[2]


def test_disciplinary_question_builds_specific_fpt_research_axes():
    queries = build_official_search_queries("Je conteste une sanction disciplinaire.")
    assert len(queries) == 3
    assert "discipline fonction publique territoriale" in queries[1]
    assert "décret 89-677" in queries[2]


def test_citis_question_builds_specific_territorial_research_axes():
    queries = build_official_search_queries("Ma demande de CITIS après un accident de service est refusée.")
    assert len(queries) == 3
    assert "CITIS agent territorial" in queries[1]
    assert "décret 87-602" in queries[1]
    assert "imputabilité au service" in queries[2]


def test_nbi_question_builds_dedicated_cgfp_and_fpt_decree_search_axes():
    question = "C est quoi une NBI ? et comment sont montants calculés?"
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    assert "L712-12" in query
    assert "L712-13" in query
    assert "décret 2006-779" in query
    assert any("L712-12" in item and "L712-13" in item for item in queries)
    assert any("93-863" in item and "2006-779" in item for item in queries)
    # A single legal topic is not a mandatory multi-issue coverage axis.
    assert axes == []


def test_remuneration_question_builds_fpt_and_local_deliberation_axes():
    queries = build_official_search_queries("Ma collectivité refuse de verser mon IFSE.")
    assert len(queries) == 3
    assert "IFSE indemnité de fonctions" in queries[1]
    assert "décret 2014-513" in queries[1]
    assert "régime indemnitaire" in queries[2]
    assert "délibération assemblée" in queries[2]
    assert "décret 91-875" in queries[2]


def test_compound_union_and_disciplinary_question_keeps_both_topics():
    queries = build_official_search_queries(
        "Mon ASA syndicale est refusée et je fais aussi l'objet d'une sanction disciplinaire."
    )
    assert len(queries) == 3
    assert "droit syndical" in queries[1]
    assert "discipline fonction publique territoriale" in queries[2]
    assert all(len(query) <= 500 for query in queries)

def test_trainee_evaluation_question_searches_its_specific_fpt_status_regime():
    question = "Je suis fonctionnaire stagiaire et je veux contester mon évaluation annuelle."
    queries = build_official_search_queries(question)
    assert any("décret 2014-1526" in item for item in queries)
    assert any("décret 92-1194" in item for item in queries)

def test_contractual_evaluation_question_uses_contractual_regime_not_civil_servant_decree():
    question = "Je suis contractuel et je veux contester mon évaluation annuelle."
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    assert "décret 88-145" in query
    assert "CDI" in query
    assert "CDD supérieur à un an" in query
    assert "contrat de projet" in query
    assert "décret 2014-1526" not in query
    assert any("jurisprudence administrative" in item for item in queries)
    assert any("décret 88-145" in item for item in queries)
    assert all("décret 2014-1526" not in item for item in queries)
    assert len(axes) == 1
    assert "décret 88-145" in axes[0]
    assert "décret 2014-1526" not in axes[0]



def test_annual_evaluation_question_does_not_trigger_stagiaire_or_avancement_axes():
    question = (
        "Mon agent de maîtrise m'a fait une évaluation annuelle à charge, "
        "puis-je la contester ?"
    )
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    joined = " ".join(queries).casefold()
    assert any("décret 2014-1526" in query for query in queries)
    assert any("révision" in query or "revision" in query for query in queries)
    assert "décret 92-1194" not in joined
    assert "reprise ancienneté" not in joined
    assert not any("décret 92-1194" in axis for axis in axes)


def test_contractual_annual_evaluation_does_not_mix_civil_servant_rules():
    question = "Je suis agent contractuel territorial et je veux contester mon évaluation annuelle."
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    joined = " ".join(queries).casefold()
    assert "décret 88-145" in joined
    assert "décret 2014-1526" not in joined
    assert all("décret 2014-1526" not in axis for axis in axes)


def test_annual_evaluation_with_unknown_status_searches_both_fpt_regimes_separately():
    question = (
        "Mon agent de maîtrise m'a fait une évaluation annuelle à charge, "
        "puis-je la contester ?"
    )
    queries = build_official_search_queries(question)
    joined = " ".join(queries).casefold()

    assert any("décret 2014-1526" in query for query in queries)
    assert any("décret 88-145 article 1-3" in query for query in queries)
    assert any("jurisprudence administrative" in query for query in queries)
    assert any("quinze jours francs" in query for query in queries)
    assert any("commission administrative paritaire" in query or "cap" in query for query in queries)
    assert all(len(query) <= 500 for query in queries)
    assert "décret 92-1194" not in joined
    assert "reprise ancienneté" not in joined


def test_professional_interview_alone_does_not_trigger_career_or_trainee_research():
    queries = build_official_search_queries(
        "Je souhaite contester le compte rendu de mon entretien professionnel annuel."
    )
    joined = " ".join(queries).casefold()
    assert any("décret 2014-1526" in query for query in queries)
    assert any("décret 88-145 article 1-3" in query for query in queries)
    assert "décret 92-1194" not in joined
    assert "reprise ancienneté" not in joined


def test_unknown_evaluation_status_keeps_both_regimes_as_conditional_axes():
    axes = build_official_research_axes(
        "Mon agent de maîtrise m'a fait une évaluation annuelle à charge, puis-je la contester ?"
    )
    assert len(axes) == 2
    assert any("décret 2014-1526" in axis for axis in axes)
    assert any("décret 88-145 article 1-3" in axis for axis in axes)
    assert any("CDD supérieur à un an" in axis for axis in axes)


def test_titular_evaluation_does_not_create_a_contractual_axis():
    question = "Je suis fonctionnaire titulaire et je veux contester mon évaluation annuelle."
    axes = build_official_research_axes(question)
    queries = build_official_search_queries(question)
    assert len(axes) == 1
    assert "décret 2014-1526" in axes[0]
    assert "décret 88-145" not in axes[0]
    assert all("décret 88-145" not in query for query in queries)
    assert any("jurisprudence administrative" in query for query in queries)


def test_six_year_contract_question_does_not_inject_preselected_article_numbers():
    question = (
        "Un agent contractuel de la fonction publique territoriale en CDD peut-il "
        "bénéficier d’un renouvellement au-delà de 6 ans et obtenir un CDI ? "
        "Précise les conditions, l’ancienneté et les interruptions entre contrats."
    )
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)

    # The deterministic fallback may preserve the subject and broad legal field,
    # but the article selection must come from the live AI research planner and
    # verified official retrieval, not a problem-specific hardcoded article list.
    for article in ("L332-9", "L332-10", "L332-11", "L332-23", "L452-44"):
        assert article not in query
        assert all(article not in item for item in queries)
        assert all(article not in item for item in axes)
    assert "contractuel" in query.casefold()
    assert "CDI" in query



def test_gemini_plan_keeps_independent_fallback_axes_for_compound_health_case():
    question = (
        "Je suis fonctionnaire territorial titulaire dans une mairie. "
        "J’ai été victime d’un accident sur mon lieu de travail, reconnu comme imputable au service. "
        "Après plusieurs mois d’arrêt, le médecin estime que mon état nécessite une reprise "
        "à temps partiel thérapeutique. Mon employeur envisage une disponibilité d’office "
        "et je m’interroge aussi sur le maintien dans l’emploi, le reclassement et les recours."
    )
    fallback_queries = build_official_search_queries(question)
    fallback_axes = build_official_research_axes(question)
    assert len(fallback_axes) >= 2
    assert len(fallback_queries) >= 3

    # Simulate a plausible Gemini plan that identifies the return-to-work and
    # availability issues but omits one of the explicit legal mechanisms.
    ai_queries = [
        "temps partiel thérapeutique fonctionnaire territorial",
        "disponibilité d’office raison de santé fonction publique territoriale",
        "reclassement inaptitude physique agent territorial",
        "recours décision administrative agent public",
        "maintien dans l’emploi collectivité territoriale",
    ]
    merged = merge_ai_and_fallback_research_queries(
        ai_queries, fallback_queries, fallback_axes, max_queries=5,
    )

    assert len(merged) == 5
    assert len(merged) == len(set(merged))
    assert merged[:4] == ai_queries[:4]
    assert fallback_queries[1] in merged


def test_gemini_plan_is_not_replaced_by_fallback_for_single_topic():
    question = "Ma demande de CITIS après un accident de service est refusée."
    fallback_queries = build_official_search_queries(question)
    fallback_axes = build_official_research_axes(question)
    assert fallback_axes == []

    ai_queries = [
        "CITIS imputabilité au service fonctionnaire territorial",
        "congé invalidité temporaire accident de service",
    ]
    merged = merge_ai_and_fallback_research_queries(
        ai_queries, fallback_queries, fallback_axes, max_queries=5,
    )
    assert merged[:len(ai_queries)] == ai_queries
    assert fallback_queries[1] in merged
    assert len(merged) <= 5


def test_merged_research_queries_respect_the_five_query_budget():
    merged = merge_ai_and_fallback_research_queries(
        [f"axe IA {index}" for index in range(1, 8)],
        [f"recherche de secours {index}" for index in range(1, 5)],
        ["axe de secours A", "axe de secours B", "axe de secours C"],
        max_queries=5,
    )
    assert len(merged) == 5
    assert merged == ["axe IA 1", "axe IA 2", "axe IA 3", "axe IA 4", "recherche de secours 2"]

def test_therapeutic_part_time_after_citis_has_a_dedicated_cgfp_and_fpt_decree_axis():
    question = (
        "Je suis fonctionnaire territorial titulaire. Après un CITIS pour accident de service, "
        "je souhaite reprendre à temps partiel pour raison thérapeutique. "
        "Quelles conditions et quelles conséquences sur ma rémunération ?"
    )
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)

    # The TPT route must retrieve its own CGFP chapter and FPT implementing
    # decree; it must not be diluted into ordinary part-time/IHTS research.
    assert "L823-1" in query
    assert "L823-6" in query
    assert "décret 87-602" in query
    assert any("L823-1" in item and "décret 87-602" in item for item in queries)
    assert any("CITIS" in item and "décret 87-602" in item for item in queries)
    assert not any("heures supplémentaires IHTS" in item for item in queries)
    assert any("L823-1" in item for item in axes)
    assert any("CITIS" in item for item in axes)


def test_plain_language_mi_temps_therapeutique_uses_the_specific_tpt_axis():
    question = "Après mon accident de service, je peux reprendre à mi-temps thérapeutique ?"
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)
    assert "L823-1" in query
    assert any("L823-1" in item for item in queries)
    assert not any("heures supplémentaires IHTS" in item for item in queries)



def test_personal_convenience_availability_targets_decree_86_68_article_21():
    question = "Un agent titulaire peut-il demander une disponibilité pour convenances personnelles ?"
    query = build_official_search_query(question)
    queries = build_official_search_queries(question)

    assert "décret 86-68" in query
    assert "article 21" in query
    assert "convenances personnelles" in query
    assert len(queries) == 3
    assert "décret 86-68" in queries[1]
    assert "article 21" in queries[1]
    assert "réintégration" in queries[2]
    assert all("radiation des cadres" not in item for item in queries)
    assert all("suivi conjoint" not in item for item in queries)
    assert all(len(item) <= 500 for item in queries)


def test_personal_convenience_availability_does_not_get_diluted_by_generic_mobility_route():
    question = "Je souhaite une disponibilité pour convenances personnelles."
    queries = build_official_search_queries(question)
    assert len(queries) == 3
    assert "décret 86-68" in queries[0]
    assert "décret 86-68" in queries[1]
    assert "CGFP positions statutaires" in queries[2]
    assert all("suivi conjoint" not in item for item in queries)


def test_ambiguous_hierarchical_convocation_with_union_support_does_not_assume_procedure():
    question = (
        "Je suis titulaire de la fonction publique territoriale, "
        "puis-je être accompagné d'un syndicat lors d'une convocation par ma hiérarchie ?"
    )

    # The question does not establish whether this is an ordinary interview,
    # an administrative inquiry or disciplinary proceedings. Ask for context
    # before selecting competing legal research routes.
    assert build_official_research_axes(question) == []


def test_explicit_disciplinary_hierarchical_convocation_keeps_both_research_axes():
    question = (
        "Je suis titulaire de la fonction publique territoriale. "
        "Puis-je être accompagné d'un syndicat lors d'une convocation "
        "par ma hiérarchie pour un entretien disciplinaire ?"
    )
    axes = build_official_research_axes(question)
    joined = " ".join(axes).casefold()

    assert any("entretien hiérarchique ordinaire" in axis for axis in axes)
    assert any("procédure disciplinaire" in axis for axis in axes)
    assert "droits de la défense" in joined


def test_agent_assaulted_by_service_user_retrieves_protection_and_workplace_safety_axes():
    question = (
        "Je suis titulaire de la FPT. J'ai été agressé par un usager "
        "et mon chef ne veut pas que je fasse de rapport car il connaît l'usager."
    )
    axes = build_official_research_axes(question)
    joined = " ".join(axes).casefold()

    assert any("protection fonctionnelle" in axis for axis in axes)
    assert any("santé sécurité travail" in axis for axis in axes)
    assert any("rapport circonstancié" in axis for axis in axes)
    assert len(axes) >= 2


def test_required_research_axes_are_deduplicated_and_bounded():
    from app.legal_search_plan import select_required_research_axes

    axes = select_required_research_axes([
        "  axe juridique A   ",
        "axe juridique A",
        "axe juridique B",
        "",
        None,
    ])
    assert axes == ["axe juridique A", "axe juridique B"]


def test_required_research_axes_never_depend_on_model_generated_issue_labels():
    from app.legal_search_plan import select_required_research_axes

    # The orchestrator supplies only deterministic axes derived from the
    # user's wording; LLM planning labels are intentionally not accepted here.
    deterministic_axes = build_official_research_axes(
        "Je suis titulaire. Je suis agressé par un usager et mon chef refuse le rapport."
    )
    selected = select_required_research_axes(deterministic_axes)
    assert selected == deterministic_axes
    assert all(axis in deterministic_axes for axis in selected)


def test_orchestrator_does_not_promote_llm_refinement_labels_to_required_axes():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "orchestrator.py").read_text()
    assert "refinement.legal_issues" not in source
    assert "research_axes = select_required_research_axes(fallback_axes)" in source


def test_compound_query_reserves_one_fallback_within_budget():
    fallback_queries = [
        "question large initiale",
        "axe secours heures supplementaires",
        "axe secours accident de service",
        "axe secours droits syndicaux",
    ]
    fallback_axes = [
        "axe obligatoire heures supplementaires",
        "axe obligatoire accident de service",
        "axe obligatoire droits syndicaux",
    ]
    ai_queries = [
        "plan IA sujet A",
        "plan IA sujet B",
        "plan IA sujet C",
        "plan IA sujet D",
        "plan IA sujet E",
    ]

    merged = merge_ai_and_fallback_research_queries(
        ai_queries, fallback_queries, fallback_axes, max_queries=5,
    )

    assert len(merged) == 5
    assert merged[:4] == ai_queries[:4]
    assert merged[4] == fallback_queries[1]



def test_ai_plan_always_keeps_one_deterministic_fallback_when_only_broad_query_exists():
    ai_queries = [
        "plan IA priorité 1",
        "plan IA priorité 2",
        "plan IA priorité 3",
    ]
    fallback_queries = ["question utilisateur enrichie"]
    merged = merge_ai_and_fallback_research_queries(
        ai_queries, fallback_queries, [], max_queries=3,
    )
    assert merged == [
        "plan IA priorité 1",
        "plan IA priorité 2",
        "question utilisateur enrichie",
    ]


def test_deterministic_fallback_is_used_when_ai_plan_is_empty():
    fallback_queries = [
        "question utilisateur enrichie",
        "axe secours heures supplémentaires",
    ]
    merged = merge_ai_and_fallback_research_queries(
        [], fallback_queries, ["axe juridique heures supplémentaires"], max_queries=3,
    )
    assert merged == fallback_queries



def test_single_query_budget_prefers_semantic_plan():
    merged = merge_ai_and_fallback_research_queries(
        ["plan IA non vérifié"],
        ["question utilisateur avec expansion juridique officielle"],
        [],
        max_queries=1,
    )
    assert merged == ["plan IA non vérifié"]


def test_code_research_queries_never_exceed_the_configured_budget():
    from app.orchestrator import _build_code_research_queries

    result = _build_code_research_queries(
        ["axe 1", "axe 2", "axe 3", "axe 4", "axe 5", "axe 6"],
        ["article L1", "article L2"],
        max_queries=5,
    )
    assert result == ["axe 1", "axe 2", "axe 3", "axe 4", "axe 5"]
    assert len(result) == 5


def test_code_research_queries_use_only_remaining_budget_for_exact_articles():
    from app.orchestrator import _build_code_research_queries

    result = _build_code_research_queries(
        ["axe 1", "axe 2"],
        ["article L1", "article L1", "article L2"],
        max_queries=3,
    )
    assert result == ["axe 1", "axe 2", "article L1"]


def test_code_research_query_budget_zero_returns_no_queries():
    from app.orchestrator import _build_code_research_queries

    assert _build_code_research_queries(
        ["axe 1"], ["article L1"], max_queries=0,
    ) == []



def test_medico_social_ihts_exception_becomes_a_mandatory_research_axis():
    from app.legal_search_plan import build_official_research_axes

    axes = build_official_research_axes(
        "Je suis cadre de santé paramédical territorial. Quel est mon contingent mensuel d'IHTS ?"
    )
    assert len(axes) >= 2
    assert any("IHTS" in axis for axis in axes)
    assert any("équivalence exacte" in axis and "contingent mensuel" in axis for axis in axes)


def test_general_social_filiere_does_not_trigger_paramedical_ihts_exception_axis():
    from app.legal_search_plan import build_official_research_axes

    axes = build_official_research_axes(
        "Je travaille dans la filière sociale territoriale. Quel est mon contingent d'IHTS ?"
    )
    assert not any("équivalence exacte" in axis for axis in axes)


def test_plural_territorial_medico_social_cadre_names_keep_the_specific_ihts_axis():
    from app.legal_search_plan import build_official_research_axes

    axes = build_official_research_axes(
        "Les cadres territoriaux de santé paramédicaux peuvent-ils dépasser le contingent d'IHTS ?"
    )
    assert any("équivalence exacte" in axis for axis in axes)
def test_generic_union_assistance_wording_triggers_required_clarification():
    from app.legal_search_plan import clarification_for_union_assistance_summons

    question = (
        "Un agent convoqué par sa hiérarchie peut-il bénéficier d'un accompagnement syndical ?"
    )
    clarification = clarification_for_union_assistance_summons(question)
    assert clarification is not None
    assert "entretien hiérarchique ordinaire" in clarification
    assert build_official_research_axes(question) == []


def test_bereavement_question_builds_targeted_territorial_research_axes():
    question = (
        "Un agent demande une autorisation d'absence après le décès de son grand-père. "
        "La direction peut-elle exiger le livret de famille ?"
    )
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    assert any("grand parent" in query or "grand pere" in query for query in queries)
    assert any("livret de famille" in query for query in queries)
    assert any("justificatif" in axis or "livret de famille" in axis for axis in axes)
    assert all(len(query) <= 500 for query in queries)


def test_grandparent_without_death_does_not_trigger_bereavement_research():
    question = "Quelles aides un agent peut-il demander pour accompagner son grand-père âgé ?"
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    assert not any("deces" in query.casefold() or "obseques" in query.casefold() for query in queries)
    assert axes == []


def test_grandparent_death_still_triggers_bereavement_and_kinship_proof_axes():
    question = (
        "Après le décès de son grand-père, un agent peut-il demander une autorisation d'absence "
        "et la direction peut-elle exiger le livret de famille ?"
    )
    queries = build_official_search_queries(question)
    axes = build_official_research_axes(question)
    assert any("deces grand parent" in query or "deces grand pere" in query for query in queries)
    assert any("livret de famille" in query for query in queries)
    assert any("justificatif" in axis for axis in axes)


def test_five_deterministic_axes_cannot_displace_semantic_plan():
    fallback_queries = [
        "question globale enrichie",
        "axe déterministe 1",
        "axe déterministe 2",
        "axe déterministe 3",
        "axe déterministe 4",
        "axe déterministe 5",
    ]
    fallback_axes = [
        "axe obligatoire 1",
        "axe obligatoire 2",
        "axe obligatoire 3",
        "axe obligatoire 4",
        "axe obligatoire 5",
    ]
    ai_queries = ["plan IA général", "plan IA complémentaire"]

    merged = merge_ai_and_fallback_research_queries(
        ai_queries, fallback_queries, fallback_axes, max_queries=5,
    )

    assert merged[:2] == ai_queries
    assert merged[2:] == fallback_queries[1:4]


def test_semantic_queries_dedupe_french_spelling_without_dropping_distinct_legal_issues():
    from app.legal_search_plan import unique_research_queries

    previous = ["  Réintégration après disponibilité  "]
    queries = [
        "REINTEGRATION apres disponibilite",
        "Priorité d’affectation après disponibilité",
        "priorite d'affectation apres disponibilite",
        "Recours contre un refus de réintégration",
    ]

    assert unique_research_queries(queries, excluding=previous) == [
        "Priorité d’affectation après disponibilité",
        "Recours contre un refus de réintégration",
    ]


def test_everyday_first_person_aggression_activates_protection_search():
    question = "En accueillant du public, un usager m’a agressée."
    axes = build_official_research_axes(question)
    assert any("protection fonctionnelle" in axis for axis in axes)


def test_compound_plan_preserves_multiple_real_independent_axes():
    axes = ["CGFP congés annuels", "décret 2002-60 heures supplémentaires", "CGFP droit syndical"]
    model = ["recherche principale", "reformulation 1", "reformulation 2", "reformulation 3", "reformulation 4"]
    merged = merge_ai_and_fallback_research_queries(model, ["question enrichie", *axes], axes, max_queries=5)
    assert merged == model[:2] + axes


def test_compound_plan_does_not_reserve_an_already_present_axis():
    axes = ["CGFP congés annuels", "décret 2002-60 heures supplémentaires", "CGFP droit syndical"]
    model = [axes[0], "reformulation 1", "reformulation 2", "reformulation 3", "reformulation 4"]
    merged = merge_ai_and_fallback_research_queries(model, ["question enrichie", *axes], axes, max_queries=5)
    assert merged == model[:3] + axes[1:]


def test_therapeutic_part_time_alone_does_not_create_ordinary_sick_leave_axis():
    question = "Je souhaite reprendre à temps partiel thérapeutique."
    assert not any("CGFP congé maladie ordinaire" in query for query in build_official_search_queries(question))
    assert not any("CGFP congé maladie ordinaire" in axis for axis in build_official_research_axes(question))


def test_therapeutic_part_time_with_explicit_sick_leave_preserves_distinct_axis():
    question = "Après un congé maladie ordinaire, puis-je reprendre à temps partiel thérapeutique ?"
    assert any("CGFP congé maladie ordinaire" in axis for axis in build_official_research_axes(question))


def test_contested_grade_decision_reserves_primary_legal_axes_even_with_dated_pay_dispute():
    from app.legal_search_plan import career_decision_dispute_axes
    from app.orchestrator import _build_targeted_cgfp_article_queries

    # Synthetic case: no founder facts, dates, grade or identifiers.
    question = (
        "J'ai été promue à un nouveau grade. Mon arrêté a été signé. "
        "Depuis plusieurs mois mes bulletins de salaire restent inchangés. "
        "Après un rappel à l'ordre, un avis défavorable a été rendu."
    )
    axes = career_decision_dispute_axes(question)
    assert len(axes) == 4
    assert "L522-28" in axes[0]
    assert "L242-1" in axes[1] and "exceptions" in axes[1]
    assert "L712-2" in axes[2] and "68-1250" in axes[2]
    assert "L533-1" in axes[3]
    assert build_official_research_axes(question) == axes
    queries = build_official_search_queries(question)
    assert len(queries) <= 5 and all(axis in queries for axis in axes)
    assert _build_targeted_cgfp_article_queries(question) == [
        "article L522-28", "article L522-24", "article L712-2", "article L533-1",
    ]
    assert _build_targeted_cgfp_article_queries(question, "FPH") == []


def test_grade_decision_dispute_does_not_infer_pay_or_discipline_without_facts():
    from app.legal_search_plan import career_decision_dispute_axes

    axes = career_decision_dispute_axes(
        "Mon arrêté d'avancement de grade a été retiré, comment le contester ?"
    )
    assert len(axes) == 2 and "L242-1" in axes[1]
    assert not career_decision_dispute_axes("Comment obtenir une promotion interne ?")
    assert not career_decision_dispute_axes("Mon employeur refuse de payer ma prime depuis un an.")
    assert not career_decision_dispute_axes("Un avis défavorable à ma promotion a été rendu.")
    assert not career_decision_dispute_axes("Mon chef m'a fait un rappel à l'ordre.")


def test_crpa_withdrawal_scope_requires_the_named_code_and_official_evidence():
    from app.fpt_scope import classify_public_service_scope

    official = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code des relations entre le public et l'administration — L242-1",
        "article": "L242-1",
        "excerpt": "Le retrait d'une décision créatrice de droits est encadré par la loi.",
    }
    result = classify_public_service_scope(official, "FPT")
    assert result["scope"] == "COMMON_PUBLIC_SERVICE"
    assert result["claim_eligible"] is True
    unverified = classify_public_service_scope({**official, "source_type": "CGFP_SNAPSHOT"}, "FPT")
    assert unverified["claim_eligible"] is False
    unrelated = classify_public_service_scope({
        **official, "title": "Code de la route — L242-1",
    }, "FPT")
    assert not any("CRPA" in item for item in unrelated["evidence"])


def test_territorial_grade_article_does_not_apply_to_other_versants():
    from app.fpt_scope import classify_public_service_scope

    article = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — L522-28",
        "article": "L522-28",
    }
    assert classify_public_service_scope(article, "FPT")["claim_eligible"]
    assert not classify_public_service_scope(article, "FPE")["analysis_eligible"]


def test_added_duties_compensation_does_not_research_colleague_sick_leave():
    from app.legal_search_plan import added_duties_compensation_axes
    from app.legal_qualification import qualify_legal_question
    from app.orchestrator import (
        _build_targeted_cgfp_article_queries, _build_targeted_regulatory_queries,
        _semantic_hard_topic_exclusion,
    )

    question = (
        "Suite au congé maladie d'un collègue, je dois reprendre ses tâches en plus "
        "des miennes depuis plusieurs mois. Puis-je demander une compensation financière ?"
    )
    axes = added_duties_compensation_axes(question)
    assert len(axes) == 4
    assert "L714-5" in axes[0] and "2014-513" in axes[0]
    assert "2002-60" in axes[1] and "dépassement cycle" in axes[1]
    assert "68-1250" in axes[3]
    assert build_official_search_queries(question) == axes
    assert build_official_research_axes(question) == axes
    assert qualify_legal_question(question)["topic"] == "REMUNERATION"
    assert "SICK_LEAVE_AND_SERVICE_INJURY" not in qualify_legal_question(question)["topics"]
    assert _build_targeted_cgfp_article_queries(question) == ["article L714-4", "article L714-5"]
    assert not any("87-602" in q for q in _build_targeted_regulatory_queries(question))
    assert _semantic_hard_topic_exclusion(question, {
        "title": "Code général de la fonction publique — L822-3", "article": "L822-3",
    })
    assert not _semantic_hard_topic_exclusion(question, {
        "title": "Code général de la fonction publique — L714-5", "article": "L714-5",
    })


def test_added_duties_compensation_keeps_own_health_and_unrelated_questions_separate():
    from app.legal_search_plan import added_duties_compensation_axes

    assert not added_duties_compensation_axes("Je suis en arrêt maladie, ma prime est-elle maintenue ?")
    assert not added_duties_compensation_axes("Je reprends les missions d'un collègue, est-ce légal ?")
    assert not added_duties_compensation_axes("Je travaille en temps partiel, comment payer mes heures supplémentaires ?")
    assert not added_duties_compensation_axes("Après mon arrêt maladie, je reprends des missions en plus, quelle rémunération ?")
    assert added_duties_compensation_axes("Mon chef me donne des missions en plus sans dédommagement.")


def test_disciplinary_fallback_searches_merits_without_requiring_new_answer_axis():
    from app.legal_search_plan import build_official_research_axes

    question = "Je conteste une sanction disciplinaire."
    queries = build_official_search_queries(question)
    assert len(queries) == 3
    assert "droits défense" in queries[1]
    assert "décret 89-677" in queries[2]
    assert all(term in queries[2] for term in (
        "matérialité des faits", "qualification juridique", "proportionnalité",
        "vice de procédure", "jurisprudence administrative",
    ))
    assert build_official_research_axes(question) == []
    assert len(build_official_search_queries(question, max_queries=2)) == 2


def test_schedule_consultation_prioritizes_legal_mechanism_over_union_assistance():
    for question in (
        "Je suis fonctionnaire territorial titulaire. Mon employeur souhaite modifier mes horaires de travail sans consulter le CST. Quels sont mes droits et quels arguments mon syndicat peut-il opposer à l'administration ?",
        "La mairie impose de nouveaux horaires de travail sans avis du comité social territorial.",
        "On veut changer mon planning sans consulter le CST.",
    ):
        queries = build_official_search_queries(question)
        axes = build_official_research_axes(question)
        assert any("2001-623 article 4" in q for q in queries)
        assert any("L253-5 R253-7" in q for q in queries)
        assert any("2001-623 article 4" in q for q in axes)
        assert any("L253-5 R253-7" in q for q in axes)
        assert not any("CGFP livre II droit syndical" in q for q in axes)


def test_schedule_consultation_does_not_remove_explicit_union_rights():
    question = "La mairie veut modifier nos horaires sans consulter le CST. Quels sont mes droits syndicaux ?"
    axes = build_official_research_axes(question)
    assert any("L253-5 R253-7" in q for q in axes)
    assert any("CGFP livre II droit syndical" in q for q in axes)
    assert any("droit syndical" in q for q in build_official_search_queries("Quels sont mes droits syndicaux ?"))


def test_schedule_consultation_qualification_and_exact_discovery_leads():
    from app.legal_qualification import qualify_legal_question
    from app.orchestrator import (
        _build_targeted_cgfp_article_queries,
        _build_targeted_regulatory_queries,
        _cgfp_discovery_leads,
    )

    question = "Je suis fonctionnaire territorial titulaire. Mon employeur veut modifier mes horaires sans consulter le CST. Que peut faire mon syndicat ?"
    qualification = qualify_legal_question(question)
    assert qualification["topic"] == "WORKING_TIME"
    assert qualification["agent_status"] == "TITULAIRE_EXPLICIT"
    assert _build_targeted_cgfp_article_queries(question) == ["article L253-5", "article R253-7"]
    assert _cgfp_discovery_leads(question, "FPT", semantic_plan_active=True) == ["article L253-5", "article R253-7"]
    assert any("2001-623" in q and "article 4" in q for q in _build_targeted_regulatory_queries(question))
    assert _build_targeted_cgfp_article_queries(question, "FPE") == []
    assert not any("2001-623" in q for q in _build_targeted_regulatory_queries(question, "FPH"))


def test_replacement_at_ordinary_hours_keeps_ifses_nbi_and_review_ahead_of_overtime(monkeypatch):
    from app.config import settings
    from app.legal_search_plan import added_duties_compensation_axes
    from app.orchestrator import _build_targeted_regulatory_queries, _semantic_hard_topic_exclusion

    monkeypatch.setattr(settings, "juris_structured_case_facts_enabled", True)
    monkeypatch.setattr(settings, "juris_indemnity_research_trial_enabled", True)
    question = "Je remplace un collègue absent. Je n’effectue aucune heure supplémentaire. Puis-je être indemnisé ?"
    assert added_duties_compensation_axes(
        "Je reprends ses tâches en plus des miennes sans dépassement de mes horaires habituels. Quelle contrepartie ?"
    ) == added_duties_compensation_axes(question)
    from app.orchestrator import classify_question_intent
    assert classify_question_intent(question) == "PERSONAL_CASE"
    axes = added_duties_compensation_axes(question)
    assert len(axes) == 3
    assert "IFSE" in axes[0] and "2006-779" in axes[1] and "réexamen" in axes[2]
    targeted = _build_targeted_regulatory_queries(question)
    assert any("2006-779" in query for query in targeted)
    assert not any("68-1250" in query or "2002-60" in query for query in targeted)
    assert _semantic_hard_topic_exclusion(question, {
        "official_number": "2002-60", "cross_encoder_guard_protected": True,
    })
    assert _semantic_hard_topic_exclusion(question, {"official_number": "68-1250"})
    assert not _semantic_hard_topic_exclusion(question, {"official_number": "91-875"})

    # A distinct question about work cycles still warrants overtime research.
    distinct = question + " Comment vérifier le dépassement du cycle de travail et les IHTS ?"
    assert any("2002-60" in axis for axis in added_duties_compensation_axes(distinct))
    # A reported third party's hours do not determine the requester's hours.
    third_party = "Je remplace un collègue qui a assuré ses missions sans dépasser ses horaires. Puis-je être indemnisé ?"
    assert any("2002-60" in axis for axis in added_duties_compensation_axes(third_party))


def test_indemnity_research_trial_is_opt_in_and_preserves_reference_plan(monkeypatch):
    from app.config import Settings, settings
    from app.legal_search_plan import added_duties_compensation_axes, PUBLIC_PAY_CLAIM_LAW_QUERY
    from app.orchestrator import _build_targeted_regulatory_queries, _semantic_hard_topic_exclusion

    assert Settings.model_fields["juris_indemnity_research_trial_enabled"].default is False
    monkeypatch.setattr(settings, "juris_structured_case_facts_enabled", True)
    monkeypatch.setattr(settings, "juris_answer_completeness_enabled", True)
    monkeypatch.setattr(settings, "juris_indemnity_research_trial_enabled", False)
    question = "Je reprends ses tâches en plus des miennes sans dépassement de mes horaires habituels. Puis-je obtenir une compensation financière ?"
    axes = added_duties_compensation_axes(question)
    assert len(axes) == 4
    assert "IFSE" in axes[0] and "2002-60" in axes[1]
    assert "réexamen" in axes[2] and axes[3] == PUBLIC_PAY_CLAIM_LAW_QUERY
    assert any("2002-60" in query for query in _build_targeted_regulatory_queries(question))
    assert not _semantic_hard_topic_exclusion(question, {
        "official_number": "2002-60", "cross_encoder_guard_protected": True,
    })
