from app.orchestrator import _bip_reference_leads


def test_bip_leads_only_public_identifiers_and_bounded():
    articles, instruments = _bip_reference_leads([
        {"excerpt": "CGFP article L. 822-1. décret n° 2002-60. Texte privé."},
        {"excerpt": "loi n° 84-53 ; décret n° 2002-60 ; article L. 123-4"},
    ])
    assert articles == ["article L822-1"]
    assert instruments == ["décret 2002-60", "loi 84-53"]
    assert _bip_reference_leads([{"excerpt": "article L. 123-4"}]) == ([], [])
