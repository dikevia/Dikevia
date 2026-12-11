"""Shared deterministic analysis keeps query expansion separate from mandatory axes."""
from collections import Counter

import pytest

from app import legal_search_plan as planning
from app import orchestrator


@pytest.mark.parametrize("question", [
    "Quels sont les droits en matière de congé annuel ?",
    "Je suis contractuel, comment contester mon entretien professionnel ?",
    "Le temps partiel thérapeutique est-il compatible avec un emploi à temps non complet ?",
    "Je remplace une collègue et j'assure ses fonctions sans dépasser mes horaires. Puis-je obtenir une compensation financière ?",
    "Mon arrêté de nomination après avancement de grade a été retiré.",
    "Quel est le contenu de l'article L822-3 du CGFP ?",
    "Un agent demande la protection fonctionnelle après une agression.",
    "Question inédite sur le fonctionnement de mon service.",
])
def test_shared_research_qualification_preserves_queries_and_axes(question):
    expected_queries = planning.build_official_search_queries(question)
    expected_axes = planning.build_official_research_axes(question)
    qualification = planning.ResearchQualification(question)
    assert planning.build_official_search_queries(question, qualification=qualification) == expected_queries
    assert planning.build_official_research_axes(question, qualification=qualification) == expected_axes


def test_fallback_reuses_expensive_recognition_for_both_outputs(monkeypatch):
    counts = Counter()
    names = (
        "added_duties_compensation_axes", "career_decision_dispute_axes",
        "_focused_procedure_axes", "is_annual_leave_report_question",
        "is_medical_council_appeal_question",
    )
    for name in names:
        original = getattr(planning, name)

        def counted(question, *, name=name, original=original):
            counts[name] += 1
            return original(question)

        monkeypatch.setattr(planning, name, counted)

    qualification = planning.ResearchQualification("Quels sont les droits en matière de congés annuels ?")
    # Optional article-discovery qualification is independent of this memo.
    monkeypatch.setattr(orchestrator.settings, "juris_article_links_enabled", False)
    orchestrator._build_versant_fallback_research(qualification.question, "FPT", qualification=qualification)
    list(qualification.duties)
    list(qualification.career)
    assert counts["added_duties_compensation_axes"] == 1
    assert counts["career_decision_dispute_axes"] == 1
    assert counts["_focused_procedure_axes"] == 1
    # Some detectors also run inside the focused procedure classifier. The
    # topic loops must not run those detectors once per registered topic.
    assert counts["is_annual_leave_report_question"] <= 3
    assert counts["is_medical_council_appeal_question"] <= 3


def test_memo_cannot_be_reused_for_another_question():
    first = "Quels sont les droits en matière de congés annuels ?"
    second = "Quelles garanties en cas de procédure disciplinaire ?"
    qualification = planning.ResearchQualification(first)
    assert planning.build_official_search_queries(second, qualification=qualification) == planning.build_official_search_queries(second)
    assert planning.build_official_research_axes(second, qualification=qualification) == planning.build_official_research_axes(second)
