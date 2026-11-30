from app.legal_qualification import build_contextual_research_context


def test_subjectless_duration_followup_inherits_the_last_substantive_topic():
    result = build_contextual_research_context(
        "Combien de jours alors ?",
        prior_user_questions=["Quelle est la durée du congé de maladie ordinaire ?"],
        prior_assistant_messages=["La durée dépend de votre situation."],
    )

    assert result.is_followup is True
    assert "congé de maladie ordinaire" in result.question


def test_same_question_with_a_new_named_legal_subject_does_not_inherit_previous_topic():
    result = build_contextual_research_context(
        "Même question pour un congé de maladie ordinaire",
        prior_user_questions=["Quelles sont les règles de mutation dans la fonction publique territoriale ?"],
        prior_assistant_messages=["La mutation répond à des conditions propres."],
    )

    assert result.is_followup is False
    assert result.question == "Même question pour un congé de maladie ordinaire"


def test_same_question_for_contractual_agents_keeps_the_previous_legal_topic():
    result = build_contextual_research_context(
        "Même question pour les contractuels",
        prior_user_questions=["Quelles sont les règles de mutation dans la fonction publique territoriale ?"],
        prior_assistant_messages=["La mutation répond à des conditions propres."],
    )

    assert result.is_followup is True
    assert "mutation" in result.question



def test_short_nominal_followup_keeps_the_context_when_it_repeats_a_prior_referent():
    result = build_contextual_research_context(
        "Et le rapport ?",
        prior_user_questions=[
            "Mon chef m'a fait un rapport, puis-je le contester ?",
        ],
        prior_assistant_messages=[
            "La contestation dépend de la nature et de l'utilisation du rapport.",
        ],
    )

    assert result.is_followup is True
    assert "Mon chef m'a fait un rapport" in result.question


def test_short_nominal_question_does_not_inherit_an_unrelated_topic():
    question = "Et le rapport ?"
    result = build_contextual_research_context(
        question,
        prior_user_questions=[
            "Quelles sont les règles relatives aux congés annuels ?",
        ],
        prior_assistant_messages=[
            "Les congés annuels sont encadrés par les textes applicables.",
        ],
    )

    assert result.is_followup is False
    assert result.question == question
