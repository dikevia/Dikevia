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
