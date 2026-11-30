from app.legal_assurance import assess_temporal_applicability, classify_legal_source, validate_claim_evidence


def test_version_retrieved_without_date_or_version_proof_is_not_conclusion_evidence():
    source = {
        "source_type": "LEGIFRANCE_API",
        "document_kind": "CODE",
        "title": "Code général de la fonction publique",
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "official_source": True,
    }

    result = classify_legal_source(source)

    assert result["temporal_limit"]
    assert "Date de référence absente" in result["temporal_limit"]
    assert result["usable_for_facts_date_conclusion"] is False
    assert result["claim_eligible"] is False


def test_piste_date_filter_and_matching_identifier_prove_retrieval_not_applicability():
    source = {
        "source_type": "LEGIFRANCE_API",
        "document_kind": "CODE",
        "source_id": "LEGIARTI000012345678_V20240101",
        "source_version_id": "LEGIARTI000012345678",
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "requested_effective_date": "2024-01-01",
        "version_status": "UNKNOWN",
        "raw_version_payload": {
            "requested_date": "2024-01-01",
            "date_filter": "CODE_DATE/DATE_VERSION",
            "matching_consulted_id": "LEGIARTI000012345678",
        },
    }

    result = classify_legal_source(source)

    assert result["usable_for_facts_date_conclusion"] is False
    assert result["temporal_applicability"]["applicable"] is False
    assert result["claim_eligible"] is False
    assert "dispositions transitoires" in result["temporal_applicability"]["reason"]


def test_independently_verified_in_force_status_and_validity_interval_qualify_date():
    source = {
        "source_type": "LEGIFRANCE_API",
        "document_kind": "CODE",
        "source_id": "LEGIARTI000012345678",
        "source_version_id": "LEGIARTI000012345678",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
        "requested_effective_date": "2024-01-01",
        "version_status": "IN_FORCE",
        "valid_from": "2023-01-01",
        "valid_to": "2025-12-31",
        "raw_version_payload": {
            "requested_date": "2024-01-01",
            "date_filter": "CODE_DATE/DATE_VERSION",
            "matching_consulted_id": "LEGIARTI000012345678",
        },
    }

    result = classify_legal_source(source)

    assert result["usable_for_facts_date_conclusion"] is True
    assert result["temporal_applicability"]["applicable"] is True
    assert result["claim_eligible"] is True


def test_piste_version_is_rejected_when_consulted_identifier_does_not_match():
    source = {
        "source_type": "LEGIFRANCE_LODA",
        "document_kind": "DECREE",
        "source_id": "LEGITEXT000012345678",
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "requested_effective_date": "2024-01-01",
        "raw_version_payload": {
            "requested_date": "2024-01-01",
            "date_filter": "DATE_VERSION",
            "matching_consulted_id": "LEGITEXT000087654321",
        },
    }

    result = assess_temporal_applicability(source)

    assert result["applicable"] is False
    assert "ne prouvent pas à elles seules" in result["reason"]


def test_explicit_validity_interval_must_contain_requested_date():
    source = {
        "source_type": "LEGIFRANCE_LODA",
        "document_kind": "DECREE",
        "requested_effective_date": "2024-01-01",
        "valid_from": "2023-01-01",
        "valid_to": "2023-12-31",
    }

    result = assess_temporal_applicability(source)

    assert result["applicable"] is False
    assert "extérieure" in result["reason"]


def test_unproven_version_is_returned_as_a_visible_temporal_reservation():
    source = {
        "source_type": "LEGIFRANCE_API",
        "document_kind": "CODE",
        "source_id": "LEGIARTI000012345678",
        "title": "Code général de la fonction publique — article L. 1",
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "official_source": True,
        "analysis_eligible": True,
        "public_service_scope": "FPT",
        "citation_integrity": {"valid": True},
        "content_kind": "FULL_TEXT",
        "text": "Disposition légale suffisamment longue pour être analysée.",
        "excerpt": "Disposition légale suffisamment longue pour être analysée.",
    }

    result = validate_claim_evidence({"claims": []}, [source])

    assert len(result["temporal_reservations"]) == 1
    assert "Code général de la fonction publique" in result["temporal_reservations"][0]["source_title"]
    assert "Date de référence absente" in result["temporal_reservations"][0]["reason"]


def test_historically_applicable_corpus_source_passes_the_orchestrator_ai_temporal_gate():
    from app.orchestrator import _ai_source_temporally_eligible

    assert _ai_source_temporally_eligible({
        "temporal_status": "IN_FORCE_ON_FACTS_DATE",
    }) is True


def test_incomplete_temporal_scope_is_only_general_information_when_explicitly_allowed():
    from app.orchestrator import _ai_source_temporally_eligible

    assert _ai_source_temporally_eligible({
        "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
    }) is False
    assert _ai_source_temporally_eligible({
        "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
        "general_info_eligible": True,
    }) is True



def test_temporal_reservations_are_rendered_in_the_final_answer_body():
    from app.orchestrator import _append_temporal_reservations_to_answer

    missing = [
        "Réserve temporelle — Décret relatif aux agents : la version a été retrouvée, mais son entrée en vigueur reste à vérifier.",
        "Réserve temporelle — Décret relatif aux agents : la version a été retrouvée, mais son entrée en vigueur reste à vérifier.",
        "Une autre information manquante.",
    ]

    answer = _append_temporal_reservations_to_answer(
        "La règle générale est présentée ici. [source:LEGIARTI000012345678]",
        missing,
    )

    assert "Réserves temporelles — vérification incomplète :" in answer
    assert "Décret relatif aux agents" in answer
    assert answer.count("Décret relatif aux agents") == 1
    assert "Une autre information manquante" not in answer



def test_retrieved_version_alone_is_not_eligible_as_ai_legal_evidence():
    from app.orchestrator import _ai_source_temporally_eligible

    assert _ai_source_temporally_eligible({
        "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
    }) is False
    assert _ai_source_temporally_eligible({
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    }) is True
