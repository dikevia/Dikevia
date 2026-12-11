import pytest

from app.legal_coverage import framework_aspects, framework_queries, coverage_guidance

QUESTION = "Quelles sont les règles du temps partiel dans la fonction publique territoriale ?"


def aspects(question=QUESTION, **kwargs):
    return framework_aspects(question, **dict(
        {"public_service": "FPT", "question_intent": "GENERAL_INFORMATION"}, **kwargs))


def test_broad_framework_reserves_distinct_queries():
    result = aspects()
    assert len(result) == 3
    queries = framework_queries(["original", "duplicate", "other", "more", "extra"], result)
    assert len(queries) == 5
    assert queries[0] == "original"
    assert any("temps partiel de droit" in q for q in queries)
    assert any("refus" in q for q in queries)
    assert "non documentées" in coverage_guidance(result)


def test_no_scope_inference_or_therapeutic_conflation():
    for q in ("Quelles sont les règles du temps partiel thérapeutique ?",
              "Comment fonctionne le temps partiel de droit ?",
              "Quelles sont les règles du temps partiel pour un contractuel ?",
              "Mon chef refuse mon temps partiel."):
        assert not aspects(q)
    assert not aspects(public_service="FPH")
    assert not aspects(question_intent="PERSONAL_CASE")
    assert not aspects(followup=True)
    assert framework_queries(["one"], ()) == ["one"]



def test_broad_syndicate_and_instance_frameworks_are_distinct():
    cases = (
        ("Comment fonctionne le CST ?", "compétences et consultations du CST", "comité social territorial"),
        ("Quel est le rôle de la formation spécialisée du CST ?", "attributions en santé et sécurité", "formation spécialisée"),
        ("Quelles sont les règles de la procédure disciplinaire en FPT ?", "sanctions et statut de l'agent", "sanctions disciplinaires"),
        ("Comment fonctionne la CAP ?", "compétences de la CAP", "commission administrative paritaire"),
        ("Quel est le rôle de la CCP ?", "compétences de la CCP", "commission consultative paritaire"),
        ("Quels sont les droits syndicaux en FPT ?", "exercice et garanties du droit syndical", "droit syndical"),
    )
    for question, label, query_part in cases:
        selected = aspects(question)
        assert len(selected) == 3
        assert selected[0][0] == label
        assert query_part in selected[0][1]
        assert len(framework_queries([question], selected)) == 4


def test_compound_or_narrow_questions_keep_existing_search_plan():
    for q in (
        "Quelles sont les règles du temps partiel et de la NBI ?",
        "Comment fonctionne le CST et la CAP ?",
        "Quelles sont les règles de la procédure disciplinaire des stagiaires ?",
        "Quel est le rôle du CST dans le cadre d'une réorganisation ?",
        "Comment fonctionne le temps partiel de droit ?",
    ):
        assert not aspects(q)


def test_generic_part_time_framework_does_not_inject_overtime():
    result = framework_queries([QUESTION], aspects())
    assert len(result) == 4
    assert result[0] == QUESTION
    assert all("IHTS" not in q and "heures supplémentaires" not in q for q in result)



def test_optional_evidence_selection_does_not_confuse_context_with_authority():
    from app.legal_coverage import framework_evidence_labels
    proof = {
        "source_type": "LEGIFRANCE_LODA", "claim_eligible": True,
        "citation_integrity": {"valid": True},
        "excerpt": "Le temps partiel est accordé de plein droit.",
    }
    assert framework_evidence_labels(proof, aspects()) == {"temps partiel de droit"}
    for patch in (
        {"claim_eligible": False}, {"analysis_eligible": False},
        {"citation_integrity": {"valid": False}},
        {"private_test_only": True}, {"source_type": "PERSONAL_DOCUMENT"},
    ):
        assert not framework_evidence_labels({**proof, **patch}, aspects())
    assert not framework_evidence_labels(proof, ())


def test_requested_points_keep_anchored_planner_question_and_qualification_fallback():
    from app.ai_provider import LegalResearchPlan
    from app.legal_coverage import follow_requested_points

    question = "Comment demander la communication de mon dossier de mobilité ? Quel délai ?"
    admitted = "Comment demander la communication du dossier de mobilité ?"
    plan = LegalResearchPlan([], [admitted, "Quel délai pour demander sa retraite ?", "Quelle conséquence en découle ?"])
    axes = follow_requested_points(["Accès au dossier de mobilité"], question, ["DEMARCHE", "DELAI"], plan)
    assert axes[:2] == ["Accès au dossier de mobilité", admitted]
    assert len(axes) == 3 and axes[2].startswith("Délai demandé")
    assert len(follow_requested_points([], question, ["DEMARCHE", "DELAI"], None)) == 2
    assert follow_requested_points([], "Un formulaire.", [], None) == []


def test_grounded_points_use_explicit_requests_without_recasting_facts_as_other_issues():
    from app.ai_provider import LegalResearchPlan
    from app.legal_coverage import follow_requested_points
    from app.legal_qualification import qualify_legal_question

    question = ("Je suis contractuelle. Une collègue fonctionnaire a un délai différent.\n"
                "La collectivité refuse le renouvellement de mon contrat, sans me notifier les motifs.\n"
                "Comment contester ce refus et dans quel délai ?")
    # Two distinct requests can share one clause without importing the first
    # paragraph as if it were the subject of either request.
    plan = LegalResearchPlan([], ["Quel délai pour demander sa retraite ?"])
    ctx = qualify_legal_question(question, current_turn=question, request_grounded=True)
    axes = follow_requested_points([], question, ctx["aspects_demandes"], plan, request_grounded=True)
    assert ctx["agent_status"] == "CONTRACTUEL_EXPLICIT"
    assert ctx["topic"] == "CONTRACTUAL_EMPLOYMENT"
    assert len(axes) == 2
    assert {axis.split(" — ")[0] for axis in axes} == {"Délai demandé et point de départ", "Recours demandé"}
    assert all("collègue" not in axis and "retraite" not in axis for axis in axes)
    assert "sans me notifier les motifs" in question


@pytest.mark.parametrize("wording", [
    "Une collègue est titulaire.\nJe ne suis pas titulaire.\nComment contester le refus ?",
    "La décision prétend que je suis titulaire. Je conteste cette mention. Quel recours ?",
    "Une collègue titulaire m'a aidé.\nJe suis contractuel.\nQuel recours contre le refus ?",
])
def test_multiline_qualification_preserves_expressed_self_status_without_inheriting_third_party(wording):
    from app.legal_qualification import qualify_legal_question

    result = qualify_legal_question(wording, current_turn=wording, request_grounded=True)
    assert result["agent_status"] != "TITULAIRE_EXPLICIT"
    if "Je suis contractuel." in wording:
        assert result["agent_status"] == "CONTRACTUEL_EXPLICIT"
