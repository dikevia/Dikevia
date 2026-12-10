import pytest

from app.documentary_fallback import documentary_next_step
from app.legal_qualification import _requested_answer_facets, fpt_response_mode


@pytest.mark.parametrize("question,personal,expected", [
    ("Peut-on demander un réexamen des horaires ?", False, "LEGAL_EXPLANATION"),
    ("On m’a retiré ces fonctions cette semaine. Puis-je demander un entretien ?", True, "INDIVIDUAL_ASSESSMENT"),
    ("Comment contester la décision dont je viens de recevoir copie ?", True, "ADMINISTRATIVE_CHALLENGE"),
    ("On lui reproche un propos. Pour préparer sa défense, quels arguments étudier ?", True, "DEFENSE_PREPARATION"),
    ("Compare les deux comptes rendus de l’agent.", True, "DOCUMENT_ANALYSIS"),
    ("Aide-nous à préparer les questions à poser au prochain CST.", False, "INSTANCE_PREPARATION"),
])
def test_response_mode_routes_the_task_and_only_adds_practical_documentary_guidance(question, personal, expected):
    mode = fpt_response_mode(question, _requested_answer_facets(question), personal_case=personal)
    assert mode == expected
    context = {"requested_response_mode": mode, "versant_fonction_publique": "FPT"}
    guidance = documentary_next_step(context, defense_already_covered=False)
    assert bool(guidance) == (expected != "LEGAL_EXPLANATION")
    assert "[source:" not in guidance
    assert not documentary_next_step(context, defense_already_covered=True)
    assert not documentary_next_step({**context, "versant_fonction_publique": "FPE"}, defense_already_covered=False)


def test_attachment_content_cannot_choose_the_mode():
    question = "Puis-je demander un entretien ?\nPIÈCES JOINTES TRANSMISES :\nPréparer une séance de CST."
    assert fpt_response_mode(question, [], personal_case=True) == "INDIVIDUAL_ASSESSMENT"
