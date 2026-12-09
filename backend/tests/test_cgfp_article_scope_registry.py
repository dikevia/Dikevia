import pytest

from app.fpt_scope import classify_public_service_scope


@pytest.mark.parametrize(
    ("article", "text"),
    [
        ("L111-1", "La liberté d'opinion est garantie aux agents publics."),
        ("L114-1", "Les agents publics exercent le droit de grève dans le cadre des lois qui le réglementent."),
        ("L137-1", "Le dossier individuel de l'agent public doit comporter toutes les pièces intéressant sa situation administrative."),
        ("L137-4", "Tout agent public a accès à son dossier individuel."),
    ],
)
def test_live_common_cgfp_articles_can_support_claims(article, text):
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": text,
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "COMMON_PUBLIC_SERVICE"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is True


@pytest.mark.parametrize("article", ["L111-1", "L114-1", "L137-1", "L137-4"])
def test_common_cgfp_snapshot_is_context_only(article):
    source = {
        "source_type": "CGFP_SNAPSHOT",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition du code général de la fonction publique concernant les agents publics.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "COMMON_PUBLIC_SERVICE"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False


@pytest.mark.parametrize("number", range(18, 24))
def test_citis_cgfp_articles_remain_context_only_until_agent_status_is_verified(number):
    article = f"L822-{number}"
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition relative à l'accident de service ou à la maladie contractée en service du fonctionnaire.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False


@pytest.mark.parametrize("number", range(18, 24))
def test_citis_cgfp_snapshot_remains_non_claim_evidence(number):
    article = f"L822-{number}"
    source = {
        "source_type": "CGFP_SNAPSHOT",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition relative à l'accident de service ou à la maladie contractée en service du fonctionnaire.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False


def test_l532_9_is_fpt_context_only_until_agent_status_is_verified():
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — article L532-9",
        "article": "L532-9",
        "text": "L'autorité territoriale saisit le conseil de discipline par un rapport précisant les faits reprochés.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False

def test_functionary_only_disciplinary_article_remains_context_only():
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — article L532-4",
        "article": "L532-4",
        "text": "Le fonctionnaire poursuivi disciplinairement a droit à la communication de son dossier.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False


@pytest.mark.parametrize("number", range(1, 7))
def test_therapeutic_part_time_cgfp_articles_remain_context_only_until_agent_status_is_verified(number):
    article = f"L823-{number}"
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Le fonctionnaire en activité peut être autorisé à accomplir un service à temps partiel pour raison thérapeutique.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is False


@pytest.mark.parametrize("number", range(18, 24))
def test_citis_live_claim_requires_explicit_functionary_status(number):
    article = f"L822-{number}"
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition relative à l'accident de service ou à la maladie contractée en service du fonctionnaire.",
    }
    result = classify_public_service_scope(source, target_versant="FPT", agent_status="TITULAIRE_EXPLICIT")
    assert result["claim_eligible"] is True


def test_citis_live_claim_is_rejected_for_explicit_contract_agent():
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — article L822-18",
        "article": "L822-18",
        "text": "Disposition relative à l'accident de service ou à la maladie contractée en service du fonctionnaire.",
    }
    result = classify_public_service_scope(source, target_versant="FPT", agent_status="CONTRACTUEL_EXPLICIT")
    assert result["claim_eligible"] is False


def test_l532_4_live_claim_requires_explicit_functionary_status():
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — article L532-4",
        "article": "L532-4",
        "text": "Le fonctionnaire poursuivi disciplinairement a droit à la communication de son dossier.",
    }
    result = classify_public_service_scope(source, target_versant="FPT", agent_status="TITULAIRE_EXPLICIT")
    assert result["claim_eligible"] is True


def test_l532_9_live_claim_requires_explicit_functionary_status():
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — article L532-9",
        "article": "L532-9",
        "text": "L'autorité territoriale saisit le conseil de discipline par un rapport précisant les faits reprochés.",
    }
    result = classify_public_service_scope(source, target_versant="FPT", agent_status="FONCTIONNAIRE_STATUS_UNSPECIFIED")
    assert result["claim_eligible"] is True



@pytest.mark.parametrize("number", range(4, 14))
def test_territorial_indemnity_section_articles_are_fpt_claim_evidence_only_from_live_legifrance(number):
    article = f"L714-{number}"
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition relative au régime indemnitaire et aux plafonds des agents.",
    }
    result = classify_public_service_scope(source, target_versant="FPT")
    assert result["scope"] == "FPT"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is True

    snapshot = {**source, "source_type": "CGFP_SNAPSHOT"}
    snapshot_result = classify_public_service_scope(snapshot, target_versant="FPT")
    assert snapshot_result["analysis_eligible"] is True
    assert snapshot_result["claim_eligible"] is False


@pytest.mark.parametrize("number", [2, 3])
def test_state_indemnity_section_articles_are_not_fpt_evidence(number):
    article = f"L714-{number}"
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition relative au régime indemnitaire des agents.",
    }
    fpt_result = classify_public_service_scope(source, target_versant="FPT")
    fpe_result = classify_public_service_scope(source, target_versant="FPE")
    assert fpt_result["scope"] == "FPE"
    assert fpt_result["analysis_eligible"] is False
    assert fpt_result["claim_eligible"] is False
    assert fpe_result["analysis_eligible"] is True
    assert fpe_result["claim_eligible"] is True


@pytest.mark.parametrize(("article", "passage"), [
    ("L133-1", "Aucun agent public ne doit subir des faits de harcèlement sexuel."),
    ("L133-2", "Aucun agent public ne doit subir les agissements répétés de harcèlement moral."),
    ("L134-5", "La collectivité publique est tenue de protéger l'agent public contre les menaces et les diffamations."),
    ("L134-6", "La collectivité publique prend des mesures d'urgence en cas de risque manifeste d'atteinte grave à l'intégrité physique de l'agent public."),
])
@pytest.mark.parametrize("status", ["NOT_SPECIFIED", "TITULAIRE_EXPLICIT", "CONTRACTUEL_EXPLICIT"])
def test_common_protection_articles_do_not_require_individual_status(article, passage, status):
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": passage,
    }
    result = classify_public_service_scope(source, "FPT", agent_status=status)
    assert result["scope"] == "COMMON_PUBLIC_SERVICE"
    assert result["analysis_eligible"] is True
    assert result["claim_eligible"] is True
    assert classify_public_service_scope({**source, "source_type": "CGFP_SNAPSHOT"}, "FPT")["claim_eligible"] is False
    unrelated = classify_public_service_scope({**source, "title": "Code de commerce", "text": "Dispositions commerciales."}, "FPT")
    assert unrelated["scope"] != "COMMON_PUBLIC_SERVICE"
    assert not unrelated.get("claim_eligible", False)
