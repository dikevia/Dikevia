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
