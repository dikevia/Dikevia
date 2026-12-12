
from app.ai_provider import answer_reference_issues, answer_references_are_grounded
from app import orchestrator


def test_structured_reference_categories_preserve_boolean_contract():
    answer = "L'article L. 999-9 du décret n° 2024-999 prévoit une règle."
    issues = answer_reference_issues(answer, {"L123-4"}, {"2024-100"})
    assert issues == {"structured_article_missing", "structured_authority_missing"}
    assert not answer_references_are_grounded(answer, {"L123-4"}, {"2024-100"})
    assert not answer_reference_issues(answer, {"L999-9"}, {"2024-999"})
    assert answer_references_are_grounded(answer, {"L999-9"}, {"2024-999"})


def test_claim_diagnostic_is_bound_to_source_and_contains_only_machine_codes():
    sources = [
        {"source_id": "SYNTHETIC_A", "article": "L123-4", "citation_integrity": {"valid": True}},
        {"source_id": "SYNTHETIC_B", "article": "L999-9", "citation_integrity": {"valid": True}},
    ]
    claims = [
        {"source_id": "SYNTHETIC_A", "text": "L'article L. 123-4 fixe une règle.", "quote": "Extrait synthétique."},
        {"source_id": "SYNTHETIC_A", "text": "L'article L. 999-9 fixe une règle confidentielle.", "quote": "Citation confidentielle."},
    ]
    answer = orchestrator._render_integrated_claims(claims)[0]
    diagnostics = []
    issues = orchestrator._answer_citation_issues(answer, sources, validated_claims=claims, diagnostics=diagnostics)
    assert issues == orchestrator._answer_citation_issues(answer, sources, validated_claims=claims)
    assert "reference_missing_from_structured_metadata" in issues
    assert diagnostics == [(1, ("article", "reference_missing_from_structured_metadata", "structured_article_missing"))]
    for private in ("SYNTHETIC", "999-9", "confidentielle"):
        assert private not in str(diagnostics)


def test_global_registry_cannot_legitimize_unbound_claim_after_factorization():
    sources = [
        {"source_id": "SYNTHETIC_A", "article": "L123-4", "citation_integrity": {"valid": True}},
        {"source_id": "SYNTHETIC_B", "article": "L999-9", "citation_integrity": {"valid": True}},
    ]
    claims = [
        {"source_id": "SYNTHETIC_A", "text": "L'article L. 999-9 fixe une règle.", "quote": "Extrait synthétique."},
        {"source_id": "SYNTHETIC_B", "text": "L'article L. 999-9 fixe une autre règle.", "quote": "Extrait synthétique."},
    ]
    answer = orchestrator._render_integrated_claims(claims)[0]
    assert not orchestrator._single_answer_citation_issues(answer, sources)
    assert not orchestrator._answer_citations_grounded(answer, sources, validated_claims=claims)
    assert not orchestrator._answer_citations_grounded(
        orchestrator._render_integrated_claims(claims[:1])[0], sources, validated_claims=claims[:1])
    assert orchestrator._answer_citations_grounded(
        orchestrator._render_integrated_claims(claims[1:])[0], sources, validated_claims=claims[1:])
