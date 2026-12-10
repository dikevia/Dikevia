from pathlib import Path

import pytest

from app.dossiers import build_dossier_content, validate_dossier_content

ROOT = Path(__file__).parents[2]


def test_dossier_compiles_user_exchanges_assistant_answers_and_verified_sources_without_inventing_facts():
    content = build_dossier_content(
        {"title": "Congé annuel"},
        [
            {"role": "user", "content": "Mon employeur refuse mes congés du 3 au 10 juin.",
             "metadata": '{"employer":"NATIONAL","facts_date":"2026-06-03"}'},
            {"role": "assistant", "content": "Analyse à vérifier.", "metadata": {
                "verification_status": "PARTIELLEMENT_VERIFIE",
                "sources": [{"title": "CGFP article L. 621-1", "source_id": "LEGIARTI123", "official_url": "https://www.legifrance.gouv.fr"}],
                "missing_information": ["Vérifier la délibération locale."]}},
        ],
    )
    assert "Mon employeur refuse" in content["facts_summary"]
    assert content["legal_analyses"][0]["verification_status"] == "PARTIELLEMENT_VERIFIE"
    assert content["legal_sources"][0]["source_id"] == "LEGIARTI123"
    assert content["points_to_verify"] == ["Vérifier la délibération locale."]
    assert content["status"] == "BROUILLON_A_VALIDER"
    content["instance_preparation"] = "Instance : CST\\nObjet : consultation du CST"
    assert validate_dossier_content(content)["instance_preparation"].startswith("Instance : CST")
    assert "ne vaut ni validation juridique" in content["warning"]


def test_dossier_content_validation_limits_fields_and_status():
    base = build_dossier_content({"title": "Test"}, [{"role": "user", "content": "Question"}])
    assert validate_dossier_content(base)["title"] == "Test"
    bad = dict(base, status="APPROUVE_PAR_IA")
    with pytest.raises(ValueError):
        validate_dossier_content(bad)
    bad = dict(base, facts_summary="x" * 20001)
    with pytest.raises(ValueError):
        validate_dossier_content(bad)
    bad = dict(base, instance_preparation="x" * 20001)
    with pytest.raises(ValueError):
        validate_dossier_content(bad)


def test_dossier_migration_enforces_owner_and_tenant_rls_and_has_rollback():
    sql = (ROOT / "database/migrations/013_legal_dossiers.sql").read_text()
    assert "ALTER TABLE legal_dossiers FORCE ROW LEVEL SECURITY" in sql
    assert "app.current_org_id" in sql and "app.current_user_id" in sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON legal_dossiers TO cfdt_juris_app" in sql
    assert (ROOT / "database/migrations/rollback/013_legal_dossiers.down.sql").exists()


def test_dossier_routes_are_authenticated_tenant_routes():
    from app.main import app
    paths = {r.path for r in app.routes if hasattr(r, "path")}
    assert "/api/v1/chat/conversations/{conversation_id}/dossier" in paths
    assert "/api/v1/chat/conversations/{conversation_id}/dossier/pdf" in paths
    update_route = next(r for r in app.routes if getattr(r, "path", None) == "/api/v1/chat/conversations/{conversation_id}/dossier" and "PUT" in getattr(r, "methods", set()))
    import inspect
    source = inspect.getsource(update_route.endpoint)
    assert '"legal_analyses"' not in source or "editable =" in source
    assert '"legal_sources"' not in source or "editable =" in source


def test_frontend_exposes_dossier_build_edit_save_and_print_actions():
    html = (ROOT / "frontend/index.html").read_text()
    for item in ("buildDossier", "saveDossier", "printDossier", "dossierFacts", "dossierSources", "dossierInstancePreparation", "instance_preparation", "latestInstancePreparation=null", "startNewChat();\n setView('ask')", "activeConversationId!==id", "/dossier/pdf", "responseType==='blob'"):
        assert item in html
    assert "localStorage" not in html



def test_dossier_persists_local_source_collectivity_and_validation_fields():
    main_source = (ROOT / "backend/app/main.py").read_text()
    html = (ROOT / "frontend/index.html").read_text()
    for field in ("collectivity", "local_document_type", "validation_status", "effective_from", "effective_to"):
        assert f'"{field}"' in main_source
    assert "x.collectivity" in html
    assert "x.local_document_type" in html
    assert "x.validation_status" in html



def test_server_pdf_export_renders_dossier_without_losing_legal_caveats():
    from pypdf import PdfReader
    from io import BytesIO
    from app.dossier_pdf import render_legal_dossier_pdf

    content = build_dossier_content(
        {"title": "Dossier congés"},
        [
            {"role": "user", "content": "Refus de congés les 3 et 4 juin."},
            {"role": "assistant", "content": "Analyse à contrôler.",
             "metadata": {"verification_status": "NON_VERIFIE",
                          "sources": [{"title": "CGFP L. 621-1",
                                       "official_url": "https://www.legifrance.gouv.fr"}]}},
        ],
    )
    pdf = render_legal_dossier_pdf(content, "test-dossier")
    assert pdf.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(pdf))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Dossier congés" in extracted
    assert "NON_VERIFIE" in extracted
    assert "ne vaut ni validation juridique" in extracted
    assert "CGFP L. 621-1" in extracted
    content["instance_preparation"] = "Instance : F3SCT\\nObjet : DUERP et programme annuel"
    instance_pdf = render_legal_dossier_pdf(content, "test-instance-dossier")
    instance_text = "\\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(instance_pdf)).pages)
    assert "Préparation de l’instance" in instance_text
    assert "DUERP et programme annuel" in instance_text


def test_dossier_pdf_route_is_authenticated_and_private():
    from app.main import app
    route = next(
        r for r in app.routes
        if getattr(r, "path", None) == "/api/v1/chat/conversations/{conversation_id}/dossier/pdf"
    )
    import inspect
    source = inspect.getsource(route.endpoint)
    assert "organization_id=$2::uuid AND user_id=$3::uuid" in source
    assert "application/pdf" in source
    assert "Cache-Control" in source


def test_temporal_reservations_survive_dossier_assembly_and_pdf_export():
    from io import BytesIO
    from pypdf import PdfReader
    from app.dossier_pdf import render_legal_dossier_pdf

    temporal_reservation = (
        "Réserve temporelle — Décret relatif aux agents : "
        "La version applicable à la date des faits n'est pas établie."
    )
    content = build_dossier_content(
        {"title": "Dossier avec réserve temporelle"},
        [
            {"role": "user", "content": "Ma situation date de 2024."},
            {"role": "assistant", "content": "Analyse partielle.",
             "metadata": {
                 "verification_status": "PARTIELLEMENT_VERIFIE",
                 "missing_information": [temporal_reservation],
                 "sources": [{"title": "Décret relatif aux agents",
                              "source_id": "LEGITEXT000000000001"}],
             }},
        ],
    )

    assert temporal_reservation in content["points_to_verify"]
    pdf = render_legal_dossier_pdf(content, "temporal-test")
    extracted = "\\n".join(
        page.extract_text() or ""
        for page in PdfReader(BytesIO(pdf)).pages
    )
    assert temporal_reservation in extracted


def test_structured_review_distinguishes_declared_facts_date_from_message_timestamp():
    messages = [
        {"role": "user", "content": "Je rapporte un refus.",
         "created_at": "2026-12-07T09:00:00+00:00",
         "metadata": {"facts_date": "2026-11-18"}},
        {"role": "user", "content": "J'ai reçu une réponse.",
         "created_at": "2026-12-07T09:10:00+00:00",
         "metadata": {"facts_date": "2026-02-31"}},
    ]
    ordinary = build_dossier_content({"title": "Test"}, messages)
    reviewed = build_dossier_content({"title": "Test"}, messages, structured_review=True)
    assert "date des faits déclarée : 2026-11-18" in reviewed["chronology"]
    assert "date du message (pas celle des faits) : 2026-12-07" in reviewed["chronology"]
    assert "date des faits déclarée : non précisée" in reviewed["chronology"]
    assert "date des faits déclarée" not in ordinary["chronology"]
    assert ordinary["facts_summary"] == reviewed["facts_summary"]
    assert reviewed["status"] == "BROUILLON_A_VALIDER"
    validate_dossier_content(reviewed)


def test_structured_review_matches_only_same_turn_and_never_promotes_citations():
    messages = [
        {"role": "user", "content": "Question A"},
        {"role": "assistant", "content": "Passage [source:article-a]",
         "metadata": {"verification_status": "PARTIELLEMENT_VERIFIE",
                      "sources": [{"source_id": "article-a", "source_version_id": "version-1",
                                   "temporal_status": "TEMPORAL_SCOPE_INCOMPLETE",
                                   "full_text": "synthetic raw source text"}]}},
        {"role": "user", "content": "Question B"},
        {"role": "assistant", "content": "Passage [source:article-a] [source:article-b]",
         "metadata": {"verification_status": "NON_VERIFIE",
                      "sources": [{"source_id": "article-b"}, {"source_id": "article-b"}],
                      "missing_information": ["Confirmer la notification."]}},
    ]
    reviewed = build_dossier_content({}, messages, structured_review=True)
    ledger = reviewed["documents_and_evidence"]
    assert "Analyse 1 / dernier échange utilisateur 1" in ledger
    assert "Analyse 2 / dernier échange utilisateur 2" in ledger
    assert "version : version-1" in ledger
    assert "TEMPORAL_SCOPE_INCOMPLETE" in ledger
    assert "article-a — référence absente des sources de cette analyse" in ledger
    assert "article-b — plusieurs enregistrements" in ledger
    assert "À vérifier : Confirmer la notification." in ledger
    assert "synthetic raw source text" not in ledger
    assert "non revérifiés" in ledger
    assert reviewed["status"] == "BROUILLON_A_VALIDER"
    assert reviewed["legal_analyses"][1]["verification_status"] == "NON_VERIFIE"


def test_structured_review_ledger_is_bounded_and_reports_omitted_entries():
    reviewed = build_dossier_content({}, [
        {"role": "assistant", "content": "Analyse",
         "metadata": {"missing_information": ["x" * 9800]}},
    ], structured_review=True)
    ledger = reviewed["documents_and_evidence"]
    assert len(ledger) <= 10_000
    assert "Registre incomplet" in ledger
    validate_dossier_content(reviewed)


def test_claim_review_links_bind_only_final_unique_public_propositions():
    from app.orchestrator import _public_claim_review_links, _render_integrated_claims

    claim = {"source_id": "public-1", "text": "Proposition synthétique de test.", "quote": "Passage synthétique."}
    answer, _ = _render_integrated_claims([claim])
    source = {
        "source_id": "public-1", "source_key": "JUSTICE_ADMIN_OPEN_DATA",
        "source_type": "OTHER_OFFICIAL", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "source_license_name": "Licence Ouverte 2.0",
        "source_full_text_ingestion_allowed": True, "document_kind": "ADMIN_CASELAW",
        "content_kind": "FULL_TEXT", "version_id": "synthetic",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "excerpt": claim["quote"],
    }
    links = _public_claim_review_links(answer, [claim], [source])
    assert links == [{"start": 0, "end": len(answer), "source_ids": ["public-1"],
                      "displayed_excerpt_matches_quote": True}]
    assert not _public_claim_review_links(answer + answer, [claim], [source])
    assert not _public_claim_review_links(answer, [claim], [source, source])
    assert not _public_claim_review_links(answer, [claim], [{**source, "private_test_only": True}])
    assert not _public_claim_review_links(answer, [claim], [{**source, "claim_eligible": False}])
    assert not _public_claim_review_links(answer, [claim], [{**source, "source_key": "LOCAL"}])

    message = {"role": "assistant", "content": answer, "metadata": {
        "verification_status": "PARTIELLEMENT_VERIFIE", "legal_verification_status": "CONDITIONNEL",
        "sources": [source], "claim_review_links": links,
    }}
    dossier = build_dossier_content({}, [message], structured_review=True)
    ledger = dossier["documents_and_evidence"]
    assert "statut enregistré : CONDITIONNEL" in ledger
    assert "Proposition issue de la réponse : " + answer in ledger
    assert "Faits à établir et objections éventuelles : à instruire" in ledger
    assert dossier["status"] == "BROUILLON_A_VALIDER"
    validate_dossier_content(dossier)

    for bad_link in ({**links[0], "end": len(answer) + 1}, {**links[0], "source_ids": ["different"]}):
        bad = {**message, "metadata": {**message["metadata"], "claim_review_links": [bad_link]}}
        assert "Proposition issue de la réponse" not in build_dossier_content(
            {}, [bad], structured_review=True)["documents_and_evidence"]


def test_structured_review_exposes_only_exact_anchored_public_passage():
    quote = "Passage public synthétique."
    answer = "Proposition conditionnelle. [source:public-1]"
    digest = "a" * 64
    source = {
        "source_id": "public-1", "source_type": "LEGIFRANCE_LEGI",
        "source_status": "OFFICIAL_XML_IMPORTED", "content_kind": "FULL_TEXT",
        "version_id": "version-1", "text_sha256": digest, "excerpt": quote,
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "evidence_anchor": {
            "status": "LITERAL_ANCHOR", "scope": "DISPLAYED_EXCERPT_IN_STORED_TEXT",
            "offset_unit": "UNICODE_CODE_POINT", "version_id": "version-1",
            "text_sha256": digest, "spans": [{"start": 10, "end": 10 + len(quote)}],
        },
    }
    link = {"start": 0, "end": len(answer), "source_ids": ["public-1"],
            "displayed_excerpt_matches_quote": True}

    def ledger(record, review_link=link):
        message = {"role": "assistant", "content": answer, "metadata": {
            "verification_status": "PARTIELLEMENT_VERIFIE",
            "sources": [record], "claim_review_links": [review_link],
        }}
        dossier = build_dossier_content({}, [message], structured_review=True)
        validate_dossier_content(dossier)
        assert dossier["status"] == "BROUILLON_A_VALIDER"
        return dossier["documents_and_evidence"]

    assert "Extrait public enregistré (non revérifié) : « " + quote + " »" in ledger(source)
    assert "Repère dans la version version-1" in ledger(source)
    for record in (
        {**source, "version_id": "other"},
        {**source, "text_sha256": "b" * 64},
        {**source, "source_type": "PERSONAL_DOCUMENT"},
        {**source, "claim_eligible": False},
        {**source, "private_test_only": True},
        {**source, "excerpt": quote + " modifié"},
        {**source, "evidence_anchor": {**source["evidence_anchor"], "status": "AMBIGUOUS_LITERAL"}},
    ):
        assert "Extrait public enregistré" not in ledger(record)
    assert "Extrait public enregistré" not in ledger(
        source, {**link, "displayed_excerpt_matches_quote": False}
    )


def test_structured_review_prepares_action_plan_from_recorded_gaps_only():
    messages = [
        {"role": "user", "content": "Mon entretien professionnel est contesté."},
        {"role": "assistant", "content": "Analyse partielle.", "metadata": {
            "missing_information": ["Confirmer la date de notification.", "Retrouver le compte rendu."]}},
        {"role": "assistant", "content": "Nouvelle analyse.", "metadata": {
            "missing_information": ["Confirmer la date de notification."]}},
    ]
    reviewed = build_dossier_content({}, messages, structured_review=True)
    plan = reviewed["action_plan"]
    assert plan.count("Confirmer la date de notification.") == 1
    assert "Retrouver le compte rendu." in plan
    assert "vérifier s'ils ont déjà été résolus" in plan
    assert "avec le référent compétent" in plan
    assert reviewed["status"] == "BROUILLON_A_VALIDER"
    validate_dossier_content(reviewed)
    assert "Plan de travail syndical" not in build_dossier_content({}, messages)["action_plan"]


def test_structured_review_never_truncates_a_proposition_block():
    answer = "Proposition à contrôler. [source:ref]"
    link = {"start": 0, "end": len(answer), "source_ids": ["ref"],
            "displayed_excerpt_matches_quote": False}
    messages = [
        {"role": "assistant", "content": "Analyse antérieure.",
         "metadata": {"missing_information": ["x" * 9300]}},
        {"role": "assistant", "content": answer,
         "metadata": {"verification_status": "PARTIELLEMENT_VERIFIE",
                      "sources": [{"source_id": "ref"}], "claim_review_links": [link]}},
    ]
    reviewed = build_dossier_content({}, messages, structured_review=True)
    ledger = reviewed["documents_and_evidence"]
    assert "Registre incomplet" in ledger
    if "Proposition issue de la réponse" in ledger:
        assert "Références de cette réponse : ref" in ledger
        assert "Faits à établir et objections éventuelles" in ledger
    assert len(ledger) <= 10000
    assert len(reviewed["action_plan"]) <= 10000
    validate_dossier_content(reviewed)


def test_structured_review_distinguishes_cited_private_exhibits_from_legal_authorities():
    messages = [
        {"role": "user", "content": "Je conteste la décision."},
        {"role": "assistant", "content": "Décision rapportée [source:private-a] et règle [source:public-a].",
         "metadata": {"verification_status": "PARTIELLEMENT_VERIFIE", "sources": [
             {"source_id": "private-a", "source_type": "PERSONAL_DOCUMENT",
              "extraction_status": "OCR_EXTRACTED", "excerpt": "contenu privé de test"},
             {"source_id": "public-a", "source_type": "LEGIFRANCE_LEGI",
              "source_version_id": "version-public"},
             {"source_id": "private-unused", "source_type": "PERSONAL_DOCUMENT",
              "extraction_status": "EXTRACTED"},
         ]}},
        {"role": "assistant", "content": "Autre analyse [source:private-a].",
         "metadata": {"sources": []}},
    ]
    reviewed = build_dossier_content({}, messages, structured_review=True)
    ledger = reviewed["documents_and_evidence"]
    assert "private-a — pièce documentaire citée dans cette analyse" in ledger
    assert "extraction enregistrée : OCR_EXTRACTED" in ledger
    assert "Rattachement factuel à confirmer sur l'original" in ledger
    assert "public-a — référence retrouvée dans les métadonnées ; version : version-public" in ledger
    assert "private-a — référence absente des sources de cette analyse" in ledger
    assert "private-unused" not in ledger
    assert "contenu privé de test" not in ledger
    assert reviewed["status"] == "BROUILLON_A_VALIDER"
    validate_dossier_content(reviewed)


def test_structured_review_exposes_only_exact_recorded_condition():
    from app.orchestrator import _public_claim_review_links, _render_integrated_claims

    condition = "la notification écrite est établie"
    claim = {"source_id": "public-1", "text": f"Si {condition}, le délai doit être examiné.",
             "quote": "Passage synthétique de test.", "condition": condition}
    answer, _ = _render_integrated_claims([claim])
    source = {
        "source_id": "public-1", "source_key": "JUSTICE_ADMIN_OPEN_DATA",
        "source_type": "OTHER_OFFICIAL", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "source_license_name": "Licence Ouverte 2.0",
        "source_full_text_ingestion_allowed": True, "document_kind": "ADMIN_CASELAW",
        "content_kind": "FULL_TEXT", "version_id": "synthetic",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "excerpt": claim["quote"],
    }
    objection = {**claim, "defense_role": "OBJECTION_POSSIBLE"}
    unlabeled_answer = answer
    answer, _ = _render_integrated_claims([objection])
    assert answer.startswith("Objection éventuelle (non attribuée à l’administration) — Hypothèse conditionnelle — Si ")
    links = _public_claim_review_links(answer, [objection], [source])
    assert len(links) == 1
    assert links[0]["defense_role"] == "OBJECTION_POSSIBLE"
    for invalid_role in ("CERTAIN", [], None):
        assert "defense_role" not in _public_claim_review_links(
            unlabeled_answer, [{**claim, "defense_role": invalid_role}], [source]
        )[0]
    assert not _public_claim_review_links(answer, [{**claim, "defense_role": "MOYEN"}], [
        {**source, "citation_integrity": {"valid": True, "text_hash_verified": False}}
    ])
    span = links[0]["condition_span"]
    assert answer[span["start"]:span["end"]] == condition
    assert "condition_span" not in _public_claim_review_links(
        answer, [{**objection, "condition": "autre condition"}], [source]
    )[0]
    message = {"role": "assistant", "content": answer, "metadata": {
        "legal_verification_status": "CONDITIONNEL",
        "verification_status": "PARTIELLEMENT_VERIFIE",
        "sources": [source], "claim_review_links": links,
    }}
    reviewed = build_dossier_content({}, [message], structured_review=True)
    ledger = reviewed["documents_and_evidence"]
    assert f"Condition explicite à confronter aux pièces originales : {condition}" in ledger
    assert "Réalisation non établie par ce registre." in ledger
    assert "objection éventuelle, non attribuée" in ledger
    legacy_links = _public_claim_review_links(unlabeled_answer, [claim], [source])
    legacy_message = {**message, "content": unlabeled_answer,
                      "metadata": {**message["metadata"], "claim_review_links": legacy_links}}
    assert f"Condition explicite à confronter aux pièces originales : {condition}" in build_dossier_content(
        {}, [legacy_message], structured_review=True)["documents_and_evidence"]
    assert "Ne vaut pas validation de la stratégie." in ledger
    for invalid_role in ("CERTAIN", [], None):
        bad = {**message, "metadata": {**message["metadata"],
               "claim_review_links": [{**links[0], "defense_role": invalid_role}]}}
        assert "Fonction argumentative proposée" not in build_dossier_content(
            {}, [bad], structured_review=True)["documents_and_evidence"]
    validate_dossier_content(reviewed)
    for wrong in ({**span, "start": span["start"] + 1}, {**span, "end": len(answer) + 1},
                  {**span, "start": True}):
        bad = {**message, "metadata": {**message["metadata"],
               "claim_review_links": [{**links[0], "condition_span": wrong}]}}
        assert "Condition explicite à confronter" not in build_dossier_content(
            {}, [bad], structured_review=True)["documents_and_evidence"]


def test_rendered_defense_roles_are_explicit_and_never_inferred():
    from app.orchestrator import _render_integrated_claims

    claim = {"source_id": "public-1", "text": "Proposition synthétique de test."}
    for role, prefix in (
        ("MOYEN", "Moyen de défense à examiner — "),
        ("OBJECTION_POSSIBLE", "Objection éventuelle (non attribuée à l’administration) — "),
        ("REPONSE_POSSIBLE", "Réponse envisageable à une objection — "),
        ("CERTAIN", ""),
        (None, ""),
        ([], ""),
    ):
        answer, _ = _render_integrated_claims([{**claim, "defense_role": role}])
        assert answer == prefix + claim["text"] + " [source:public-1]"


def test_structured_review_preserves_reported_period_and_partial_bounds():
    messages = [
        {"role": "user", "content": "Je rapporte une période passée.",
         "metadata": {"facts_start_date": "2026-03-01", "facts_end_date": "2026-04-15"}},
        {"role": "user", "content": "La seconde situation se poursuit.",
         "metadata": {"facts_start_date": "2026-05-01", "situation_ongoing": True}},
        {"role": "user", "content": "Je connais seulement la date de fin.",
         "metadata": {"facts_end_date": "2026-06-11"}},
        {"role": "user", "content": "La période doit être clarifiée.",
         "metadata": {"facts_start_date": "2026-10-01", "facts_end_date": "2026-03-01"}},
        {"role": "user", "content": "Le formulaire conserve la date déjà renseignée.",
         "metadata": {"facts_date": "2026-07-01", "facts_end_date": "2026-07-03"}},
        {"role": "user", "content": "Je précise les deux bornes et une date distincte.",
         "metadata": {"facts_date": "2026-08-03", "facts_start_date": "2026-08-01", "facts_end_date": "2026-08-06"}},
    ]
    content = build_dossier_content({"title": "Test"}, messages, structured_review=True)
    chronology = content["chronology"]
    assert "période des faits déclarée : début 2026-03-01, fin 2026-04-15" in chronology
    assert "période déclarée en cours, début : 2026-05-01" in chronology
    assert "période des faits déclarée : début non précisé, fin 2026-06-11" in chronology
    assert chronology.count("dates des faits déclarées incohérentes") == 1
    assert "période des faits déclarée : début 2026-07-01, fin 2026-07-03" in chronology
    assert "fin 2026-08-06 ; date également renseignée : 2026-08-03" in chronology
    assert chronology.count("Éléments rapportés, non constatés") == len(messages)
    validate_dossier_content(content)


def test_dossier_export_keeps_distinct_snapshots_and_the_status_of_each_exchange():
    from io import BytesIO
    from pypdf import PdfReader
    from app.dossier_pdf import render_legal_dossier_pdf

    original = {"source_id": "ref-test", "title": "Pièce de recette", "version_id": "v1"}
    amended = {**original, "version_id": "v2"}
    messages = [
        {"role": "assistant", "content": "Première analyse.", "metadata": {
            "verification_status": "VERIFIE", "legal_verification_status": "CONDITIONNEL",
            "sources": [original, original]}},
        {"role": "assistant", "content": "Seconde analyse.", "metadata": {
            "legal_verification_status": "INCONNU", "sources": [amended, original]}},
    ]
    content = build_dossier_content({}, messages)
    assert content["legal_sources"] == [original, amended]
    assert [a["source_numbers"] for a in content["legal_analyses"]] == [[1], [2, 1]]
    assert [a["verification_status"] for a in content["legal_analyses"]] == ["CONDITIONNEL", "NON_VERIFIE"]
    pdf = PdfReader(BytesIO(render_legal_dossier_pdf(content)))
    text = "\n".join(page.extract_text() for page in pdf.pages)
    for expected in ("CONDITIONNEL", "Version v1", "Version v2", "2, 1"):
        assert expected in text


def test_union_worksheets_keep_the_role_and_source_of_each_review_item():
    from app.dossiers import WORKSHEET_FIELDS, dossier_followups, with_union_worksheets
    answer = "  Hypothèse à instruire. [source:pub]\nPièce mentionnée. [source:piece]"
    end = answer.index("\n")
    meta = {"legal_verification_status": "CONDITIONNEL",
            "sources": [{"source_id": "pub", "title": "Source synthétique"},
                        {"source_id": "piece", "source_type": "PERSONAL_DOCUMENT",
                         "excerpt": "Passage confidentiel", "extraction_status": "EXTRACTED"}],
            "claim_review_links": [{"start": 2, "end": end, "source_ids": ["pub"],
                                    "defense_role": "OBJECTION_POSSIBLE"}],
            "missing_information": ["Information confidentielle à contrôler."]}
    message = {"role": "assistant", "content": answer, "metadata": meta}
    legacy = build_dossier_content({}, [message])
    assert not set(WORKSHEET_FIELDS).intersection(legacy)
    active = build_dossier_content({}, [message], union_workspace=True)
    assert "Pièce citée à retrouver dans l’analyse 1 · piece · EXTRACTED" in active["evidence_comparison"]
    assert "Passage confidentiel" not in active["evidence_comparison"]
    assert "Analyse 1 · CONDITIONNEL · objection éventuelle, non attribuée" in active["defense_matrix"]
    assert f"caractères 0 à {end-2}" in active["defense_matrix"]
    for change in ({"sources": []}, {"sources": meta["sources"] * 2}, {"legal_verification_status": "NON_VERIFIE"},
                   {"claim_review_links": [{**meta["claim_review_links"][0], "end": 7}]}):
        without = build_dossier_content({}, [{**message, "metadata": {**meta, **change}}], union_workspace=True)
        assert "Analyse 1 ·" not in without["defense_matrix"]
    assert active["working_draft"] == ""
    steps = dossier_followups(active)
    assert steps[0]["label"] == "Revoir les pièces manquantes"
    assert all("confidentiel" not in str(step) and "source:" not in str(step) for step in steps)
    edited = {**active, "defense_matrix": "", "working_draft": "Projet du représentant."}
    assert with_union_worksheets(edited, True) == edited
    assert with_union_worksheets(edited, False) == edited
    assert not set(WORKSHEET_FIELDS).intersection(with_union_worksheets({**legacy, "status": "CLOTURE"}, True))
    assert not dossier_followups({**active, "status": "VALIDE_HUMAINEMENT"})
    validate_dossier_content(active)
    with pytest.raises(ValueError):
        validate_dossier_content({**active, "working_draft": "x" * 10001})


def test_union_workspace_pdf_preserves_working_notes_and_original_status():
    from io import BytesIO
    from pypdf import PdfReader
    from app.dossier_pdf import render_legal_dossier_pdf
    dossier = build_dossier_content({}, [], union_workspace=True)
    dossier.update(evidence_comparison="Point contesté A / B", defense_matrix="Objection à instruire",
                   working_draft="Projet à relire <agent>")
    pdf = PdfReader(BytesIO(render_legal_dossier_pdf(dossier)))
    text = "\n".join(page.extract_text() for page in pdf.pages)
    for expected in ("Point contesté A / B", "Objection à instruire", "Projet à relire <agent>", "BROUILLON_A_VALIDER"):
        assert expected in text


def test_union_followups_offer_procedure_and_contradictory_case_law_without_private_notes():
    from app.dossiers import dossier_followups

    dossier = {"status": "EN_REVISION", "legal_analyses": [{"answer": "Analyse privée"}],
               "working_draft": "Projet privé", "defense_matrix": "Moyen privé"}
    steps = {step["label"]: step["question"] for step in dossier_followups(dossier)}
    assert "point de départ est incertain" in steps["Vérifier la procédure et les délais"]
    assert "contredire notre argumentaire" in steps["Comparer les jurisprudences"]
    assert "privé" not in str(steps)
    empty = dossier_followups({"status": "BROUILLON_A_VALIDER"})
    assert [step["label"] for step in empty] == ["Préparer un écrit"]
    assert dossier_followups({**dossier, "status": "CLOTURE"}) == []


@pytest.mark.parametrize("structured_review,union_workspace", [(True, False), (False, True)])
def test_large_dossier_review_preserves_complete_blocks_and_original_questions(
    structured_review, union_workspace,
):
    questions = [f"Déclaration {i} : " + "x" * 4500 + f" FIN-{i}" for i in range(5)]
    messages = [
        {"role": "user", "content": question, "created_at": "2026-12-10",
         "metadata": {"facts_date": "2026-11-18"}}
        for question in questions
    ]
    content = build_dossier_content(
        {}, messages, structured_review=structured_review, union_workspace=union_workspace,
    )
    assert content["questions"] == questions
    assert content["conversation_message_count"] == 5
    chronology = content["chronology"]
    summary = content["facts_summary"]
    assert "date des faits déclarée : 2026-11-18" in chronology
    assert "date du message (pas celle des faits)" in chronology
    assert "Chronologie incomplète" in chronology
    assert "Résumé incomplet" in summary
    for field in (chronology, summary):
        assert len(field) <= 20_000
        assert questions[0] in field
        for question in questions:
            if question.split(":")[0] in field:
                assert question in field
        assert questions[-1] not in field
    assert validate_dossier_content(content)["questions"] == questions


def test_single_oversized_review_block_is_not_partially_reproduced():
    question = "Déclaration longue : " + "x" * 21_000
    content = build_dossier_content(
        {}, [{"role": "user", "content": question}], structured_review=True,
    )
    assert content["chronology"].startswith("Chronologie incomplète")
    assert content["facts_summary"].startswith("Résumé incomplet")
    assert "Déclaration longue" not in content["chronology"]
    assert "Déclaration longue" not in content["facts_summary"]
    assert validate_dossier_content(content)["questions"] == [question]


def test_refresh_dossier_appends_exchange_records_without_overwriting_syndicate_work():
    from app.dossiers import refresh_dossier_content

    first = [
        {"role": "user", "content": "Première déclaration"},
        {"role": "assistant", "content": "Première analyse", "metadata": {
            "verification_status": "CONDITIONNEL",
            "sources": [{"source_id": "S1", "title": "Source A"}],
            "missing_information": ["Pièce A"],
        }},
    ]
    newer = first + [
        {"role": "user", "content": "Précision"},
        {"role": "assistant", "content": "Analyse complémentaire", "metadata": {
            "verification_status": "NON_VERIFIE",
            "sources": [{"source_id": "S1", "title": "Source A"},
                        {"source_id": "S2", "title": "Source B"}],
            "missing_information": ["Pièce B"],
        }},
    ]
    saved = build_dossier_content({}, first, union_workspace=True)
    manual = {"chronology": "Chronologie relue", "facts_summary": "Résumé corrigé",
              "working_draft": "Projet de courrier", "defense_matrix": "Moyen à relire",
              "documents_and_evidence": "Inventaire des pièces", "action_plan": "Mon plan",
              "conclusion": "Conclusion du représentant"}
    saved.update(manual)
    result = refresh_dossier_content(saved, build_dossier_content({}, newer))
    assert all(result[key] == value for key, value in manual.items())
    assert result["questions"] == ["Première déclaration", "Précision"]
    assert result["legal_analyses"][0] == saved["legal_analyses"][0]
    assert result["legal_analyses"][1]["verification_status"] == "NON_VERIFIE"
    assert result["legal_analyses"][1]["source_numbers"] == [1, 2]
    assert result["points_to_verify"] == ["Pièce A", "Pièce B"]
    assert result["conversation_message_count"] == 4
    assert "restent à relire" in result["warning"]
    assert saved["conversation_message_count"] == 2
    assert refresh_dossier_content(result, build_dossier_content({}, newer)) is result


@pytest.mark.parametrize("reason", ["closed", "validated", "missing_history", "changed_analysis", "same_count_changed"])
def test_refresh_dossier_refuses_finalized_or_incompatible_history(reason):
    from app.dossiers import refresh_dossier_content

    first = [{"role": "user", "content": "Déclaration"},
             {"role": "assistant", "content": "Analyse originale"}]
    saved = build_dossier_content({}, first)
    current = build_dossier_content({}, first + [{"role": "user", "content": "Suite"}])
    if reason == "closed":
        saved["status"] = "CLOTURE"
    elif reason == "validated":
        saved["status"] = "VALIDE_HUMAINEMENT"
    elif reason == "missing_history":
        current = build_dossier_content({}, first[:1])
    elif reason == "changed_analysis":
        current["legal_analyses"][0]["answer"] = "Analyse modifiée"
    else:
        current["conversation_message_count"] = saved["conversation_message_count"]
    with pytest.raises(ValueError):
        refresh_dossier_content(saved, current)
