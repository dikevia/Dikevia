import pytest

from app.legal_qualification import qualify_legal_question, build_contextual_research_context


def test_union_question_is_qualified_before_research_without_inventing_agent_status():
    result = qualify_legal_question(
        "Quels sont les droits syndicaux des représentants du personnel ?",
        "VILLE_SAINT_ETIENNE",
    )
    assert result["target_legal_field"] == "FRENCH_TERRITORIAL_PUBLIC_SERVICE"
    assert result["topic"] == "UNION_RIGHTS"
    assert result["agent_status"] == "NOT_SPECIFIED"
    assert result["employer_document_scope"] == "LOCAL_EMPLOYER_SELECTED"
    assert "VALIDATED_LOCAL_COLLECTIVITY_ACTS_AND_DOCUMENTS" in result["research_priorities"]


def test_explicit_contractual_status_is_detected_but_not_assumed():
    result = qualify_legal_question(
        "Je suis agent contractuel en CDD, mon employeur refuse le renouvellement.",
        "NATIONAL",
    )
    assert result["topic"] == "CONTRACTUAL_EMPLOYMENT"
    assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert result["employer_document_scope"] == "NATIONAL_CORPUS_ONLY"


def test_unknown_status_remains_unknown_for_working_time_question():
    result = qualify_legal_question("Mon chef m'impose le travail le dimanche.")
    assert result["topic"] == "WORKING_TIME"
    assert result["agent_status"] == "NOT_SPECIFIED"


def test_code_du_travail_is_never_assumed_without_verified_legal_basis():
    result = qualify_legal_question("Puis-je obtenir une prime ?")
    assert result["code_du_travail_rule"] == (
        "DO_NOT_APPLY_WITHOUT_VERIFIED_EXPRESS_LEGAL_BASIS_OR_REFERRAL"
    )
    assert any("not a determination of legal applicability" in item
               for item in result["qualification_limits"])


def test_union_rights_qualification_recognizes_common_short_forms():
    asa = qualify_legal_question("Mon ASA syndicale est refusée.")
    credit = qualify_legal_question("On me retire mon crédit d'heures syndical.")
    assert asa["topic"] == "UNION_RIGHTS"
    assert credit["topic"] == "UNION_RIGHTS"


def test_contractual_status_does_not_override_the_actual_legal_topic():
    result = qualify_legal_question(
        "Je suis contractuel et mon employeur refuse de payer mes heures supplémentaires."
    )
    assert result["topic"] == "WORKING_TIME"
    assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"

def test_staffing_shortage_is_qualified_as_work_conditions_not_unclassified():
    result = qualify_legal_question("Ma direction ne renforce pas des équipes en manque de personnel.")
    assert result["topic"] == "STAFFING_AND_WORK_CONDITIONS"


def test_titular_asking_if_the_collectivity_can_fire_them_is_qualified():
    result = qualify_legal_question("Je suis titulaire, ma collectivité peut-elle me virer ?")
    assert result["topic"] == "TERMINATION_OF_TITULAR"
    assert result["agent_status"] == "TITULAIRE_EXPLICIT"



def test_everyday_understaffing_and_termination_phrasing_is_understood():
    staffing = qualify_legal_question("Dans mon service on n'est pas assez nombreux.")
    termination = qualify_legal_question("Ma collectivité veut me mettre dehors.")
    assert staffing["topic"] == "STAFFING_AND_WORK_CONDITIONS"
    assert termination["topic"] == "TERMINATION_OF_TITULAR"


def test_fpe_and_fph_are_flagged_as_outside_the_product_scope():
    fpe = qualify_legal_question("Je suis fonctionnaire de l'État, puis-je obtenir cette prime ?")
    fph = qualify_legal_question("Je suis agent hospitalier, quels sont mes droits ?")
    assert fpe["scope_status"] == "OUT_OF_SCOPE_FPE"
    assert fph["scope_status"] == "OUT_OF_SCOPE_FPH"
    assert fpe["scope_evidence"]
    assert fph["scope_evidence"]


def test_private_sector_is_flagged_without_transposing_fpt_rules():
    result = qualify_legal_question("Je suis salarié du privé, mon employeur peut-il me sanctionner ?")
    assert result["scope_status"] == "OUT_OF_SCOPE_PRIVATE"


def test_bare_cdd_or_cdi_does_not_prove_fpt_contractual_agent_status():
    cdd = qualify_legal_question("Je suis en CDD, quels sont mes droits ?")
    cdi = qualify_legal_question("Je travaille en CDI.")
    assert cdd["agent_status"] == "EMPLOYMENT_STATUS_AMBIGUOUS"
    assert cdi["agent_status"] == "EMPLOYMENT_STATUS_AMBIGUOUS"


def test_explicit_territorial_contractual_status_remains_recognized():
    result = qualify_legal_question("Je suis agent contractuel en CDD dans une mairie.")
    assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert result["scope_status"] == "FPT_PRODUCT_SCOPE"


def test_mentioning_private_law_as_a_question_does_not_reclassify_the_agent():
    result = qualify_legal_question("Le Code du travail s'applique-t-il aux agents territoriaux ?")
    assert result["scope_status"] == "FPT_PRODUCT_SCOPE"


def test_everyday_french_wording_routes_common_fpt_topics():
    cases = (
        ("On me refuse mes heures sup.", "WORKING_TIME"),
        ("Je voudrais poser des congés, comment ça marche ?", "LEAVE"),
        ("Mon chef me demande de venir le dimanche.", "WORKING_TIME"),
        ("Je suis en arrêt maladie après un accident de service.", "SICK_LEAVE_AND_SERVICE_INJURY"),
        ("La mairie refuse ma protection fonctionnelle.", "HARASSMENT_AND_PROTECTION"),
        ("On me retire mes heures de décharge syndicale.", "UNION_RIGHTS"),
    )
    for question, expected_topic in cases:
        assert qualify_legal_question(question)["topic"] == expected_topic


def test_status_detection_is_independent_from_topic_and_handles_accents():
    cases = (
        ("Je suis fonctionnaire titulaire et on me sanctionne.", "DISCIPLINE", "TITULAIRE_EXPLICIT"),
        ("Je suis stagiaire et mon congé maladie est refusé.", "SICK_LEAVE_AND_SERVICE_INJURY", "STAGIAIRE_EXPLICIT"),
        ("Je suis agent contractuel, on ne me paie pas mes heures sup.", "WORKING_TIME", "CONTRACTUEL_EXPLICIT"),
    )
    for question, expected_topic, expected_status in cases:
        result = qualify_legal_question(question)
        assert result["topic"] == expected_topic
        assert result["agent_status"] == expected_status


def test_fpe_scope_detection_does_not_trigger_on_a_generic_ministry_mention():
    result = qualify_legal_question(
        "Ma collectivité échange avec le ministère sur les règles applicables aux agents territoriaux."
    )
    assert result["scope_status"] == "FPT_PRODUCT_SCOPE"


def test_fpe_scope_detects_state_agent_wording_without_accents():
    result = qualify_legal_question("Je suis fonctionnaire de l'Etat.")
    assert result["scope_status"] == "OUT_OF_SCOPE_FPE"



def test_short_followup_inherits_only_the_immediately_relevant_prior_question():
    from app.legal_qualification import build_contextual_research_question

    resolved = build_contextual_research_question(
        "Et pour les contractuels ?",
        ["Mon chef refuse de payer mes heures supplémentaires."],
    )
    assert resolved.startswith("Et pour les contractuels ?")
    assert "heures supplémentaires" in resolved


def test_new_independent_question_does_not_inherit_unrelated_history():
    from app.legal_qualification import build_contextual_research_question

    resolved = build_contextual_research_question(
        "Quels sont les droits à congés annuels ?",
        ["Mon chef refuse de payer mes heures supplémentaires."],
    )
    assert resolved == "Quels sont les droits à congés annuels ?"


def test_short_followup_without_prior_question_stays_unchanged():
    from app.legal_qualification import build_contextual_research_question

    assert build_contextual_research_question("Et pour les contractuels ?") == "Et pour les contractuels ?"

def test_explicit_status_followup_without_pour_keeps_previous_topic():
    from app.legal_qualification import build_contextual_research_question

    resolved = build_contextual_research_question(
        "Et les contractuels ?",
        ["Mon chef refuse de payer mes heures supplémentaires."],
    )
    assert "heures supplémentaires" in resolved


def test_new_legal_topic_starting_with_et_les_does_not_inherit_previous_topic():
    from app.legal_qualification import build_contextual_research_question

    question = "Et les congés annuels, comment ça marche ?"
    assert build_contextual_research_question(
        question,
        ["Mon chef refuse de payer mes heures supplémentaires."],
    ) == question


def test_new_legal_topic_starting_with_et_l_does_not_inherit_previous_topic():
    from app.legal_qualification import build_contextual_research_question

    question = "Et l'astreinte, comment est-elle rémunérée ?"
    assert build_contextual_research_question(
        question,
        ["Mon chef refuse de payer mes heures supplémentaires."],
    ) == question



def test_followup_context_preserves_topic_and_updates_explicit_agent_status():
    from app.legal_qualification import build_contextual_research_question

    resolved = build_contextual_research_question(
        "Et pour les contractuels ?",
        ["Mon chef refuse de payer mes heures supplémentaires."],
    )
    result = qualify_legal_question(resolved)
    assert result["topic"] == "WORKING_TIME"
    assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"



def test_independent_question_starting_with_et_does_not_inherit_previous_topic():
    from app.legal_qualification import build_contextual_research_question

    question = "Et ensuite, quels sont les délais pour les congés annuels ?"
    assert build_contextual_research_question(
        question,
        ["Mon chef refuse de payer mes heures supplémentaires."],
    ) == question



def test_plural_contractual_status_is_recognized_in_followup_wording():
    assert qualify_legal_question("Et pour les contractuels ?")["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert qualify_legal_question("Et pour les agentes contractuelles ?")["agent_status"] == "CONTRACTUEL_EXPLICIT"

def test_chained_followups_keep_the_last_substantive_legal_topic():
    from app.legal_qualification import build_contextual_research_question

    resolved = build_contextual_research_question(
        "Et pour les stagiaires ?",
        [
            "Mon chef refuse de payer mes heures supplémentaires.",
            "Et pour les contractuels ?",
        ],
    )
    assert resolved.startswith("Et pour les stagiaires ?")
    assert "heures supplémentaires" in resolved
    assert "contractuels" not in resolved



def test_qualification_uses_selected_versant_and_flags_cross_versant_cases():
    fpe = qualify_legal_question(
        "Je suis fonctionnaire de l'État, quels sont mes droits ?",
        public_service="FPE",
    )
    fph = qualify_legal_question(
        "Je suis agent hospitalier, quels sont mes droits ?",
        public_service="FPH",
    )
    assert fpe["target_legal_field"] == "FRENCH_STATE_PUBLIC_SERVICE"
    assert fpe["scope_status"] == "FPE_PRODUCT_SCOPE"
    assert "FPE_IMPLEMENTING_LAWS_DECREES_AND_ORDERS" in fpe["research_priorities"]
    assert fph["target_legal_field"] == "FRENCH_HOSPITAL_PUBLIC_SERVICE"
    assert fph["scope_status"] == "FPH_PRODUCT_SCOPE"
    assert "FPH_IMPLEMENTING_LAWS_DECREES_AND_ORDERS" in fph["research_priorities"]
    wrong_branch = qualify_legal_question(
        "Je suis agent territorial, quels sont mes droits ?",
        public_service="FPE",
    )
    assert wrong_branch["scope_status"] == "OUT_OF_SCOPE_FPT"


def test_aggression_by_service_user_is_qualified_as_workplace_incident():
    result = qualify_legal_question(
        "Je suis titulaire de la FPT. J'ai été agressé par un usager et mon chef refuse que je fasse un rapport."
    )
    assert result["topic"] == "WORKPLACE_INCIDENT_AND_AGENT_PROTECTION"
    assert result["agent_status"] == "TITULAIRE_EXPLICIT"
    assert result["public_service"] == "FPT"


def test_contextual_research_context_marks_short_followup_explicitly():
    context = build_contextual_research_context(
        "Et pour les contractuels ?",
        ["Je suis titulaire de la FPT. Quels sont mes droits aux IHTS ?"],
        ["Les règles applicables aux titulaires sont..."],
    )
    assert context.is_followup is True
    assert "\n" in context.question


def test_contextual_research_context_does_not_confuse_multiline_question_with_followup():
    question = "Je suis agent titulaire.\nQuels sont mes droits aux congés annuels ?"
    context = build_contextual_research_context(
        question,
        ["Je suis contractuel. Quelle est ma rémunération ?"],
        ["Pour votre rémunération, voici les règles..."],
    )
    assert context.question == "Je suis agent titulaire. Quels sont mes droits aux congés annuels ?"
    assert context.is_followup is False


def test_contextual_research_context_keeps_autonomous_leave_question_independent():
    context = build_contextual_research_context(
        "Et les congés annuels ?",
        ["Je suis titulaire. Quels sont mes droits aux IHTS ?"],
        ["Les règles relatives aux IHTS sont..."],
    )
    assert context.is_followup is False
    assert context.question == "Et les congés annuels ?"


def test_contextual_research_context_marks_answer_to_clarification_as_followup():
    context = build_contextual_research_context(
        "Oui, je suis titulaire.",
        ["Comment sont calculées mes heures supplémentaires ?"],
        ["Êtes-vous titulaire ou contractuel dans la fonction publique territoriale ?"],
    )
    assert context.is_followup is True
    assert "\n" in context.question
    assert "Question de clarification précédente :" in context.question


def test_population_mentioned_in_question_does_not_become_user_agent_status():
    contractual = qualify_legal_question("Les agents contractuels ont-ils droit à cette prime ?")
    titular = qualify_legal_question("Les agents titulaires peuvent-ils être licenciés ?")
    trainee = qualify_legal_question("Les stagiaires peuvent-ils poser ces congés ?")
    assert contractual["agent_status"] == "NOT_SPECIFIED"
    assert titular["agent_status"] == "NOT_SPECIFIED"
    assert trainee["agent_status"] == "NOT_SPECIFIED"


def test_status_requires_first_person_or_a_short_clarification_reply():
    assert qualify_legal_question("Je suis agent contractuel en CDD.")["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert qualify_legal_question("Et pour les contractuels ?")["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert qualify_legal_question("Contractuelle")["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert qualify_legal_question("Mon collègue est contractuel.")["agent_status"] == "NOT_SPECIFIED"


def test_standalone_question_starting_with_pour_les_is_not_a_followup():
    question = "Pour les agents contractuels, quel est le délai de préavis ?"
    context = build_contextual_research_context(
        question,
        ["Mon chef refuse de payer mes heures supplémentaires."],
    )
    assert context.is_followup is False
    assert context.question == question


def test_short_pour_les_contractuels_question_remains_a_followup():
    context = build_contextual_research_context(
        "Pour les contractuels ?",
        ["Mon chef refuse de payer mes heures supplémentaires."],
    )
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question


def test_short_pour_les_contractuels_reply_can_update_status_without_inheriting_topic_errors():
    assert qualify_legal_question("Pour les contractuels ?")["agent_status"] == "CONTRACTUEL_EXPLICIT"


def test_multi_topic_question_exposes_all_detected_topic_families():
    result = qualify_legal_question(
        "Mon chef refuse de payer mes heures supplémentaires et la mairie refuse mes congés annuels."
    )
    assert result["topic"] == "WORKING_TIME"
    assert "WORKING_TIME" in result["topics"]
    assert "LEAVE" in result["topics"]


def test_empty_qualification_question_does_not_raise():
    result = qualify_legal_question("")
    assert result["agent_status"] == "NOT_SPECIFIED"
    assert result["topic"] == "UNCLASSIFIED"


def test_negated_first_person_status_is_not_treated_as_confirmed_status():
    assert qualify_legal_question("Je ne suis pas contractuel.")["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question("Je ne suis plus fonctionnaire.")["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question("Je ne travaille pas comme stagiaire.")["agent_status"] == "NOT_SPECIFIED"


def test_positive_status_after_negation_is_still_detected_when_explicit():
    assert qualify_legal_question("Je ne suis pas contractuel, je suis titulaire.")["agent_status"] == "TITULAIRE_EXPLICIT"


def test_negated_feminine_and_plural_statuses_are_not_misclassified_as_positive():
    assert qualify_legal_question("Je ne suis pas contractuelle.")["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question("Je ne suis pas stagiaire.")["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question("Je ne suis pas titulaire.")["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question("Je ne suis pas fonctionnaire.")["agent_status"] == "NOT_SPECIFIED"


def test_explicit_positive_status_after_negated_status_is_kept():
    assert qualify_legal_question("Je ne suis pas contractuelle, je suis titulaire.")["agent_status"] == "TITULAIRE_EXPLICIT"



def test_et_pour_fph_is_a_versant_scope_change_not_a_new_topic():
    prior = "Comment sont rémunérées les heures supplémentaires dans la FPT ?"
    context = build_contextual_research_context("Et pour la FPH ?", [prior])
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question


def test_et_pour_a_new_legal_topic_does_not_inherit_unrelated_context():
    prior = "Je suis titulaire de la FPT. Quels sont mes droits aux IHTS ?"
    context = build_contextual_research_context(
        "Et pour les congés annuels ?",
        [prior],
        ["Les règles relatives aux IHTS sont..."],
    )
    assert context.is_followup is False
    assert context.question == "Et pour les congés annuels ?"


def test_et_pour_same_legal_topic_keeps_conversational_context():
    prior = "Je suis titulaire de la FPT. Quels sont mes droits aux IHTS ?"
    context = build_contextual_research_context(
        "Et pour les astreintes ?",
        [prior],
        ["Les règles relatives aux IHTS sont..."],
    )
    assert context.is_followup is True
    assert "IHTS" in context.question


def test_et_pour_new_remuneration_topic_does_not_inherit_working_time_context():
    context = build_contextual_research_context(
        "Et pour les primes ?",
        ["Je suis titulaire. Quels sont mes droits aux heures supplémentaires ?"],
    )
    assert context.is_followup is False


def test_et_pour_unknown_named_topic_does_not_inherit_unrelated_context():
    prior = "Je suis titulaire. Quels sont mes droits aux heures supplémentaires ?"
    question = "Et pour la disponibilité ?"
    context = build_contextual_research_context(question, [prior])
    assert context.is_followup is False
    assert context.question == question


def test_et_pour_contractual_population_remains_a_contextual_scope_change():
    prior = "Je suis titulaire. Quels sont mes droits aux heures supplémentaires ?"
    context = build_contextual_research_context("Et pour les contractuels ?", [prior])
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question




def test_substantive_new_topic_starting_with_je_suis_does_not_inherit_old_context():
    prior = "Mon chef refuse de payer mes heures supplémentaires."
    question = "Je suis en arrêt maladie depuis trois mois. Quels sont mes droits ?"
    context = build_contextual_research_context(
        question,
        [prior],
        ["Pour préciser votre situation, êtes-vous titulaire ou contractuel ?"],
    )
    assert context.is_followup is False
    assert context.question == question


def test_je_suis_in_availability_is_not_mistaken_for_a_status_clarification():
    prior = "Mon chef refuse de payer mes heures supplémentaires."
    question = "Je suis en disponibilité pour convenances personnelles. Quels sont mes droits ?"
    context = build_contextual_research_context(
        question,
        [prior],
        ["Êtes-vous titulaire ou contractuel ?"],
    )
    assert context.is_followup is False
    assert context.question == question


def test_explicit_status_clarification_still_inherits_previous_topic():
    context = build_contextual_research_context(
        "Je suis agent contractuel en CDD.",
        ["Mon chef refuse de payer mes heures supplémentaires."],
        ["Êtes-vous titulaire ou contractuel ?"],
    )
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question


def test_et_pour_discipline_is_a_new_topic_not_an_hours_followup():
    question = "Et pour la discipline ?"
    context = build_contextual_research_context(
        question,
        ["Comment sont rémunérées mes heures supplémentaires ?"],
    )
    assert context.is_followup is False
    assert context.question == question


def test_et_pour_fpe_keeps_the_previous_legal_issue_as_a_scope_change():
    context = build_contextual_research_context(
        "Et pour la FPE ?",
        ["Comment sont rémunérées mes heures supplémentaires dans la FPT ?"],
    )
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question


def test_et_pour_stagiaires_keeps_the_previous_legal_issue_as_a_population_change():
    context = build_contextual_research_context(
        "Et pour les stagiaires ?",
        ["Comment sont rémunérées mes heures supplémentaires ?"],
    )
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question


def test_clarification_status_reply_still_inherits_when_no_new_topic_is_named():
    context = build_contextual_research_context(
        "Je suis agent contractuel en CDD.",
        ["Mon chef refuse de payer mes heures supplémentaires."],
        ["Êtes-vous titulaire ou contractuel ?"],
    )
    assert context.is_followup is True
    assert "heures supplémentaires" in context.question

def test_explicit_first_person_versant_mismatch_is_flagged_without_inferring_from_profession():
    fpe = qualify_legal_question(
        "Je suis fonctionnaire de l'État et je souhaite connaître mes droits.",
        public_service="FPT",
    )
    fph = qualify_legal_question(
        "Je suis agent hospitalier et je souhaite connaître mes droits.",
        public_service="FPT",
    )
    explicit_public_hospital = qualify_legal_question(
        "Je travaille dans un établissement public de santé.",
        public_service="FPT",
    )
    ambiguous_profession = qualify_legal_question(
        "Je suis infirmière à l'hôpital. Quels sont mes droits ?",
        public_service="FPT",
    )

    assert fpe["explicit_self_versant_mismatch"] == "FPE"
    assert fph["explicit_self_versant_mismatch"] == "FPH"
    assert explicit_public_hospital["explicit_self_versant_mismatch"] == "FPH"
    assert ambiguous_profession["explicit_self_versant_mismatch"] is None


def test_comparative_or_third_party_branch_mention_does_not_create_self_mismatch():
    comparative = qualify_legal_question(
        "Quelles différences entre les droits des agents de l'État et des agents territoriaux ?",
        public_service="FPT",
    )
    third_party = qualify_legal_question(
        "Mon collègue est fonctionnaire de l'État. Quels textes s'appliquent à lui ?",
        public_service="FPT",
    )

    assert comparative["explicit_self_versant_mismatch"] is None
    assert third_party["explicit_self_versant_mismatch"] is None

def test_referential_followup_resolves_previous_assistant_point_without_using_it_as_question_text():
    previous_user = "Je suis titulaire dans une commune et mon employeur refuse mes heures supplémentaires."
    previous_assistant = (
        "La réponse distingue trois points. Le deuxième concerne les conditions de récupération "
        "des heures supplémentaires et les règles de décompte."
    )

    context = build_contextual_research_context(
        "Peux-tu détailler le deuxième point ?",
        prior_user_questions=[previous_user],
        prior_assistant_messages=[previous_assistant],
    )

    assert context.is_followup is True
    assert "heures supplémentaires" in context.question
    assert context.assistant_context == previous_assistant


def test_referential_followup_does_not_inherit_an_unrelated_previous_answer():
    previous_user = "Mon employeur refuse mes heures supplémentaires."
    previous_assistant = "La réponse porte sur le temps de travail et sa compensation."

    context = build_contextual_research_context(
        "Peux-tu préciser les congés annuels ?",
        prior_user_questions=[previous_user],
        prior_assistant_messages=[previous_assistant],
    )

    assert context.is_followup is False
    assert context.assistant_context is None


@pytest.mark.parametrize("question", [
    "Je viens d'être titularisé.",
    "Je viens d'être titularisée.",
    "J'ai été titularisé récemment.",
    "Je suis titularisé depuis hier.",
])
def test_recent_titularization_is_recognized_as_explicit_titular_status(question):
    result = qualify_legal_question(question)
    assert result["agent_status"] == "TITULAIRE_EXPLICIT"


def test_negated_titularization_is_not_recognized_as_current_titular_status():
    assert qualify_legal_question("Je ne suis pas titularisé.")["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question("Je ne suis plus titularisée.")["agent_status"] == "NOT_SPECIFIED"


def test_profession_or_workplace_does_not_infer_agent_status_or_public_service():
    cases = [
        "Je suis ATSEM. Quels sont mes droits ?",
        "Je suis infirmière à l'hôpital. Quels sont mes droits ?",
        "Je suis professeur dans un lycée. Quels sont mes droits ?",
    ]
    for question in cases:
        result = qualify_legal_question(question, public_service="FPT")
        assert result["agent_status"] == "NOT_SPECIFIED", question
        assert result["explicit_self_versant_mismatch"] is None, question
        assert result["public_service"] == "FPT", question


def test_explicit_recent_titularization_overrides_profession_only_ambiguity():
    result = qualify_legal_question(
        "Je suis ATSEM et je viens d'être titularisée.",
        public_service="FPT",
    )
    assert result["agent_status"] == "TITULAIRE_EXPLICIT"


def test_recent_titularization_is_preserved_in_contextual_followup():
    context = build_contextual_research_context(
        "Peux-tu détailler le deuxième point ?",
        ["Je viens d'être titularisé. Quels sont mes droits aux congés annuels ?"],
        ["Le deuxième point concerne le calcul des droits. Voici les règles."],
    )
    assert context.is_followup is True
    assert "titularisé" in context.question


def test_refused_part_time_is_not_misclassified_as_a_leave_followup():
    from app.legal_qualification import (
        build_contextual_research_context,
        qualify_legal_question,
    )

    question = "Et si on me refuse mon temps partiel ?"
    context = build_contextual_research_context(
        question,
        ["Combien de jours de congé annuel ai-je ?", "Et pour les contractuels ?"],
    )

    assert context.is_followup is False
    assert context.question == question
    qualification = qualify_legal_question(context.question)
    assert qualification["topic"] == "WORKING_TIME"


def test_long_followup_keeps_the_current_message_and_prior_case_referent():
    from app.legal_qualification import build_contextual_research_context

    current = (
        "Dans cette situation, mon responsable vient de m'adresser un courrier "
        "qui reprend les faits déjà évoqués et ajoute une nouvelle décision. "
        "Je souhaite comprendre si cette décision change l'analyse, quelles garanties "
        "procédurales doivent être respectées et quelles pièces peuvent être utiles. "
        + "Je précise les circonstances complémentaires. " * 5
    )
    prior = "Je suis titulaire dans une commune et ma collectivité refuse de payer mes heures supplémentaires."
    context = build_contextual_research_context(
        current, [prior], ["La réponse précédente distinguait le régime des IHTS."]
    )
    assert context.is_followup is True
    assert current.strip() in context.question
    assert prior in context.question
    assert context.assistant_context == "La réponse précédente distinguait le régime des IHTS."


def test_long_standalone_question_is_not_attached_to_previous_case():
    from app.legal_qualification import build_contextual_research_context

    current = "Je souhaite connaître les règles relatives aux congés annuels. " * 6
    context = build_contextual_research_context(
        current,
        ["Je suis titulaire et mon employeur refuse mes heures supplémentaires."],
        ["La réponse précédente concernait les IHTS."],
    )
    assert context.is_followup is False
    assert context.question == current.strip()
    assert context.assistant_context is None


def test_structured_case_context_inherits_only_explicit_user_facts_on_followup():
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {
            "role": "user",
            "content": "Je suis agent contractuel en CDD et je travaille à temps partiel.",
            "metadata": {
                "employer": "VILLE_SAINT_ETIENNE",
                "facts_start_date": "2024-02-01",
                "facts_end_date": None,
                "situation_ongoing": True,
            },
        },
        {"role": "assistant", "content": "Votre contrat et votre temps de travail sont à préciser."},
    ]
    state = build_legal_conversation_state(
        "Et dans ce cas, quels sont mes recours ?",
        history,
        is_followup=True,
        current_turn_metadata={"employer": "NATIONAL"},
    )
    assert state["continuity"] == "FOLLOW_UP"
    assert state["agent_status_declare"] == "Je suis agent contractuel"
    assert state["type_contrat_declare"] == "CDD"
    assert state["temps_travail_declare"] == "je travaille à temps partiel"
    assert state["employeur_selectionne"] == "VILLE_SAINT_ETIENNE"
    assert state["periode_faits_declaree"] == {
        "date_exacte": None,
        "debut": "2024-02-01",
        "fin": None,
        "situation_en_cours": True,
        "origine": "déclaration utilisateur dans cette conversation",
    }


def test_structured_case_context_does_not_inherit_personal_facts_to_new_topic():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Comment fonctionne le compte épargne-temps ?",
        [{
            "role": "user",
            "content": "Je suis agent contractuel en CDD.",
            "metadata": {"employer": "VILLE_SAINT_ETIENNE", "facts_start_date": "2024-02-01"},
        }],
        is_followup=False,
        current_turn_metadata={"employer": "NATIONAL"},
    )
    assert state["continuity"] == "NEW_TOPIC"
    assert state["agent_status_declare"] is None
    assert state["employeur_selectionne"] is None
    assert state["periode_faits_declaree"] is None


def test_structured_case_context_never_promotes_assistant_claims_to_user_facts():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Et dans ce cas ?",
        [
            {"role": "user", "content": "Mon employeur refuse ma demande."},
            {"role": "assistant", "content": "Vous êtes probablement contractuel et à temps partiel."},
        ],
        is_followup=True,
    )
    assert state["agent_status_declare"] is None
    assert state["temps_travail_declare"] is None
    assert state["facts_origin"] == "USER_DECLARATIONS_ONLY"


def test_explicit_user_correction_supersedes_older_status_and_working_time():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Je ne suis plus contractuel et je ne suis plus à temps partiel.",
        [{
            "role": "user",
            "content": "Je suis agent contractuel en CDD et je travaille à temps partiel.",
        }],
        is_followup=True,
    )
    assert state["agent_status_declare"] == "Je ne suis plus contractuel"
    assert state["temps_travail_declare"] == "je ne suis plus à temps partiel"
    assert state["type_contrat_declare"] == "NON_CONTRACTUEL"


def test_long_reference_to_previous_assistant_point_retains_its_case_context():
    from app.legal_qualification import build_contextual_research_context

    current = (
        "Peux-tu détailler le deuxième point de ta réponse, notamment les conditions "
        "qui doivent être réunies, les pièces permettant de les vérifier et les "
        "conséquences si mon employeur n'a pas respecté cette procédure ? "
        + "Je souhaite comprendre les implications concrètes. " * 5
    )
    prior = "Je suis titulaire et ma collectivité refuse de reconnaître mes heures supplémentaires."
    context = build_contextual_research_context(
        current,
        [prior],
        ["Le deuxième point portait sur la preuve des heures effectuées."],
    )
    assert context.is_followup is True
    assert current.strip() in context.question
    assert prior in context.question
    assert context.assistant_context == "Le deuxième point portait sur la preuve des heures effectuées."


def test_case_context_does_not_inherit_facts_from_an_older_independent_topic():
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {"role": "user", "content": "Je suis agent contractuel en CDD et mon employeur refuse mes heures supplémentaires.",
         "metadata": {"employer": "VILLE_SAINT_ETIENNE", "facts_start_date": "2023-01-01"}},
        {"role": "assistant", "content": "Les règles des heures supplémentaires doivent être vérifiées."},
        {"role": "user", "content": "Comment fonctionne le compte épargne-temps ?",
         "metadata": {"employer": "NATIONAL"}},
        {"role": "assistant", "content": "Êtes-vous titulaire ou contractuel ?"},
    ]
    state = build_legal_conversation_state(
        "Contractuel",
        history,
        is_followup=True,
        current_turn_metadata={"employer": "NATIONAL"},
    )
    assert state["agent_status_declare"].startswith("Contractuel")
    assert "clarification précédente" in state["agent_status_declare"]
    assert state["type_contrat_declare"] is None
    assert state["employeur_selectionne"] is None
    assert state["periode_faits_declaree"] is None
    assert state["messages_utilisateur_pertinents"] == [
        "Comment fonctionne le compte épargne-temps ?"
    ]


def test_short_clarification_reply_becomes_a_structured_user_declaration():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Contractuel",
        [
            {"role": "user", "content": "Comment sont rémunérées mes heures supplémentaires ?"},
            {"role": "assistant", "content": "Quel est votre statut : titulaire ou contractuel ?"},
        ],
        is_followup=True,
    )
    assert state["agent_status_declare"].startswith("Contractuel")
    assert "clarification précédente" in state["agent_status_declare"]
    assert state["question_clarification_precedente"] == "Quel est votre statut : titulaire ou contractuel ?"


def test_status_correction_after_assistant_clarification_keeps_case_continuity():
    from app.legal_qualification import build_contextual_research_context, build_legal_conversation_state

    history = [
        {"role": "user", "content": "Mon employeur refuse mes heures supplémentaires."},
        {"role": "assistant", "content": "Quel est votre statut : titulaire ou contractuel ?"},
    ]
    question = "Je ne suis plus contractuel."
    context = build_contextual_research_context(
        question,
        [history[0]["content"]],
        [history[1]["content"]],
    )
    assert context.is_followup is True
    state = build_legal_conversation_state(
        question, history, is_followup=context.is_followup,
    )
    assert state["agent_status_declare"] == "Je ne suis plus contractuel"


def test_structured_case_context_includes_current_turn_facts_for_a_new_topic():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Je suis agent titulaire et je travaille à temps partiel. Mon employeur refuse ma demande.",
        [{"role": "user", "content": "Je suis agent contractuel en CDD."}],
        is_followup=False,
        current_turn_metadata={
            "employer": "VILLE_SAINT_ETIENNE",
            "facts_start_date": "2025-03-01",
            "situation_ongoing": True,
        },
    )
    assert state["continuity"] == "NEW_TOPIC"
    assert state["agent_status_declare"] == "Je suis agent titulaire"
    assert state["temps_travail_declare"] == "je travaille à temps partiel"
    assert state["type_contrat_declare"] is None
    assert state["employeur_selectionne"] == "VILLE_SAINT_ETIENNE"
    assert state["periode_faits_declaree"]["debut"] == "2025-03-01"
    assert state["messages_utilisateur_pertinents"] == []



def test_negative_status_correction_is_not_overridden_by_inherited_positive_status():
    from app.legal_qualification import build_contextual_research_context

    prior_question = "Je suis agent contractuel en CDD. Mon employeur refuse mes heures supplémentaires."
    previous_assistant = "Quel est votre statut actuel : êtes-vous toujours contractuel ?"
    current = "Je ne suis plus contractuel."

    context = build_contextual_research_context(
        current,
        [prior_question],
        [previous_assistant],
    )
    qualification = qualify_legal_question(context.question)

    assert context.is_followup is True
    assert "Contexte de statut déclaré précédemment" not in context.question
    assert qualification["agent_status"] == "NOT_SPECIFIED"
def test_hypothetical_status_in_a_followup_is_not_an_asserted_personal_fact():
    from app.legal_qualification import build_legal_conversation_state, qualify_legal_question

    question = "Et si je suis contractuel ?"
    assert qualify_legal_question(question)["agent_status"] == "NOT_SPECIFIED"
    assert qualify_legal_question(question)["hypothetical_agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert build_legal_conversation_state(question)["agent_status_declare"] is None


@pytest.mark.parametrize(("question", "expected"), [
    ("Je suis en cat. B et je travaille dans une mairie.", {"categorie": "B", "type_employeur_declare": "mairie"}),
    ("Je relève de catégorie C.", {"categorie": "C"}),
    ("Si je suis en cat. B, la règle change ?", {}),
    ("Mon collègue est en catégorie A et travaille à la mairie.", {}),
])
def test_agent_entities_require_an_explicit_declaration(question, expected):
    assert qualify_legal_question(question)["entites_agent_declarees"] == expected


@pytest.mark.parametrize(("question", "unrelated_topic"), [
    ("Mon employeur peut-il supprimer mon poste ?", "REMUNERATION"),
    ("Quelle est la procédure de suspension de fonctions ?", "RETIREMENT"),
    ("Quelles sont les règles de réimposition ?", "REMUNERATION"),
])
def test_nlu_does_not_confuse_substrings_with_legal_topics(question, unrelated_topic):
    from app.legal_qualification import _matched_question_topics

    assert unrelated_topic not in qualify_legal_question(question)["topics"]
    assert unrelated_topic not in _matched_question_topics(question)


@pytest.mark.parametrize(("question", "topic"), [
    ("Mes primes sont-elles maintenues ?", "REMUNERATION"),
    ("Quelles sont les conditions de liquidation des pensions ?", "RETIREMENT"),
    ("Mon employeur peut-il supprimer ma N.B.I. ?", "REMUNERATION"),
    ("Mes heures sup. ne sont pas payées.", "WORKING_TIME"),
    ("Quels sont mes droits syndicaux ?", "UNION_RIGHTS"),
])
def test_nlu_preserves_complete_terms_and_common_variations(question, topic):
    from app.legal_qualification import _matched_question_topics

    assert topic in qualify_legal_question(question)["topics"]
    assert topic in _matched_question_topics(question)


@pytest.mark.parametrize(("question", "expected"), [
    ("Ont-ils le droit de me rétrograder ?", "DROIT_OU_OBLIGATION"),
    ("La mairie a-t-elle le droit de modifier mes horaires ?", "DROIT_OU_OBLIGATION"),
    ("Est-ce autorisé de refuser cette demande ?", "DROIT_OU_OBLIGATION"),
    ("Quelles conditions faut-il remplir pour obtenir la NBI ?", "DROIT_OU_OBLIGATION"),
    ("Comment me défendre face à cette décision ?", "RECOURS"),
    ("Que puis-je faire contre cette sanction ?", "RECOURS"),
    ("Comment faire annuler cette décision ?", "RECOURS"),
    ("Quelles formalités dois-je accomplir ?", "DEMARCHE"),
    ("Comment en bénéficier ?", "DEMARCHE"),
    ("Puis-je récupérer mes heures supplémentaires ?", "DROIT_OU_OBLIGATION"),
    ("Combien de temps puis-je reporter mes congés ?", "DELAI"),
])
def test_nlu_natural_legal_intent_preserves_existing_facets(question, expected):
    qualification = qualify_legal_question(question)
    assert expected in qualification["aspects_demandes"]
    assert qualification["agent_status"] == "NOT_SPECIFIED"


def test_nlu_combines_independent_legality_and_defense_intents():
    question = "Ma collectivité a-t-elle le droit de me sanctionner ? Comment me défendre ?"
    facets = qualify_legal_question(question)["aspects_demandes"]
    assert {"DROIT_OU_OBLIGATION", "RECOURS"} <= set(facets)


def test_nlu_intent_does_not_inherit_prior_question_as_current_request():
    question = "Que signifie la NBI ?\nContexte : Comment me défendre face à une sanction ?"
    facets = qualify_legal_question(question)["aspects_demandes"]
    assert "DEFINITION" in facets
    assert "RECOURS" not in facets


@pytest.mark.parametrize(("question", "expected"), [
    ("C’est quoi la NBI QPV ?\nComment l’obtenir ?", {"DEFINITION", "DEMARCHE"}),
    ("Je prépare la réunion du CST.\nQuels délais s’appliquent ?\nÀ qui écrire ?", {"DELAI", "DEMARCHE"}),
    ("Un collègue a reçu une sanction.\nComment nous défendre ?\nQuels justificatifs garder ?", {"RECOURS", "PREUVE"}),
    ("L’agent veut contester son entretien professionnel.\nSous combien de jours ?", {"RECOURS", "DELAI"}),
    ("Je prépare une CCP.\nComment demander les pièces ?", {"DEMARCHE"}),
    ("Je siège en formation spécialisée.\nComment signaler le risque ?", {"DEMARCHE"}),
])
def test_nlu_retains_facets_across_lines_of_the_actual_user_turn(question, expected):
    qualification = qualify_legal_question(question, current_turn=question)
    assert set(qualification["aspects_demandes"]) == expected
    assert qualification["agent_status"] == "NOT_SPECIFIED"
    assert qualification["public_service"] == "FPT"


def test_multiline_current_turn_does_not_inherit_facets_from_prior_question():
    current = "Et pour les contractuels ?\nSous combien de jours ?"
    resolved = build_contextual_research_context(
        current, ["Comment me défendre et quels justificatifs garder après une sanction disciplinaire ?"],
    )
    assert resolved.is_followup
    assert "justificatifs" in resolved.question
    qualification = qualify_legal_question(resolved.question, current_turn=current)
    assert qualification["aspects_demandes"] == ["DELAI"]
    assert "DISCIPLINE" in qualification["topics"]
    assert qualification["agent_status"] == "NOT_SPECIFIED"


def test_multiline_current_turn_excludes_labeled_background_and_quotes():
    question = (
        "Que signifie la NBI ?\nComment l’obtenir ?\n"
        "> Comment faire appel ?\n"
        "Contexte : Quels justificatifs dois-je garder ?\nQuel délai ?"
    )
    facets = qualify_legal_question(question, current_turn=question)["aspects_demandes"]
    assert facets == ["DEFINITION", "DEMARCHE"]


def test_multiline_current_turn_can_resume_after_background():
    question = "Contexte : Quels justificatifs dois-je garder ?\nQuestion : Que signifie la NBI ?\nComment l’obtenir ?"
    assert qualify_legal_question(question, current_turn=question)["aspects_demandes"] == [
        "DEFINITION", "DEMARCHE",
    ]


@pytest.mark.parametrize("proclamation", [
    "Les résultats du CST ont été proclamés le 10 décembre 2026.",
    "Les résultats du CST ont été proclamés.",
])
def test_union_election_challenge_keeps_all_explicit_aspects(proclamation):
    question = (
        f"{proclamation} Notre liste relève un écart entre les chiffres annoncés et le procès-verbal. "
        "Comment contester la validité des opérations ?\n"
        "Quel est le délai et à qui adresser la contestation ?\n"
        "Quelles pièces devrions-nous réunir ?"
    )
    result = qualify_legal_question(question, current_turn=question)
    assert set(result["aspects_demandes"]) == {"DELAI", "PREUVE", "DEMARCHE", "RECOURS"}
    assert "UNION_RIGHTS" in result["topics"]


def test_nlu_does_not_turn_a_reference_to_case_documents_into_a_request_for_evidence():
    question = "Les pièces du dossier ont été envoyées. Comment contester la sanction ?"
    result = qualify_legal_question(question, current_turn=question)
    assert result["aspects_demandes"] == ["RECOURS"]


@pytest.mark.parametrize("status", ["contractuel", "stagiaire", "titulaire"])
def test_third_party_occupational_status_is_not_personal(status):
    from app.legal_qualification import build_legal_conversation_state, build_contextual_research_context

    question = f"Mon collègue travaille en tant que {status}. Quels sont ses droits ?"
    assert qualify_legal_question(question)["agent_status"] == "NOT_SPECIFIED"
    assert build_legal_conversation_state(question)["agent_status_declare"] is None
    context = build_contextual_research_context("Et dans ce cas ?", [question])
    assert "Contexte de statut déclaré précédemment" not in context.question


@pytest.mark.parametrize(("status", "expected"), [
    ("contractuel", "CONTRACTUEL_EXPLICIT"),
    ("stagiaire", "STAGIAIRE_EXPLICIT"),
    ("titulaire", "TITULAIRE_EXPLICIT"),
])
def test_first_person_occupational_status_remains_available(status, expected):
    from app.legal_qualification import build_legal_conversation_state

    question = f"Je travaille en tant que {status}. Quels sont mes droits ?"
    assert qualify_legal_question(question)["agent_status"] == expected
    assert build_legal_conversation_state(question)["agent_status_declare"] is not None
    assert qualify_legal_question(f"En tant que {status}, puis-je contester cette décision ?")["agent_status"] == expected


def test_short_status_clarification_overrides_stale_contract():
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {"role": "user", "content": "Je suis agent contractuel en CDD. Mon employeur refuse mes heures supplémentaires."},
        {"role": "assistant", "content": "Quel est votre statut actuel : titulaire ou contractuel ?"},
    ]
    state = build_legal_conversation_state("Titulaire", history, is_followup=True)
    assert state["agent_status_declare"].startswith("Titulaire")
    assert state["type_contrat_declare"] is None
    assert state["facts_origin"] == "USER_DECLARATIONS_ONLY"


def test_short_contract_and_working_time_clarifications_override_old_values():
    from app.legal_qualification import build_legal_conversation_state

    earlier = {"role": "user", "content": "Je suis agent contractuel en CDD et je travaille à temps partiel."}
    contract = build_legal_conversation_state(
        "CDI", [earlier, {"role": "assistant", "content": "Votre contrat actuel est-il un CDD ou un CDI ?"}],
        is_followup=True,
    )
    assert contract["type_contrat_declare"] == "CDI"
    working_time = build_legal_conversation_state(
        "À temps complet", [earlier, {"role": "assistant", "content": "Êtes-vous à temps partiel ou à temps complet ?"}],
        is_followup=True,
    )
    assert working_time["temps_travail_declare"] == "À temps complet"


def test_short_unrelated_reply_does_not_override_an_earlier_status():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Titulaire",
        [
            {"role": "user", "content": "Je suis agent contractuel en CDD."},
            {"role": "assistant", "content": "À quelle date avez-vous reçu le courrier ?"},
        ],
        is_followup=True,
    )
    assert state["agent_status_declare"] == "Je suis agent contractuel"
    assert state["type_contrat_declare"] == "CDD"


@pytest.mark.parametrize(("reply", "clarification", "field", "expected"), [
    ("Titulaire", "Quel est votre statut : titulaire ou contractuel ?", "agent_status_declare",
     "Titulaire (réponse explicite à la clarification précédente)"),
    ("CDI", "Votre contrat actuel est-il un CDD ou un CDI ?", "type_contrat_declare", "CDI"),
    ("À temps complet", "Êtes-vous à temps partiel ou à temps complet ?", "temps_travail_declare",
     "À temps complet"),
    ("Titulaire.", "Quel est votre statut : titulaire ou contractuel ?", "agent_status_declare",
     "Titulaire (réponse explicite à la clarification précédente)"),
    ("CDI.", "Votre contrat actuel est-il un CDD ou un CDI ?", "type_contrat_declare", "CDI"),
    ("Temps complet", "Êtes-vous à temps partiel ou à temps complet ?", "temps_travail_declare",
     "Temps complet"),
    ("Temps non complet.", "Êtes-vous à temps complet ou à temps non complet ?", "temps_travail_declare",
     "Temps non complet"),
])
def test_short_case_corrections_persist_across_later_followups(reply, clarification, field, expected):
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {"role": "user", "content": "Je suis agent contractuel en CDD et je travaille à temps partiel. Mon employeur refuse mes heures supplémentaires."},
        {"role": "assistant", "content": clarification},
        {"role": "user", "content": reply},
        {"role": "assistant", "content": "Merci pour cette précision."},
        {"role": "user", "content": "Et dans mon cas ?"},
        {"role": "assistant", "content": "Il faut examiner les pièces."},
    ]
    state = build_legal_conversation_state("Et pour les recours ?", history, is_followup=True)
    assert state[field] == expected
    if reply.rstrip(".!") == "Titulaire":
        assert state["type_contrat_declare"] is None
    if reply.rstrip(".!") == "CDI":
        assert state["agent_status_declare"] == "Je suis agent contractuel"
    assert reply in state["messages_utilisateur_pertinents"]
    new_topic = build_legal_conversation_state("Que signifie la NBI ?", history, is_followup=False)
    assert new_topic[field] is None


def test_historical_short_status_requires_adjacent_matching_question():
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {"role": "user", "content": "Je suis agent contractuel en CDD."},
        {"role": "assistant", "content": "À quelle date avez-vous reçu le courrier ?"},
        {"role": "user", "content": "Titulaire"},
        {"role": "assistant", "content": "Précisons les faits."},
    ]
    state = build_legal_conversation_state("Et dans mon cas ?", history, is_followup=True)
    assert state["agent_status_declare"] == "Je suis agent contractuel"
    assert state["type_contrat_declare"] == "CDD"


def test_explicit_positive_status_correction_does_not_retain_old_contract():
    from app.legal_qualification import build_legal_conversation_state

    history = [{"role": "user", "content": "Je suis agent contractuel en CDD."},
               {"role": "assistant", "content": "Quel est votre statut actuel ?"}]
    state = build_legal_conversation_state("En réalité, je suis titulaire.", history, is_followup=True)
    assert state["agent_status_declare"].lower() == "je suis titulaire"
    assert state["type_contrat_declare"] is None


@pytest.mark.parametrize(("reply", "clarification", "field", "expected"), [
    ("Titulaire", "Quel est votre statut : titulaire ou contractuel ?", "agent_status", "TITULAIRE_EXPLICIT"),
    ("À temps complet", "Êtes-vous à temps partiel ou à temps complet ?", "agent_working_time_status", "FULL_TIME_EXPLICIT"),
])
def test_qualification_uses_corrected_case_state_over_legacy_context(reply, clarification, field, expected):
    from app.legal_qualification import build_legal_conversation_state

    original = "Je suis agent contractuel en CDD et je travaille à temps partiel. Mon employeur refuse mes heures supplémentaires."
    history = [
        {"role": "user", "content": original},
        {"role": "assistant", "content": clarification},
        {"role": "user", "content": reply},
        {"role": "assistant", "content": "Merci pour cette précision."},
    ]
    current = "Et dans mon cas ?"
    resolved = build_contextual_research_context(current, [original, reply])
    assert resolved.is_followup
    state = build_legal_conversation_state(current, history, is_followup=True)
    result = qualify_legal_question(resolved.question, current_turn=current, conversation_state=state)
    assert result[field] == expected


def test_corrected_case_state_does_not_override_hypothetical_or_population_question():
    from app.legal_qualification import build_legal_conversation_state

    state = build_legal_conversation_state(
        "Titulaire", [{"role": "assistant", "content": "Quel est votre statut ?"}],
        is_followup=True,
    )
    for current in ("Et pour les contractuels ?", "Et si je suis contractuel ?"):
        result = qualify_legal_question(current, current_turn=current, conversation_state=state)
        if current.startswith("Et si"):
            assert result["agent_status"] == "NOT_SPECIFIED"
            assert result["hypothetical_agent_status"] == "CONTRACTUEL_EXPLICIT"
        else:
            assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"


@pytest.mark.parametrize("reply", ["CDI", "CDI."])
def test_bare_contract_reply_routes_to_previous_clarification(reply):
    from app.legal_qualification import build_legal_conversation_state

    original = "Je suis agent contractuel en CDD. Puis-je contester le refus de renouvellement ?"
    clarification = "Votre contrat actuel est-il un CDD ou un CDI ?"
    resolved = build_contextual_research_context(reply, [original], [clarification])
    assert resolved.is_followup
    history = [{"role": "user", "content": original},
               {"role": "assistant", "content": clarification}]
    state = build_legal_conversation_state(reply, history, is_followup=resolved.is_followup)
    assert state["type_contrat_declare"] == "CDI"
    assert state["agent_status_declare"] == "Je suis agent contractuel"


@pytest.mark.parametrize("correction", [
    "Je viens d'être titularisé.",
    "J'ai été titularisée récemment.",
    "Je suis titularisé depuis hier.",
])
def test_titularisation_clears_obsolete_contract_in_case_state(correction):
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {"role": "user", "content": "Je suis agent contractuel en CDD."},
        {"role": "assistant", "content": "Quel est votre statut actuel ?"},
    ]
    state = build_legal_conversation_state(correction, history, is_followup=True)
    assert state["type_contrat_declare"] is None
    assert "titularisé" in state["agent_status_declare"].lower()
    result = qualify_legal_question(correction, current_turn=correction, conversation_state=state)
    assert result["agent_status"] == "TITULAIRE_EXPLICIT"


@pytest.mark.parametrize(("correction", "expected"), [
    ("Mon poste est à temps complet.", "FULL_TIME_EXPLICIT"),
    ("Je travaille à temps plein.", "FULL_TIME_EXPLICIT"),
    ("Mon emploi est à temps non complet.", "NON_COMPLETE_EXPLICIT"),
])
def test_explicit_post_duration_correction_persists(correction, expected):
    from app.legal_qualification import build_legal_conversation_state

    history = [
        {"role": "user", "content": "Je suis agent contractuel et je travaille à temps partiel."},
        {"role": "assistant", "content": "Quelle est la durée de votre poste ?"},
    ]
    state = build_legal_conversation_state(correction, history, is_followup=True)
    assert state["temps_travail_declare"] != "je travaille à temps partiel"
    result = qualify_legal_question(
        "Et dans mon cas ?", current_turn="Et dans mon cas ?", conversation_state=state,
    )
    assert result["agent_working_time_status"] == expected


@pytest.mark.parametrize("question", [
    "Aide-moi à préparer ma défense après cette sanction.",
    "Rédige un argumentaire pour défendre cet agent.",
    "Quels arguments puis-je opposer à la mairie ?",
    "Comment répondre aux griefs ?",
    "Nous devons construire notre défense.",
])
def test_explicit_defense_preparation_enables_contradictory_guidance(question):
    from app.legal_playbooks import defense_strategy_guidance

    result = qualify_legal_question(question, current_turn=question)
    assert "RECOURS" in result["aspects_demandes"]
    assert defense_strategy_guidance(result, planning=True)
    assert defense_strategy_guidance(result)
    assert result["agent_status"] == "NOT_SPECIFIED"


def test_definition_of_defense_rights_is_not_a_defense_preparation_request():
    question = "Que signifie le droit de la défense ?"
    result = qualify_legal_question(question, current_turn=question)
    assert "DEFINITION" in result["aspects_demandes"]
    assert "RECOURS" not in result["aspects_demandes"]


def test_quoted_defense_request_is_not_the_current_request():
    question = "Que signifie la NBI ?\n> Rédige un argumentaire pour défendre cet agent."
    result = qualify_legal_question(question, current_turn=question)
    assert "RECOURS" not in result["aspects_demandes"]


def test_generic_action_requests_are_not_automatically_classified_as_legal_remedies():
    from app.legal_qualification import qualify_legal_question

    for question in (
        "Ma collectivité refuse cet accident de travail, que faire ?",
        "Mon chef a refusé ma demande. Que puis-je faire maintenant ?",
        "Que dois-je faire dans ce cas ?",
    ):
        result = qualify_legal_question(question, current_turn=question)
        assert "DEMARCHE" in result["aspects_demandes"]
        assert "RECOURS" not in result["aspects_demandes"]
    result = qualify_legal_question("C'est quoi un accident de service ?")
    assert result["aspects_demandes"] == ["DEFINITION"]


def test_conversational_pronoun_reuses_only_current_topic_and_intervening_user_precision():
    prior = [
        "Comment fonctionne le compte épargne-temps ?",
        "Mon supérieur a refusé ma demande de télétravail.",
        "Je précise que le refus m’a été annoncé oralement.",
    ]
    reply = "Peut-il me demander de déposer une nouvelle demande ?"
    context = build_contextual_research_context(
        reply, prior, ["Il aurait reçu un courrier signé."], conversational=True,
    )
    assert context.is_followup
    assert context.question.startswith(reply)
    assert prior[1] in context.question and prior[2] in context.question
    assert prior[0] not in context.question
    assert "courrier signé" not in context.question
    assert not build_contextual_research_context(reply, prior).is_followup


def test_conversational_reference_does_not_inherit_disjoint_legal_topics():
    context = build_contextual_research_context(
        "Peut-il me refuser le télétravail ?", ["Comment contester un refus de protection fonctionnelle ?"],
        conversational=True,
    )
    assert not context.is_followup


@pytest.mark.parametrize("request_clause", [
    "J’aimerais savoir si la mairie peut refuser mon congé syndical",
    "Je voudrais savoir si cette mesure concerne aussi ma collègue contractuelle",
    "Pourriez-vous m'aider à lire le rapport",  # An unsupported prompt is not a legal axis by itself.
    "Pouvez-vous me préciser le délai applicable à cette décision",
])
def test_indirect_questions_follow_the_current_user_without_rewriting_facts(request_clause):
    from app.legal_qualification import question_request_clauses

    question = f"Je n'ai pas reçu la décision.\n> Pouvez-vous me dire qui a signé le rapport ?\n{request_clause}"
    expected = [] if "m'aider" in request_clause else [request_clause + "?"]
    assert question_request_clauses(question) == expected


def test_indirect_multineed_request_keeps_negation_and_requester_status():
    from app.legal_qualification import question_request_clauses

    question = ("Je suis contractuelle. Mon collègue titulaire a reçu la lettre. "
                "J’aimerais savoir si, puisque je ne l’ai pas reçue, je peux contester la décision "
                "et quel délai s'applique")
    assert question_request_clauses(question) == [
        "J’aimerais savoir si, puisque je ne l’ai pas reçue, je peux contester la décision?",
        "quel délai s'applique?",
    ]
    result = qualify_legal_question(question, current_turn=question, request_grounded=True)
    assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert {"RECOURS", "DELAI"}.issubset(result["aspects_demandes"])
