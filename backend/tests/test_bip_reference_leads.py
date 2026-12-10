from app.orchestrator import _bip_reference_leads


def test_bip_leads_only_public_identifiers_and_bounded():
    articles, instruments = _bip_reference_leads([
        {"excerpt": "CGFP article L. 822-1. décret n° 2002-60. Texte privé."},
        {"excerpt": "loi n° 84-53 ; décret n° 2002-60 ; article L. 123-4"},
    ])
    assert articles == ["article L822-1"]
    assert instruments == ["décret 2002-60", "loi 84-53"]
    assert _bip_reference_leads([{"excerpt": "article L. 123-4"}]) == ([], [])


def test_private_reference_extraction_requires_explicit_cgfp_attribution():
    from app.orchestrator import _private_bip_public_leads

    assert _private_bip_public_leads([
        "Le CGFP est applicable. Le code du travail article L. 1234-1 prévoit une règle.",
        "L'article L. 532-4 du CGFP. CGFP, art. L. 532-5. Décret n° 89-677.",
    ]) == (["article L532-4", "article L532-5"], ["décret 89-677"])


def test_private_reference_merge_keeps_existing_budget_and_deduplicates():
    from app.orchestrator import _merge_bip_public_leads

    assert _merge_bip_public_leads(["a", "b", "c"], ["x", "y"]) == ["x", "a", "b"]
    assert _merge_bip_public_leads(["a", "b"], ["a", "x"]) == ["a", "b", "x"]
    assert _merge_bip_public_leads(["a"], []) == ["a"]
