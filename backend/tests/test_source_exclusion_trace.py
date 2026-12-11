import logging

from app.orchestrator import _log_source_exclusions


def test_official_source_exclusion_logs_reason_without_document_content(caplog):
    source = {
        "source_type": "LEGIFRANCE_API",
        "source_id": "LEGIARTI000012345678",
        "research_axis_relevant": False,
        "title": "Article officiel hors axe",
        "text": "CONTENU CONFIDENTIEL QUI NE DOIT PAS APPARAITRE DANS LES LOGS",
    }

    with caplog.at_level(logging.INFO):
        _log_source_exclusions([source], "test_phase")

    assert "DIKEVIA_SOURCE_EXCLUSION" in caplog.text
    assert "research_axis_irrelevant" in caplog.text
    assert "LEGIARTI000012345678" in caplog.text
    assert "CONTENU CONFIDENTIEL" not in caplog.text


def test_local_documents_are_not_included_in_official_source_exclusion_logs(caplog):
    source = {
        "source_type": "LOCAL_COLLECTIVITY_DOCUMENT",
        "source_id": "private-document-identifier",
        "analysis_eligible": False,
    }

    with caplog.at_level(logging.INFO):
        _log_source_exclusions([source], "test_phase")

    assert "DIKEVIA_SOURCE_EXCLUSION" not in caplog.text
    assert "private-document-identifier" not in caplog.text


def test_all_supported_official_exclusion_reasons_are_recorded_as_codes(caplog):
    source = {
        "source_type": "LEGIFRANCE_LODA",
        "source_id": "LEGITEXT000000000001",
        "research_axis_relevant": False,
        "analysis_eligible": False,
        "claim_eligible": False,
        "citation_integrity": {"valid": False},
        "legal_assurance": {
            "temporal_applicability": {
                "required": True,
                "applicable": False,
                "reason": "Cette explication ne doit pas être copiée dans les logs.",
            }
        },
        "text": "CONTENU DOCUMENTAIRE CONFIDENTIEL",
        "user_question": "DONNEE PERSONNELLE CONFIDENTIELLE",
    }

    with caplog.at_level(logging.INFO):
        _log_source_exclusions([source], "pre_display_filter")

    for reason in (
        "research_axis_irrelevant",
        "public_service_scope_ineligible",
        "claim_evidence_ineligible",
        "citation_integrity_invalid",
        "temporal_applicability_unproven",
    ):
        assert reason in caplog.text
    assert "CONTENU DOCUMENTAIRE CONFIDENTIEL" not in caplog.text
    assert "DONNEE PERSONNELLE CONFIDENTIELLE" not in caplog.text
    assert "Cette explication ne doit pas être copiée" not in caplog.text


def test_source_exclusion_logging_is_bounded_to_forty_official_sources(caplog):
    sources = [
        {
            "source_type": "LEGIFRANCE_API",
            "source_id": f"LEGIARTI{i:012d}",
            "research_axis_relevant": False,
        }
        for i in range(55)
    ]

    with caplog.at_level(logging.INFO):
        _log_source_exclusions(sources, "bounded_test")

    assert caplog.text.count("DIKEVIA_SOURCE_EXCLUSION") == 40


def test_eligible_official_source_does_not_generate_an_exclusion_log(caplog):
    source = {
        "source_type": "LEGIFRANCE_API",
        "source_id": "LEGIARTI000012345678",
        "research_axis_relevant": True,
        "analysis_eligible": True,
        "claim_eligible": True,
        "citation_integrity": {"valid": True},
    }

    with caplog.at_level(logging.INFO):
        _log_source_exclusions([source], "eligible_test")

    assert "DIKEVIA_SOURCE_EXCLUSION" not in caplog.text


def test_documentary_trace_keeps_public_articles_beyond_twenty_without_private_ids(caplog):
    from app.orchestrator import _log_documentary_stage

    sources = [{"source_type": "LEGIFRANCE_LEGI", "source_id": f"LEGIARTI{i:012d}"} for i in range(25)]
    sources[24].update(version_id="prioritized-version", source_version_id="LEGIARTI000000000024")
    sources.append({
        "source_type": "LEGIFRANCE_LEGI", "source_id": "private-corpus-id",
        "raw_metadata": {"private_test_only": True},
    })
    _log_documentary_stage("turn-id", "neon_retrieved", sources)
    assert "batch=2" in caplog.text and "LEGIARTI000000000024" in caplog.text
    assert "public_official_ids=LEGIFRANCE_LEGI:CORPUS_VERSION_prioritized-version:LEGIARTI000000000024" in caplog.text
    assert "private-corpus-id" not in caplog.text


def test_public_stage_and_exclusion_share_exact_version_identity(caplog):
    from uuid import UUID
    from app.orchestrator import _log_documentary_stage

    source = {
        "source_type": "LEGIFRANCE_LEGI", "source_id": "LEGIARTI000000000001",
        "source_version_id": "LEGIARTI000000000001",
        "version_id": UUID("00000000-0000-0000-0000-000000000001"),
        "research_axis_relevant": False,
    }
    ref = "CORPUS_VERSION_00000000-0000-0000-0000-000000000001"
    with caplog.at_level(logging.INFO):
        _log_documentary_stage("turn-id", "neon_retrieved", [source])
        _log_source_exclusions([source], "pre_display_filter", "turn-id")
        _log_documentary_stage("turn-id", "retrieved", [{**source, "source_id": ref}])
    assert caplog.text.count(f"public_refs=LEGIFRANCE_LEGI:{ref}") == 2
    assert f"source_type=LEGIFRANCE_LEGI source_ref={ref}" in caplog.text
    assert f"public_official_ids=LEGIFRANCE_LEGI:{ref}:LEGIARTI000000000001" in caplog.text


def test_direct_exclusion_logging_never_exports_private_reference(caplog):
    from app.orchestrator import _log_source_exclusion
    for source in (
        {"source_type": "PERSONAL_DOCUMENT", "source_id": "private-id"},
        {"source_type": "LEGIFRANCE_LEGI", "source_id": "private-id", "raw_metadata": {"private_test_only": True}},
        {"source_type": "LEGIFRANCE_LEGI"},
    ):
        with caplog.at_level(logging.INFO):
            _log_source_exclusion("turn-id", "test_phase", source, "citation_integrity_invalid")
    assert "DIKEVIA_SOURCE_EXCLUSION" not in caplog.text
    assert "private-id" not in caplog.text
