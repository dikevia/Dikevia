import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "backend" / "app" / "orchestrator.py"


def test_unverified_fallback_uses_real_line_breaks():
    tree = ast.parse(ORCHESTRATOR.read_text(encoding="utf-8"))
    string_values = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]

    assert any("\nSources retrouvées" in value for value in string_values)
    assert any("\nAucune conclusion juridique" in value for value in string_values)
    assert not any("\\nSources retrouvées" in value for value in string_values)
    assert not any("\\nAucune conclusion juridique" in value for value in string_values)



def test_follow_up_context_is_used_for_generation_and_entailment():
    tree = ast.parse(ORCHESTRATOR.read_text(encoding="utf-8"))
    checked_calls = {"analyze_question", "verify_claim_entailment"}
    found = set()

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        name = function.id if isinstance(function, ast.Name) else None
        if name not in checked_calls:
            continue
        question_arg = next(
            (keyword.value for keyword in node.keywords if keyword.arg == "question"),
            None,
        )
        assert isinstance(question_arg, ast.Name)
        assert question_arg.id == "contextual_question"
        found.add(name)

    assert found == checked_calls


def test_orchestrator_citation_guard_fails_closed_on_malformed_sources():
    from app.orchestrator import _citation_is_valid

    assert _citation_is_valid(None) is False
    assert _citation_is_valid("not-a-source") is False
    assert _citation_is_valid({"citation_integrity": "valid"}) is False
    assert _citation_is_valid({"citation_integrity": {"valid": True}}) is True


def test_orchestrator_source_metadata_guard_rejects_non_mapping_values():
    from app.orchestrator import _source_metadata

    assert _source_metadata({"raw_metadata": {"publication_code": "B"}}) == {
        "publication_code": "B",
    }
    assert _source_metadata({"raw_metadata": "not-json"}) == {}
    assert _source_metadata({"raw_metadata": ["not", "a", "mapping"]}) == {}


def test_definition_shortcut_does_not_hide_an_independent_requested_deadline():
    from app.legal_qualification import qualify_legal_question
    from app.orchestrator import _is_simple_definition_question

    definition = "C’est quoi la NBI QPV ?"
    combined = definition + "\nQuel délai ?"
    facets = qualify_legal_question(combined, current_turn=combined)["aspects_demandes"]
    assert facets == ["DEFINITION", "DELAI"]
    assert _is_simple_definition_question(definition, requested_facets=["DEFINITION"])
    assert not _is_simple_definition_question(combined, requested_facets=facets)


def test_conversational_fallback_does_not_render_raw_search_axes():
    tree = ast.parse(ORCHESTRATOR.read_text(encoding="utf-8"))
    values = [node.value for node in ast.walk(tree)
              if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    assert not any("Axes de recherche documentaire à vérifier (hypothèses de travail" in v for v in values)
    assert any("Je n’ai pas pu terminer l’analyse juridique de votre question" in v for v in values)
    assert any("Sources retrouvées (pistes documentaires" in v for v in values)
    assert any("Aucune conclusion juridique n’est confirmée à ce stade" in v for v in values)


def test_conversational_prompt_keeps_independent_validated_claims():
    from app.ai_provider import SYSTEM_PROMPT
    assert "Chaque proposition doit rester compréhensible isolément" in SYSTEM_PROMPT
    assert "Ne reproduis jamais les requêtes de recherche" in SYSTEM_PROMPT
    assert "conséquence utile pour l'agent, explication, nuances" in SYSTEM_PROMPT
