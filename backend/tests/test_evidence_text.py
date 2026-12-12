from app.evidence_text import normalize_evidence_text


def test_normalize_evidence_text_removes_invisible_formatting_controls():
    value = "L\u200b’agent\ufeff ne\u2060 peut\u200e pas"
    assert normalize_evidence_text(value) == "L'agent ne peut pas"


def test_normalize_evidence_text_preserves_negation_accents_and_legal_content():
    value = "L’agent ne peut pas bénéficier de l’autorisation spéciale."
    assert normalize_evidence_text(value) == "L'agent ne peut pas bénéficier de l'autorisation spéciale."


def test_normalize_evidence_text_collapses_nonbreaking_and_repeated_whitespace():
    value = "Article\u00a0L. 123-4\n\tdu CGFP"
    assert normalize_evidence_text(value) == "Article L. 123-4 du CGFP"


def test_locate_literal_evidence_returns_original_unicode_offsets():
    import hashlib
    from app.evidence_text import locate_literal_evidence

    prefix = "Préambule 📝\n"
    quote = "L’agent ne peut pas bénéficier de cette mesure."
    full = prefix + quote + "\nFin."
    digest = hashlib.sha256(full.encode()).hexdigest()
    result = locate_literal_evidence(full, quote, expected_sha256=digest)
    assert result["status"] == "LITERAL_ANCHOR"
    span = result["spans"][0]
    assert span["start"] == len(prefix)
    assert full[span["start"]:span["end"]] == quote
    assert result["offset_unit"] == "UNICODE_CODE_POINT"
    assert result["text_sha256"] == digest


def test_locate_literal_evidence_never_chooses_between_repeated_passages():
    import hashlib
    from app.evidence_text import locate_literal_evidence

    quote = "L’agent ne peut pas bénéficier de cette mesure."
    for second, expected in ((quote, "AMBIGUOUS_LITERAL"),
                             (quote.replace("’", "'"), "AMBIGUOUS_NORMALIZED")):
        full = quote + "\n" + second
        result = locate_literal_evidence(full, quote, expected_sha256=hashlib.sha256(full.encode()).hexdigest())
        assert result == {"status": expected, "spans": []}


def test_locate_literal_evidence_typography_is_not_a_raw_offset():
    import hashlib
    from app.evidence_text import locate_literal_evidence

    full = "L’agent ne peut\n pas bénéficier de cette mesure."
    digest = hashlib.sha256(full.encode()).hexdigest()
    quote = "L'agent ne peut pas bénéficier de cette mesure."
    assert locate_literal_evidence(full, quote, expected_sha256=digest) == {
        "status": "NORMALIZED_ONLY_RESELECT", "spans": [],
    }
    assert locate_literal_evidence(full, "L'agent peut bénéficier de cette mesure.", expected_sha256=digest) == {
        "status": "NOT_FOUND", "spans": [],
    }
    assert locate_literal_evidence(full, quote, expected_sha256="a" * 64)["status"] == "HASH_MISMATCH"
    assert locate_literal_evidence(full, "", expected_sha256=digest)["status"] == "INVALID_INPUT"


def test_public_evidence_anchor_is_display_only_and_excludes_private_or_unbound_sources():
    import hashlib
    from app.orchestrator import _annotate_public_evidence_anchors

    quote = "L’agent ne peut pas bénéficier de cette mesure."
    text = "Préambule. " + quote
    base = {
        "source_id": "synthetic-public",
        "source_key": "JUSTICE_ADMIN_OPEN_DATA",
        "source_type": "OTHER_OFFICIAL",
        "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED",
        "source_license_name": "Licence Ouverte 2.0",
        "source_full_text_ingestion_allowed": True,
        "document_kind": "ADMIN_CASELAW",
        "content_kind": "FULL_TEXT",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "version_id": "synthetic-version",
        "full_text": text,
        "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "excerpt": quote,
    }
    source = dict(base)
    assert _annotate_public_evidence_anchors([source], {source["source_id"]: quote}) == {"LITERAL_ANCHOR": 1}
    anchor = source.pop("evidence_anchor")
    assert source == base
    assert anchor["scope"] == "DISPLAYED_EXCERPT_IN_STORED_TEXT"
    assert anchor["version_id"] == base["version_id"]
    assert text[anchor["spans"][0]["start"]:anchor["spans"][0]["end"]] == quote
    assert "full_text" not in anchor and "quote" not in anchor

    for changes in (
        {"raw_metadata": {"private_test_only": True}},
        {"private_test_only": True},
        {"source_key": "LOCAL"},
        {"source_registry_status": "PENDING"},
        {"citation_integrity": {"valid": False, "text_hash_verified": True}},
        {"version_id": None},
        {"text_sha256": "0" * 64},
        {"excerpt": "Autre passage."},
    ):
        candidate = {**base, **changes}
        before = dict(candidate)
        _annotate_public_evidence_anchors([candidate], {candidate["source_id"]: quote})
        assert candidate == before
    duplicates = [dict(base), dict(base)]
    assert _annotate_public_evidence_anchors(duplicates, {base["source_id"]: quote}) == {"AMBIGUOUS_SOURCE": 2}
    assert duplicates == [base, base]
    candidate = dict(base)
    assert _annotate_public_evidence_anchors([candidate], {}) == {}
    assert candidate == base


def test_display_window_is_continuous_bounded_and_includes_late_quote():
    from app.evidence_text import literal_display_window
    quote = "L'agent bénéficie d'une mesure sous réserve des conditions."
    full = "Contexte précédent. " * 120 + quote + " Contexte suivant." * 120
    result = literal_display_window(full, quote, excerpt=full[:400])
    assert quote in result and result in full and len(result) <= 1000
    assert result != quote
    assert literal_display_window(full, quote, excerpt=quote) == quote


def test_display_window_does_not_trust_altered_or_ambiguous_excerpt():
    from app.evidence_text import literal_display_window
    quote = "L'agent bénéficie d'une mesure sous réserve des conditions."
    assert literal_display_window("Un autre texte.", quote, excerpt=quote) == ""
    assert literal_display_window(quote + " Contexte. " + quote, quote) == quote
    full = "Introduction. " + quote + " Conclusion."
    altered = "Texte inventé. " + quote
    assert literal_display_window(full, quote, excerpt=altered) == full


def test_public_display_alignment_preserves_exact_anchor_and_private_source(monkeypatch):
    from app import orchestrator
    settings = orchestrator.settings
    monkeypatch.setattr(settings, "juris_explicit_coverage_enabled", True)
    monkeypatch.setattr(settings, "juris_public_evidence_anchors_enabled", False)
    monkeypatch.setattr(settings, "juris_structured_dossier_review_enabled", False)
    monkeypatch.setattr(settings, "juris_union_dossier_workspace_enabled", False)
    quote = "L'agent bénéficie d'une mesure sous réserve des conditions."
    full = "Contexte précédent. " * 120 + quote + " Conclusion."
    base = {"source_type": "LEGIFRANCE_API", "full_text": full,
            "excerpt": full[:400], "citation_integrity": {"valid": True}}
    source = dict(base)
    orchestrator._align_public_display_excerpt(source, quote)
    assert quote in source["excerpt"] and source["excerpt"] in full
    assert len(source["excerpt"]) <= 1000 and source["excerpt"] != quote
    for changes in ({"source_type": "LOCAL_DOCUMENT"}, {"private_test_only": True},
                    {"full_text": "Texte sans citation", "excerpt": quote}):
        candidate = {**base, **changes}
        before = dict(candidate)
        orchestrator._align_public_display_excerpt(candidate, quote)
        assert candidate == before
    for flag in ("juris_public_evidence_anchors_enabled",
                 "juris_structured_dossier_review_enabled",
                 "juris_union_dossier_workspace_enabled"):
        monkeypatch.setattr(settings, flag, True)
        candidate = dict(base)
        orchestrator._align_public_display_excerpt(candidate, quote)
        assert candidate["excerpt"] == quote
        monkeypatch.setattr(settings, flag, False)
    monkeypatch.setattr(settings, "juris_explicit_coverage_enabled", False)
    candidate = dict(base)
    orchestrator._align_public_display_excerpt(candidate, quote)
    assert candidate["excerpt"] == quote
