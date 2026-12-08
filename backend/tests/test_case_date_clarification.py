from app.orchestrator import _analysis_mode, classify_question_intent, question_needs_case_date


def test_general_information_is_classified_without_a_personal_case():
    assert question_needs_case_date("Quels sont mes droits aux congés annuels ?") is False
    assert question_needs_case_date("Comment fonctionne le télétravail dans la FPT ?") is False


def test_concrete_personal_dispute_is_classified_as_personal_case():
    assert question_needs_case_date("On ne me paie pas mes heures supplémentaires.") is True
    assert question_needs_case_date("J'ai été sanctionné par ma collectivité.") is True
    assert question_needs_case_date("Dans mon cas, puis-je contester cette décision ?") is True


def test_general_question_about_employer_powers_is_not_automatically_case_specific():
    assert question_needs_case_date("Mon employeur peut-il refuser le télétravail ?") is False

def test_personal_nonpayment_dispute_is_classified_as_personal_case():
    assert question_needs_case_date("Mon employeur refuse de me payer mes heures supplémentaires.") is True
    assert question_needs_case_date("Je n'ai pas été payé depuis le mois dernier.") is True


def test_personal_decision_wording_is_classified_as_personal_case():
    assert question_needs_case_date("Mon congé maladie a été refusé par la collectivité.") is True
    assert question_needs_case_date("Ma demande de télétravail a été rejetée.") is True
    assert question_needs_case_date("J'ai reçu une décision de refus de ma rémunération.") is True


def test_hypothetical_or_general_refusal_questions_do_not_request_facts_date():
    assert question_needs_case_date("Un employeur peut-il refuser un congé maladie ?") is False
    assert question_needs_case_date("Dans quels cas une demande de télétravail peut-elle être rejetée ?") is False


def test_intent_classifier_distinguishes_personal_events_from_general_rules():
    assert classify_question_intent("Mon employeur peut-il refuser le télétravail ?") == "GENERAL_INFORMATION"
    assert classify_question_intent("Un employeur peut-il refuser un congé maladie ?") == "GENERAL_INFORMATION"
    assert classify_question_intent("Ma demande de télétravail a été rejetée.") == "PERSONAL_CASE"
    assert classify_question_intent("Mon congé maladie a été refusé par la collectivité.") == "PERSONAL_CASE"


def test_union_representative_can_describe_a_member_case_in_third_person():
    assert classify_question_intent("Un agent a eu un problème hier avec le refus de son congé.") == "PERSONAL_CASE"
    assert classify_question_intent("Un agent a reçu une sanction disciplinaire.") == "PERSONAL_CASE"


def test_general_first_person_rights_question_remains_general():
    assert question_needs_case_date("Ai-je droit aux congés annuels quand je suis contractuel ?") is False
    assert question_needs_case_date("Quels sont mes droits si mon employeur refuse le télétravail ?") is False

def test_staffing_and_titular_protection_general_questions_do_not_require_a_facts_date():
    staffing = "Ma direction ne renforce pas des équipes en manque de personnel."
    titular = "Je suis titulaire, ma collectivité peut-elle me virer ?"
    assert classify_question_intent(staffing) == "GENERAL_INFORMATION"
    assert classify_question_intent(titular) == "GENERAL_INFORMATION"
    assert question_needs_case_date(staffing) is False
    assert question_needs_case_date(titular) is False


def test_a_date_mention_alone_does_not_turn_a_general_question_into_a_personal_case():
    assert classify_question_intent(
        "Depuis le 12/03/2022, quelles sont les règles applicables aux congés annuels dans la FPT ?"
    ) == "GENERAL_INFORMATION"
    assert classify_question_intent(
        "À compter du 01/01/2024, comment fonctionne le temps partiel dans la fonction publique territoriale ?"
    ) == "GENERAL_INFORMATION"


def test_third_person_union_case_with_refused_request_is_personal():
    assert classify_question_intent(
        "Un agent territorial a vu sa demande de protection fonctionnelle refusée."
    ) == "PERSONAL_CASE"
    assert classify_question_intent(
        "Une agente a vu son congé maladie rejeté par sa collectivité."
    ) == "PERSONAL_CASE"


def test_general_question_with_historical_date_does_not_request_a_case_date():
    question = "Quelles règles encadraient les congés annuels au 1er janvier 2023 ?"
    assert classify_question_intent(question) == "GENERAL_INFORMATION"
    assert question_needs_case_date(question) is False


def test_explicit_personal_refusal_remains_personal_without_a_date():
    question = "Ma collectivité a refusé ma demande de protection fonctionnelle."
    assert classify_question_intent(question) == "PERSONAL_CASE"
    assert question_needs_case_date(question) is True
    assert _analysis_mode(classify_question_intent(question), False) == "PERSONAL_CASE_WITHOUT_FACTS_DATE"


def test_employer_refusal_of_the_users_own_request_is_personal():
    assert classify_question_intent(
        "Ma collectivité a refusé ma demande de protection fonctionnelle."
    ) == "PERSONAL_CASE"
    assert classify_question_intent(
        "Ma collectivité refuse ma demande de protection fonctionnelle."
    ) == "PERSONAL_CASE"
    assert classify_question_intent(
        "Mon employeur refuse de me payer mes heures supplémentaires."
    ) == "PERSONAL_CASE"
    assert classify_question_intent(
        "Mon employeur a rejeté ma demande de temps partiel."
    ) == "PERSONAL_CASE"
    assert classify_question_intent(
        "Ma collectivité peut-elle refuser une demande de protection fonctionnelle ?"
    ) == "GENERAL_INFORMATION"


def test_actual_personal_event_takes_precedence_over_generic_rights_framing():
    assert classify_question_intent(
        "Quels sont mes droits ? Ma collectivité a refusé ma demande de protection fonctionnelle."
    ) == "PERSONAL_CASE"
    assert classify_question_intent(
        "Quels sont mes droits si ma collectivité refuse une demande de protection fonctionnelle ?"
    ) == "GENERAL_INFORMATION"



def test_annual_evaluation_contestation_is_personal_without_blocking_current_law():
    question = "Mon agent de maîtrise m'as fait une évaluation annuelle à charge puis-je la contester ?"
    assert classify_question_intent(question) == "PERSONAL_CASE"
    assert question_needs_case_date(question) is True


def test_personal_hierarchical_report_after_refusal_to_perform_task_is_personal_without_date():
    question = (
        "Mon chef a fait un rapport contre moi suite au refus de faire une mission "
        "qui n'est pas dans ma fiche de poste. A-t-il le droit ?"
    )
    assert classify_question_intent(question) == "PERSONAL_CASE"
    assert question_needs_case_date(question) is True
    assert _analysis_mode(classify_question_intent(question), False) == "PERSONAL_CASE_WITHOUT_FACTS_DATE"


def test_union_assistance_for_a_reported_third_party_is_an_individual_case():
    from app.orchestrator import classify_question_intent
    from app.legal_qualification import qualify_legal_question

    question = ("Une personne travaille de nuit et sa direction a modifié ses horaires. "
                "Il nous demande de le defendre et souhaite reprendre son poste.")
    assert classify_question_intent(question) == "PERSONAL_CASE"
    assert "RECOURS" in qualify_legal_question(question, current_turn=question)["aspects_demandes"]
    assert classify_question_intent("Peut-on défendre un agent en cas de changement d'horaires ?") == "GENERAL_INFORMATION"
