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
