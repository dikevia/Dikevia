"""Request-local discovery references are shared without sharing evidence."""
import pytest
from app import orchestrator as juris


@pytest.mark.parametrize("question,versant", [
    ("Quelles sont les règles du congé de maladie ordinaire ?", "FPT"),
    ("Puis-je obtenir la NBI dans un quartier prioritaire ?", "FPT"),
    ("Comment contester une sanction disciplinaire ?", "FPT"),
    ("Comment modifier les horaires avec consultation du CST ?", "FPT"),
    ("Les heures supplémentaires peuvent-elles être récupérées ?", "FPT"),
    ("Question sans référence reconnue", "FPT"),
    ("Quelles sont les règles du congé maladie ?", "FPH"),
    ("Quelles sont les règles du congé maladie ?", "FPE"),
])
@pytest.mark.parametrize("semantic", [False, True])
def test_precomputed_discovery_preserves_queries(monkeypatch, question, versant, semantic):
    articles = tuple(juris._build_targeted_cgfp_article_queries(question, versant))
    rules = tuple(juris.documentary_rule_leads(question, versant))
    expected_discovery = juris._cgfp_discovery_leads(question, versant, semantic_plan_active=semantic)
    expected_index = juris._indexed_research_queries(question, versant, ["axe indépendant"])

    def unexpected(*args, **kwargs):
        pytest.fail("A shared reference list must not be recalculated")

    monkeypatch.setattr(juris, "_build_targeted_cgfp_article_queries", unexpected)
    monkeypatch.setattr(juris, "documentary_rule_leads", unexpected)
    result = juris._cgfp_discovery_leads(
        question, versant, semantic_plan_active=semantic, article_leads=articles,
    )
    assert result == expected_discovery
    assert juris._indexed_research_queries(
        question, versant, ["axe indépendant"], article_leads=articles, rule_leads=rules,
    ) == expected_index
    result.append("local refinement")
    assert juris._cgfp_discovery_leads(
        question, versant, semantic_plan_active=semantic, article_leads=articles,
    ) == expected_discovery
