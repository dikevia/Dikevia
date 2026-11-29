import pytest
from pydantic import ValidationError

from app.schemas import AskRequest, WorkContextUpdate


def payload(public_service: str, employer: str):
    return {
        "public_service": public_service,
        "employer": employer,
        "question": "Quelles règles sont applicables à ma situation ?",
    }


@pytest.mark.parametrize(
    ("versant", "employer"),
    [
        ("FPE", "Ministère de l'Intérieur"),
        ("FPE", "Rectorat de Lyon"),
        ("FPH", "Centre hospitalier universitaire"),
        ("FPH", "Établissement public de santé"),
    ],
)
def test_fpe_fph_accept_specific_employer_context(versant, employer):
    request = AskRequest(**payload(versant, employer))
    assert request.public_service == versant
    assert request.employer == employer


@pytest.mark.parametrize("employer", ["NATIONAL", "VILLE_SAINT_ETIENNE", "SAINT_ETIENNE_METROPOLE"])
def test_fpt_keeps_existing_employer_values(employer):
    request = AskRequest(**payload("FPT", employer))
    assert request.employer == employer


@pytest.mark.parametrize("employer", ["Ville de Lyon", "Département du Rhône", "Région Auvergne-Rhône-Alpes", "Centre de gestion de la fonction publique territoriale"])
def test_fpt_accepts_any_declared_territorial_employer_name(employer):
    request = AskRequest(**payload("FPT", employer))
    assert request.employer == employer


@pytest.mark.parametrize("employer", ["", "   ", "x" * 181])
def test_employer_context_is_nonempty_and_bounded(employer):
    with pytest.raises(ValidationError):
        AskRequest(**payload("FPH", employer))


@pytest.mark.parametrize("versant", ["FPE", "FPH"])
@pytest.mark.parametrize("employer", ["VILLE_SAINT_ETIENNE", "SAINT_ETIENNE_METROPOLE"])
def test_territorial_employers_cannot_be_mixed_with_fpe_or_fph(versant, employer):
    with pytest.raises(ValidationError):
        AskRequest(**payload(versant, employer))


def test_work_context_accepts_generic_territorial_employer_and_local_collectivity():
    collectivity_id = "00000000-0000-0000-0000-000000000123"
    context = WorkContextUpdate(
        public_service="FPT",
        employer_name="Ville de Lyon",
        collectivity_id=collectivity_id,
    )
    assert context.employer_name == "Ville de Lyon"
    assert str(context.collectivity_id) == collectivity_id


@pytest.mark.parametrize("versant", ["FPE", "FPH"])
def test_work_context_rejects_territorial_collectivity_for_other_versants(versant):
    with pytest.raises(ValidationError):
        WorkContextUpdate(
            public_service=versant,
            employer_name="Administration publique",
            collectivity_id="00000000-0000-0000-0000-000000000123",
        )
