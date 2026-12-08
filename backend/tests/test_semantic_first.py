from types import SimpleNamespace

import pytest

from app.semantic_first import semantic_research_queries, semantic_relevance_priority
from app import orchestrator


def test_model_plan_does_not_inject_a_topic_template():
    plan = SimpleNamespace(queries=["Réexamen des fonctions exercées", "Réexamen des fonctions exercées",
                                    "Régime indemnitaire de la collectivité"])
    assert semantic_research_queries(plan) == [
        "Réexamen des fonctions exercées", "Régime indemnitaire de la collectivité",
    ]
    assert semantic_research_queries(None) == []


@pytest.mark.parametrize("verdict,relevant", [("DIRECT", True), ("CONTEXTUAL", True),
                                               ("IRRELEVANT", False)])
def test_semantic_judgment_never_changes_legal_eligibility(verdict, relevant):
    source = {"research_axis_relevant": not relevant, "analysis_eligible": False,
              "claim_eligible": False, "citation_integrity": {"valid": False}}
    semantic_relevance_priority(source, verdict)
    assert source["research_axis_relevant"] is relevant
    assert source["analysis_eligible"] is False
    assert source["claim_eligible"] is False
    assert source["citation_integrity"] == {"valid": False}


def test_uncertainty_keeps_prior_relevance():
    source = {"research_axis_relevant": True}
    semantic_relevance_priority(source, "UNCERTAIN")
    assert source["research_axis_relevant"] is True


@pytest.mark.asyncio
async def test_semantic_priority_can_correct_lexical_false_positive_and_false_negative(monkeypatch):
    sources = [{"source_id": "wrong", "research_axis_relevant": True},
               {"source_id": "right", "research_axis_relevant": False,
                "claim_eligible": False}]
    async def evaluator(**kwargs):
        return {"wrong": "IRRELEVANT", "right": "DIRECT"}
    monkeypatch.setattr(orchestrator, "evaluate_source_relevance", evaluator)
    monkeypatch.setattr(orchestrator, "_semantic_hard_topic_exclusion",
                        lambda *a, **k: True)
    await orchestrator.apply_semantic_source_relevance(
        question="Question de test", research_axes=["Problème décrit"],
        sources=sources, semantic_priority=True)
    assert sources[0]["research_axis_relevant"] is False
    assert sources[1]["research_axis_relevant"] is True
    assert sources[1]["claim_eligible"] is False


def test_semantic_synthesis_retains_bounded_distinct_questions_without_inventing_axes():
    from app.semantic_first import semantic_synthesis_issues

    plan = SimpleNamespace(queries=["Recherche documentaire"], legal_issues=[
        "Conditions de reconnaissance de l'événement",
        "  Conditions de reconnaissance de l'événement  ",
        "Preuves de la lésion",
        "Contestation du refus",
        None, "", "Délais de recours", "Autorité compétente", "Autre question",
    ])
    assert semantic_synthesis_issues(plan) == [
        "Conditions de reconnaissance de l'événement",
        "Preuves de la lésion",
        "Contestation du refus",
        "Délais de recours",
        "Autorité compétente",
    ]
    assert semantic_synthesis_issues(None) == []
    assert semantic_synthesis_issues(SimpleNamespace(queries=["Autre recherche"])) == []
    assert semantic_synthesis_issues(SimpleNamespace(legal_issues=["a" * 400])) == ["a" * 300]
    assert semantic_research_queries(plan) == ["Recherche documentaire"]
