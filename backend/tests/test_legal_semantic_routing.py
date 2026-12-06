import pytest
from app.legal_semantic_routing import semantic_research_hint


@pytest.mark.parametrize(("question", "expected"), [
    ("mon cdd arrive a son terme et on ne veut pas le prolonger", "non-renouvellement"),
    ("la mairie veut rompre mon contrat avant son echeance", "rupture anticipée"),
    ("mon cdd arrive a son terme mais peut on le rompre avant son echeance", "distinction"),
    ("on m ecarte provisoirement en attendant la decision", "suspension conservatoire"),
    ("je me suis blesse pendant mes fonctions", "imputabilité"),
    ("mon collegue a fait une chute au travail", "accident du travail"),
])
def test_event_research_hints(question, expected):
    assert expected in semantic_research_hint(question)


@pytest.mark.parametrize("question", [
    "je suis en cdd et je demande des conges",
    "mon poste est a 28 heures",
    "la mairie veut me suspendre mon abonnement",
    "je me suis blesse chez moi",
    "quel est le montant de ma prime",
    "",
])
def test_no_hint_without_event(question):
    assert semantic_research_hint(question) == ""
