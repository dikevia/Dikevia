from app.legal_search_plan import build_official_search_queries, build_official_research_axes
from app.orchestrator import _build_targeted_regulatory_queries, _semantic_hard_topic_exclusion


def test_annual_leave_report_is_not_cet():
    question = "Mon employeur refuse de reporter mes congés après un congé maternité : quels recours ?"
    queries = build_official_search_queries(question)
    assert any("85-1250" in q and "5-1" in q for q in queries)
    assert not any("2004-878" in q for q in queries)
    assert any("85-1250" in a for a in build_official_research_axes(question))
    assert _semantic_hard_topic_exclusion(question, {"official_number": "2004-878", "title": "Décret n° 2004-878 compte épargne-temps"})
    assert not _semantic_hard_topic_exclusion(question, {"official_number": "85-1250", "title": "Décret n° 85-1250 congés annuels"})
    assert not _semantic_hard_topic_exclusion("Comment reporter des congés annuels sur mon CET ?", {"official_number": "2004-878"})


def test_medical_council_appeal_discovers_the_territorial_reference_and_renvoi():
    question = "Puis-je contester un avis du conseil médical ?"
    queries = build_official_search_queries(question)
    assert any("87-602" in q and "article 8" in q for q in queries)
    assert any("86-442" in q and "article 17" in q for q in queries)
    assert not any("temps partiel thérapeutique" in q for q in queries)
    targeted = _build_targeted_regulatory_queries(question)
    assert any("87-602" in q and "article 8" in q for q in targeted)
    assert any("86-442" in q and "article 17" in q for q in targeted)
    assert not _build_targeted_regulatory_queries(question, "FPH")
