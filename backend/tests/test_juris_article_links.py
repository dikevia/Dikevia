from app import orchestrator as juris


def test_discipline_planning_is_opt_in(monkeypatch):
    question = "Ma mairie veut me rétrograder sans m'avoir convoqué, quels sont mes droits ?"
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", False)
    baseline = juris._build_targeted_cgfp_article_queries(question)
    monkeypatch.setattr(juris.settings, "juris_article_links_enabled", True)
    assert "article L532-5" not in baseline
    assert juris._build_targeted_cgfp_article_queries(question)[:2] == ["article L532-5", "article L533-1"]
    assert juris._build_targeted_cgfp_article_queries(question, "FPH") == []


def test_link_expansion_is_bounded_and_excludes_private_or_cross_code(monkeypatch):
    prefix = "Code général de la fonction publique — article "
    monkeypatch.setattr(juris, "_source_relevant_for_target", lambda *args: True)
    monkeypatch.setattr(juris, "is_verified_stored_normative_version", lambda row: row.get("verified"))
    source = dict(title=prefix+"L532-5", verified=True,
                  excerpt="Article L532-5. Article L. 533-1. Article R123-2. Article L111-1.")
    def search(rows):
        return juris._linked_cgfp_queries([rows], ["garanties"], "FPT", [])
    assert search([source, source]) == [prefix+"L533-1", prefix+"R123-2"]
    assert search([{**source, "raw_metadata": {"private_test_only": True}}, {**source, "verified": False}]) == []
    assert search([{**source, "excerpt": "Article L123-1 du code des relations entre le public et l'administration."}]) == []


def test_short_source_handles_distinguish_context_and_never_resolve_unknown_claim():
    from app.ai_provider import _document_wire_aliases, _restore_document_ids

    ids = ["CORPUS_VERSION_example", "PREUVE_1", "guide"]
    enc, dec = _document_wire_aliases(ids, citable_ids={ids[0]})
    assert enc[ids[0]] == "PREUVE_1_X"
    assert enc["guide"].startswith("CONTEXTE_")
    claims = [{"source_id": key} for key in [enc[ids[0]], ids[0], "PREUVE_899"]]
    _restore_document_ids({"claims": claims}, "claims", dec)
    assert [claim["source_id"] for claim in claims] == [ids[0], None, "PREUVE_899"]
