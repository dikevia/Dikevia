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
def test_territorial_indemnity_section_articles_accept_live_legifrance_not_snapshot(number):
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


@pytest.mark.parametrize("article", ["L714-4", "L714-5", "L714-13", "L532-4", "L532-9"])
def test_verified_stored_cgfp_versions_match_live_scope_eligibility(article):
    source = {
        "source_type": "LEGIFRANCE_LEGI",
        "source_version_id": "LEGIARTI000000000001",
        "source_key": "LEGIFRANCE_PISTE",
        "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True,
        "document_kind": "CODE",
        "official_source": True,
        "content_kind": "FULL_TEXT",
        "citation_integrity": {
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION",
            "valid": True,
            "text_hash_verified": True,
        },
        "version_status": "IN_FORCE",
        "temporal_status": "IN_FORCE_ON_FACTS_DATE",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition du CGFP.",
    }
    kwargs = {"target_versant": "FPT", "agent_status": "TITULAIRE_EXPLICIT"}
    assert classify_public_service_scope(source, **kwargs)["claim_eligible"]
    for change in (
        {"temporal_status": "TEMPORAL_SCOPE_INCOMPLETE"},
        {"version_status": "ABROGE"},
        {"citation_integrity": {**source["citation_integrity"], "text_hash_verified": False}},
        {"source_type": "CGFP_SNAPSHOT"},
    ):
        assert not classify_public_service_scope({**source, **change}, **kwargs)["claim_eligible"]
    if article.startswith("L532"):
        assert not classify_public_service_scope(source, "FPT", agent_status="CONTRACTUEL_EXPLICIT")["claim_eligible"]
        assert not classify_public_service_scope(source, "FPT")["claim_eligible"]


@pytest.mark.parametrize("versant", ["FPE", "FPH"])
def test_territorial_disciplinary_article_cannot_support_other_versants(versant):
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": "Code général de la fonction publique — article L532-9",
        "article": "L532-9",
        "text": "L'autorité territoriale saisit le conseil de discipline.",
    }
    result = classify_public_service_scope(source, versant, agent_status="TITULAIRE_EXPLICIT")
    assert not result["analysis_eligible"]
    assert not result["claim_eligible"]


@pytest.mark.parametrize("article", ["L822-18", "L822-21", "L822-23", "L332-8", "L332-10", "L332-14"])
def test_citis_and_contract_article_numbers_require_cgfp_identity(article):
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code de commerce — article {article}",
        "article": article,
        "text": "Disposition commerciale.",
    }
    result = classify_public_service_scope(source, "FPT", agent_status="TITULAIRE_EXPLICIT")
    assert result["scope"] != "FPT"
    assert not result.get("claim_eligible", False)


@pytest.mark.parametrize("article", [f"L332-{number}" for number in range(8, 15)])
def test_territorial_contract_articles_explicitly_gate_claims_by_provenance_and_scope(article):
    source = {
        "source_type": "LEGIFRANCE_API",
        "title": f"Code général de la fonction publique — article {article}",
        "article": article,
        "text": "Disposition relative aux recrutements contractuels.",
    }
    assert classify_public_service_scope(source, "FPT")["claim_eligible"]
    for versant in ("FPE", "FPH"):
        result = classify_public_service_scope(source, versant)
        assert not result["analysis_eligible"]
        assert not result["claim_eligible"]
    snapshot = classify_public_service_scope({**source, "source_type": "CGFP_SNAPSHOT"}, "FPT")
    assert snapshot["analysis_eligible"]
    assert not snapshot["claim_eligible"]
