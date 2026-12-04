from app.legal_qualification import qualify_legal_question


def test_explicit_non_complete_working_time_is_detected():
    result = qualify_legal_question(
        "Je suis fonctionnaire territorial à temps non complet.",
        public_service="FPT",
    )
    assert result["agent_status"] == "FONCTIONNAIRE_STATUS_UNSPECIFIED"
    assert result["agent_working_time_status"] == "NON_COMPLETE_EXPLICIT"


def test_explicit_full_time_working_time_is_detected():
    result = qualify_legal_question(
        "Je suis fonctionnaire territorial à temps complet.",
        public_service="FPT",
    )
    assert result["agent_status"] == "FONCTIONNAIRE_STATUS_UNSPECIFIED"
    assert result["agent_working_time_status"] == "FULL_TIME_EXPLICIT"


def test_working_time_is_not_inferred_when_not_stated():
    result = qualify_legal_question(
        "Je suis fonctionnaire territorial et je demande un temps partiel thérapeutique.",
        public_service="FPT",
    )
    assert result["agent_working_time_status"] == "NOT_SPECIFIED"

def test_explicit_working_time_is_preserved_across_a_follow_up():
    from app.legal_qualification import build_contextual_research_context

    context = build_contextual_research_context(
        "Et dans ce cas ?",
        prior_user_questions=["Je suis fonctionnaire territorial à temps non complet."],
        prior_assistant_messages=["Voici les règles générales applicables."],
    )
    result = qualify_legal_question(context.question, public_service="FPT")

    assert context.is_followup is True
    assert result["agent_status"] == "FONCTIONNAIRE_STATUS_UNSPECIFIED"
    assert result["agent_working_time_status"] == "NON_COMPLETE_EXPLICIT"


def test_working_time_mentioned_for_another_agent_is_not_a_personal_fact():
    result = qualify_legal_question("Mon collègue travaille à temps complet, et moi ?")
    assert result["agent_working_time_status"] == "NOT_SPECIFIED"


def test_requested_working_time_is_not_a_current_post_duration():
    result = qualify_legal_question("Je souhaite passer à temps non complet.")
    assert result["agent_working_time_status"] == "NOT_SPECIFIED"


def test_current_negative_declaration_overrides_prior_working_time():
    from app.legal_qualification import build_contextual_research_context

    context = build_contextual_research_context(
        "Je ne suis plus à temps complet.",
        prior_user_questions=["Je suis fonctionnaire territorial à temps complet."],
        prior_assistant_messages=["Travaillez-vous toujours à temps complet ?"],
    )
    result = qualify_legal_question(context.question)
    assert result["agent_working_time_status"] == "NOT_SPECIFIED"


def test_part_time_does_not_establish_underlying_post_duration():
    result = qualify_legal_question("Je travaille à temps partiel.")
    assert result["agent_working_time_status"] == "NOT_SPECIFIED"
    assert result["temps_partiel_declare"] is True


def test_qualification_distinguishes_the_user_requests_and_hypotheses():
    result = qualify_legal_question("C'est quoi une retenue sur paie, comment la contester et quels justificatifs garder ?")
    assert set(result["aspects_demandes"]) == {"DEFINITION", "RECOURS", "PREUVE"}
    assert qualify_legal_question("Et si je suis à temps partiel ?")["temps_partiel_declare"] is False
    result = qualify_legal_question("Que veut dire reclassement et comment l'obtenir ?")
    assert result["aspects_demandes"] == ["DEFINITION", "DEMARCHE"]


def test_current_first_person_post_duration_is_detected():
    assert qualify_legal_question("Mon poste est à temps non complet.")["agent_working_time_status"] == "NON_COMPLETE_EXPLICIT"
    assert qualify_legal_question("Je travaille à temps plein.")["agent_working_time_status"] == "FULL_TIME_EXPLICIT"


def test_contradictory_current_declarations_remain_unresolved():
    result = qualify_legal_question("Je travaille à temps complet et je suis à temps non complet.")
    assert result["agent_working_time_status"] == "NOT_SPECIFIED"
