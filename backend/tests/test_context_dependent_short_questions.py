import pytest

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



@pytest.mark.parametrize(
    "followup",
    [
        "Est-ce que cela s'applique aussi ?",
        "Est-ce que ça vaut aussi pour moi ?",
        "Et dans mon cas ?",
    ],
)
def test_referential_short_followups_keep_the_last_legal_topic(followup):
    result = build_contextual_research_context(
        followup,
        prior_user_questions=[
            "Quelles sont les règles du congé de maladie ordinaire dans la fonction publique territoriale ?"
        ],
        prior_assistant_messages=[
            "Le congé de maladie ordinaire obéit à des règles spécifiques selon la situation de l'agent."
        ],
    )

    assert result.is_followup is True
    assert "congé de maladie ordinaire" in result.question
