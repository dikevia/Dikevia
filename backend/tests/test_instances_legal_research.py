from datetime import date

import pytest

from app.instances import prepare_instance_with_legal_sources


class FakeLegifrance:
    configured = True

    def __init__(self):
        self.code_queries = []
        self.regulatory_queries = []

    async def search_code_articles(self, query, effective_date):
        self.code_queries.append((query, effective_date))
        return [{
            "source_type": "LEGIFRANCE_API",
            "source_id": "LEGIARTI000000000001",
            "article": "L123-1",
            "title": "Code général de la fonction publique — L123-1",
            "text": "Dispositions applicables aux agents publics. " * 8,
            "excerpt": "Dispositions applicables aux agents publics.",
            "effective_date_requested": effective_date.isoformat(),
            "official_source": True,
            "source_url": "https://www.legifrance.gouv.fr/",
        }]

    async def search_regulatory_texts(self, query, effective_date, limit=10):
        self.regulatory_queries.append((query, effective_date, limit))
        return [{
            "source_type": "LEGIFRANCE_LODA",
            "source_id": "LEGITEXT000000000001",
            "title": "Décret relatif aux instances territoriales",
            "official_number": "2021-571",
            "excerpt": "Dispositions réglementaires relatives aux instances.",
            "full_text": "Dispositions réglementaires relatives aux instances. " * 8,
            "official_url": "https://www.legifrance.gouv.fr/loda/id/LEGITEXT000000000001",
            "version_status": "UNKNOWN",
            "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
        }]


class FakeCaseLaw:
    def __init__(self):
        self.queries = []

    async def search(self, query, effective_date):
        self.queries.append((query, effective_date))
        return [{
            "source_type": "LEGIFRANCE_CETAT_SEARCH",
            "source_id": "CETATEXT000000000001",
            "title": "Décision administrative relative au dialogue social",
            "decision_date": "2024-01-15",
            "excerpt": "Extrait de la décision.",
            "full_text_retrieved": False,
            "official_source": True,
            "source_url": "https://www.legifrance.gouv.fr/search/cetat",
        }]


@pytest.mark.asyncio
async def test_instance_preparation_reuses_all_three_existing_piste_search_families():
    legal = FakeLegifrance()
    case_law = FakeCaseLaw()
    effective_date = date(2026, 11, 27)

    result = await prepare_instance_with_legal_sources(
        "CST",
        "Organisation du travail et conditions de travail",
        legifrance_connector=legal,
        case_law_connector=case_law,
        effective_date=effective_date,
    )

    assert result["legal_conclusion"] is False
    assert result["legal_research"]["provider"] == "PISTE_LEGIFRANCE"
    assert result["legal_research"]["status"] == "SEARCHED"
    assert [item["family"] for item in result["legal_research"]["sources"]] == [
        "cgfp", "textes_reglementaires", "jurisprudence_administrative"
    ]
    assert len(legal.code_queries) == 1
    assert len(legal.regulatory_queries) == 1
    assert len(case_law.queries) == 1
    assert all(call[1] == effective_date for call in (
        legal.code_queries[0], legal.regulatory_queries[0], case_law.queries[0]
    ))
    case_law_source = result["legal_research"]["sources"][2]
    assert case_law_source["full_text_retrieved"] is False
    assert "métadonnées/extrait uniquement" in case_law_source["verification_note"]


@pytest.mark.asyncio
async def test_instance_preparation_keeps_lexical_checklist_when_piste_is_not_configured():
    class Unconfigured:
        configured = False

    result = await prepare_instance_with_legal_sources(
        "FS",
        "Risques psychosociaux et charge de travail",
        legifrance_connector=Unconfigured(),
        case_law_connector=FakeCaseLaw(),
        effective_date=date(2026, 11, 27),
    )

    assert result["points"]
    assert result["legal_research"]["status"] == "NOT_CONFIGURED"
    assert result["legal_research"]["sources"] == []


@pytest.mark.asyncio
async def test_instance_preparation_reports_partial_piste_failures_without_losing_other_sources():
    class PartlyUnavailable(FakeLegifrance):
        async def search_regulatory_texts(self, query, effective_date, limit=10):
            raise RuntimeError("upstream unavailable")

    legal = PartlyUnavailable()
    case_law = FakeCaseLaw()
    result = await prepare_instance_with_legal_sources(
        "CCP",
        "Non-renouvellement d'un agent contractuel",
        legifrance_connector=legal,
        case_law_connector=case_law,
        effective_date=date(2026, 11, 27),
    )

    assert result["legal_research"]["status"] == "PARTIAL"
    assert len(result["legal_research"]["sources"]) == 2
    regulatory = next(
        item for item in result["legal_research"]["searches"]
        if item["family"] == "TEXTES_REGLEMENTAIRES"
    )
    assert regulatory["status"] == "ERROR"
    assert regulatory["error_type"] == "RuntimeError"



def test_instance_ui_renders_law_sources_and_does_not_hide_metadata_only_jurisprudence():
    from pathlib import Path

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "index.html"
    source = frontend.read_text(encoding="utf-8")
    assert "async function prepareInstance()" in source
    assert "async async function prepareInstance()" not in source
    assert "result.legal_research" in source
    assert "full_text_retrieved" in source
    assert "Consulter sur Légifrance" in source
    assert "function invalidateInstancePreparation()" in source
    assert "latestInstancePreparation=null" in source
    assert "$('#instanceObject').addEventListener('input',invalidateInstancePreparation)" in source
    assert "card.dataset.instanceChoice===$('#instanceType').value" in source
    assert "SOURCES RETOURNÉES" in source
    assert "full_text_retrieved" in source
    assert "MISSION JURIS" in source
    assert "data.cst_qualification" in source
    assert "event.target.id!=='instanceObject'" in source
    assert "event.target.id!=='instanceType'" in source
    assert "document.addEventListener('click',event=>{const button=event.target?.closest?.('[data-instance-choice]')" in source
    assert "card.setAttribute('aria-pressed',String(active))" in source
    assert all(f'data-instance-choice="{choice}"' in source for choice in ("CST", "CAP", "CCP", "FS"))
    theme = frontend.with_name("dikevia-chat-theme.css").read_text(encoding="utf-8")
    assert "pointer-events:auto" in theme
    assert "touch-action:manipulation" in theme
    assert "dikevia-chat-theme.css?v=20261128-instance-touch-fix-1" in source
    assert "touch-action:manipulation" in theme
    assert ".instance-launch-card:focus-visible" in theme


@pytest.mark.asyncio
async def test_instance_preparation_distinguishes_full_text_from_case_law_metadata():
    result = await prepare_instance_with_legal_sources(
        "FS",
        "Risques psychosociaux et conditions de travail",
        legifrance_connector=FakeLegifrance(),
        case_law_connector=FakeCaseLaw(),
        effective_date=date(2026, 11, 27),
    )

    sources = result["legal_research"]["sources"]
    assert sources[0]["full_text_retrieved"] is True
    assert sources[1]["full_text_retrieved"] is True
    assert sources[2]["full_text_retrieved"] is False
    assert "métadonnées/extrait uniquement" in sources[2]["verification_note"]


@pytest.mark.parametrize(
    ("objet", "expected_code"),
    [
        ("Alerte pour danger grave et imminent et droit de retrait", "danger_grave_imminent"),
        ("Visite de locaux et visite de service", "visites"),
        ("Enquête après accident de service", "enquete"),
        ("Mise à jour du DUERP et programme annuel de prévention", "duerp_programme"),
    ],
)
def test_f3sct_operational_preparation_covers_core_missions(objet, expected_code):
    from app.instances import prepare_instance

    result = prepare_instance("FS", objet)

    matching = [point for point in result["points"] if point["code"] == expected_code]
    assert len(matching) == 1
    assert len(matching[0]["questions"]) >= 4
    assert len(matching[0]["documents"]) >= 4
    assert result["legal_conclusion"] is False


@pytest.mark.asyncio
async def test_f3sct_operational_topics_feed_the_official_legal_search_context():
    legal = FakeLegifrance()
    case_law = FakeCaseLaw()

    result = await prepare_instance_with_legal_sources(
        "FS",
        "Mise à jour du DUERP et programme annuel de prévention",
        legifrance_connector=legal,
        case_law_connector=case_law,
        effective_date=date(2026, 11, 28),
    )

    assert any(point["code"] == "duerp_programme" for point in result["points"])
    assert "DUERP" in legal.code_queries[0][0]
    assert "DUERP" in case_law.queries[0][0]
    assert result["legal_research"]["status"] == "SEARCHED"


def test_native_instance_preparation_is_handed_to_the_shared_juris_chat():
    from pathlib import Path

    native = (
        Path(__file__).resolve().parents[2]
        / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "feature" / "home"
        / "NativeHomeScreen.kt"
    )
    source = native.read_text(encoding="utf-8")
    assert "buildJurisInstancePrompt(instancePreparation)" in source
    assert "onSendQuestion(buildJurisInstancePrompt(instancePreparation), emptyList())" in source
    assert "api.ask(" not in source
    assert "Approfondir cette préparation avec JURIS" in source


def test_android_f3sct_label_maps_to_backend_fs_instance_key():
    from pathlib import Path

    activity = (
        Path(__file__).resolve().parents[2]
        / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "NativePreviewActivity.kt"
    )
    source = activity.read_text(encoding="utf-8")
    assert 'instance.equals("F3SCT", ignoreCase = true)' in source
    assert 'else instance' in source
    assert 'backendInstance,' in source


def test_native_instance_result_is_bound_to_the_selected_instance():
    from pathlib import Path

    native = (
        Path(__file__).resolve().parents[2]
        / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "feature" / "home"
        / "NativeHomeScreen.kt"
    )
    source = native.read_text(encoding="utf-8")
    assert "preparationMatchesInstance(instancePreparation, selectedInstance)" in source
    assert 'selectedInstance.equals("F3SCT", ignoreCase = true)' in source
    assert '"F3SCT (FS)"' in source


def test_native_juris_chat_keeps_a_visible_multi_turn_transcript():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    native_ui = (
        root / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "feature" / "home"
        / "NativeHomeScreen.kt"
    ).read_text(encoding="utf-8")
    activity = (
        root / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "NativePreviewActivity.kt"
    ).read_text(encoding="utf-8")

    premium_ui = (
        root / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "feature" / "home"
        / "PremiumJurisUi.kt"
    ).read_text(encoding="utf-8")
    assert "chatTranscript: List<JurisChatMessage>" in native_ui
    assert "messages = chatTranscript" in native_ui
    assert "messages.forEachIndexed { index, message ->" in premium_ui
    assert "MessageCard(message, index == latestAnswerIndex" in premium_ui
    assert 'val fromUser = message.role == "user"' in premium_ui
    assert 'Text("Vous", color = JurisVisuals.Muted' in premium_ui
    assert 'Text("Juris", color = JurisVisuals.Text' in premium_ui
    assert "if (fromUser) {" in premium_ui
    assert 'chatTranscript.add(JurisChatMessage("user", buildString {' in activity
    assert "append(question.trim())" in activity
    assert "answerWithClarification(answer.answer, answer.clarificationQuestion)," in activity
    assert "answer.sources" in activity
    assert "answerWithClarification(it.content, it.clarificationQuestion), it.sources" in activity
    assert "jurisAnswerParts(message.content, message.sources)" in premium_ui
    assert "conversationAtSend" in activity
    assert "conversationEpochAtSend" in activity
    assert "conversationEpoch != conversationEpochAtSend" in activity
    assert "resetConversationForContextChange()" in activity
    assert "factsStartDate" not in activity
    assert "factsEndDate" not in activity
    assert "situationOngoing" not in activity
    assert "factsStartDate" not in native_ui
    assert "factsEndDate" not in native_ui
    assert "Période de la situation" not in native_ui
    assert "conversationId = answer.conversationId" in activity
    assert "chatTranscript.add(JurisChatMessage(\"assistant\", \"La demande n'a pas pu être traitée : $message\"))" in activity

@pytest.mark.parametrize(
    ("instance", "objet"),
    [
        ("CST", "Point divers sur la politique RH de la collectivité"),
        ("CAP", "Demande d'éclaircissement sur une situation de carrière"),
        ("CCP", "Question relative à une situation contractuelle particulière"),
        ("FS", "Préoccupation sur les conditions d'exercice dans un service"),
    ],
)
def test_unmatched_instance_topic_returns_a_safe_qualification_workflow(instance, objet):
    from app.instances import prepare_instance

    result = prepare_instance(instance, objet)

    assert result["legal_conclusion"] is False
    assert len(result["points"]) == 1
    point = result["points"][0]
    assert point["code"] == "qualification_a_completer"
    assert point["qualification"] == "piste_de_preparation_a_confirmer"
    assert len(point["questions"]) >= 5
    assert len(point["documents"]) >= 4
    assert result["documents_a_demander"] == point["documents"]
    assert "ne confirme ni la compétence" in result["notice"]


def test_android_instance_form_separates_context_and_agenda_before_shared_juris_handoff():
    from pathlib import Path

    native = (
        Path(__file__).resolve().parents[2]
        / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "feature" / "home"
        / "NativeHomeScreen.kt"
    )
    source = native.read_text(encoding="utf-8")

    assert 'var instanceObjet by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }' in source
    assert 'var instanceAgenda by remember(authenticated, selectedOrganizationId) { mutableStateOf("") }' in source
    assert 'Text("Objet et contexte de la séance")' in source
    assert 'Text("Ordre du jour et points à examiner")' in source
    assert 'append("OBJET ET CONTEXTE :\\n")' in source
    assert 'append("ORDRE DU JOUR :\\n")' in source
    assert 'onPrepareInstance(it, preparationInput, sessionDate.trim().ifBlank { null })' in source
    assert '(instanceObjet.isNotBlank() || instanceAgenda.isNotBlank())' in source
    assert 'instanceAgenda = ""' in source


def test_instance_preparation_detects_multiple_topics_from_a_pasted_agenda():
    from app.instances import prepare_instance

    result = prepare_instance(
        "CST",
        "OBJET ET CONTEXTE : évolution de l'organisation des services\n"
        "ORDRE DU JOUR : temps de travail et cycles ; plan de formation ; "
        "lignes directrices de gestion",
    )

    codes = {point["code"] for point in result["points"]}
    assert {"organisation_travail", "formation", "ldg"}.issubset(codes)


def test_android_instance_preparation_sends_meeting_date_for_deadline_checks():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    home = (
        root / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "feature" / "home"
        / "NativeHomeScreen.kt"
    ).read_text(encoding="utf-8")
    activity = (
        root / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "NativePreviewActivity.kt"
    ).read_text(encoding="utf-8")
    api = (
        root / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "core" / "api"
        / "DikeviaApiClient.kt"
    ).read_text(encoding="utf-8")

    assert "onPrepareInstance: (String, String, String?) -> Unit" in home
    assert 'if (selectedInstance == "CST" || selectedInstance == "F3SCT")' in home
    assert 'Text("Date de séance (facultatif)")' in home
    assert "onPrepareInstance(it, preparationInput, sessionDate.trim().ifBlank { null })" in home
    assert "private fun prepareInstance(instance: String, objet: String, meetingDate: String?)" in activity
    assert "                    meetingDate\n                )" in activity
    assert "meetingDate: String? = null" in api
    assert 'put("meeting_date", meetingDate.trim())' in api
    assert 'data.optJSONObject("instance_meeting_deadlines")' in home
    assert 'meetingDeadlines.optString("convocation_target_date")' in home
    assert 'meetingDeadlines.optString("documents_target_date")' in home


@pytest.mark.parametrize("instance", ["CST", "CAP", "CCP", "FS"])
def test_every_registered_instance_topic_has_a_bounded_search_context(instance):
    from app.instances import INSTANCE_RULES, _instance_search_context

    for code in INSTANCE_RULES[instance]:
        terms = _instance_search_context(instance, [{"code": code, "libelle": "NOM_PRIVE"}])
        assert terms and len(terms) <= 180, (instance, code)
        assert "NOM_PRIVE" not in terms
    assert _instance_search_context(instance, [
        {"code": "qualification_a_completer", "libelle": "NOM_PRIVE"},
        {"code": "unknown", "libelle": "NOM_PRIVE"},
        {"code": []},
    ]) == ""


@pytest.mark.asyncio
@pytest.mark.parametrize(("instance", "objet", "expected"), [
    ("CAP", "Réintégration après disponibilité", "Réintégration après disponibilité"),
    ("CAP", "Refus de titularisation", "Refus de titularisation"),
    ("CCP", "Licenciement après période d'essai", "Licenciement d'un agent contractuel"),
])
async def test_specific_instance_topics_reach_piste_without_disclosing_raw_case(
    instance, objet, expected,
):
    legal = FakeLegifrance()
    case_law = FakeCaseLaw()
    await prepare_instance_with_legal_sources(
        instance, objet + " NOM_PRIVE test@example.com",
        legifrance_connector=legal, case_law_connector=case_law,
        effective_date=date(2026, 11, 28),
    )
    for query in (legal.code_queries[0][0], case_law.queries[0][0]):
        assert expected in query
        assert "NOM_PRIVE" not in query
        assert "test@example.com" not in query


def test_multi_topic_instance_search_keeps_both_topics():
    from app.instances import _instance_search_context

    context = _instance_search_context("CAP", [
        {"code": "availability_reintegration"},
        {"code": "refus_titularisation"},
    ])
    assert "Réintégration après disponibilité" in context
    assert "Refus de titularisation" in context
    assert len(context) <= 180


@pytest.mark.asyncio
@pytest.mark.parametrize("configured", [True, False])
async def test_instance_corpus_survives_piste_unavailability(configured, monkeypatch):
    from app import instances, orchestrator, fpt_scope

    class Unavailable:
        async def search_code_articles(self, *args, **kwargs):
            raise RuntimeError("PISTE indisponible")
        async def search_regulatory_texts(self, *args, **kwargs):
            raise RuntimeError("PISTE indisponible")
        async def search(self, *args, **kwargs):
            raise RuntimeError("PISTE indisponible")

    legal = Unavailable()
    legal.configured = configured
    source = {
        "source_type": "LEGIFRANCE_LODA", "source_id": "public",
        "title": "Règles territoriales", "content_kind": "FULL_TEXT",
        "excerpt": "Passage officiel", "full_text": "Passage officiel",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE",
    }
    monkeypatch.setattr(orchestrator, "_is_public_documentary_source", lambda row: True)
    monkeypatch.setattr(fpt_scope, "classify_public_service_scope", lambda *args, **kwargs: {
        "scope": "FPT", "analysis_eligible": True, "claim_eligible": True,
    })

    async def corpus_search(query, requested_date):
        assert "fin contrat" in query
        assert "NOM_PRIVE" not in query
        assert requested_date == date(2026, 11, 28)
        return [
            {**source, "source_id": "BIP:private", "raw_metadata": {"private_test_only": True}},
            {**source, "source_id": "local", "source_type": "LOCAL_DOCUMENT"},
            {**source, "source_id": "bad", "citation_integrity": {"valid": False}},
            source, source,
        ]

    result = await instances.prepare_instance_with_legal_sources(
        "CCP", "Non-renouvellement NOM_PRIVE", legifrance_connector=legal,
        case_law_connector=legal, effective_date=date(2026, 11, 28), corpus_search=corpus_search,
    )
    assert result["legal_conclusion"] is False
    research = result["legal_research"]
    assert research["status"] == "PARTIAL"
    assert research["provider"] == ("CORPUS_INTERNE_ET_PISTE" if configured else "CORPUS_INTERNE")
    assert [row["source_id"] for row in research["sources"]] == ["public"]
    assert research["sources"][0]["family"] == "corpus_interne"
    assert research["sources"][0]["temporal_status"] == "IN_FORCE_ON_REQUESTED_DATE"


@pytest.mark.asyncio
async def test_instance_corpus_failure_does_not_remove_piste_results():
    async def unavailable(*args):
        raise RuntimeError("corpus unavailable")

    result = await prepare_instance_with_legal_sources(
        "CAP", "Refus de titularisation",
        legifrance_connector=FakeLegifrance(), case_law_connector=FakeCaseLaw(),
        effective_date=date(2026, 11, 28), corpus_search=unavailable,
    )
    assert result["legal_research"]["status"] == "PARTIAL"
    assert result["legal_research"]["searches"][0]["status"] == "ERROR"
    assert len(result["legal_research"]["sources"]) == 3
    assert result["legal_conclusion"] is False


def test_instance_sources_interleave_all_available_families_before_truncation():
    from app.instances import _interleave_instance_source_families

    groups = [
        [{"family": family, "source_id": f"{family}-{index}", "full_text_retrieved": index != 0}
         for index in range(count)]
        for family, count in (("corpus_interne", 4), ("cgfp", 5),
                              ("textes_reglementaires", 3), ("jurisprudence_administrative", 5))
    ]
    selected = _interleave_instance_source_families(groups)
    assert len(selected) == 12
    assert [row["family"] for row in selected[:4]] == [group[0]["family"] for group in groups]
    assert set(row["family"] for row in selected[:8]) == {group[0]["family"] for group in groups}
    assert [row["source_id"] for row in selected if row["family"] == "jurisprudence_administrative"] == [
        "jurisprudence_administrative-0", "jurisprudence_administrative-1", "jurisprudence_administrative-2",
    ]
    assert selected[3] is groups[3][0]
    assert selected[3]["full_text_retrieved"] is False
    assert _interleave_instance_source_families([[], groups[3]]) == groups[3]
    assert _interleave_instance_source_families([]) == []


@pytest.mark.asyncio
async def test_instance_preparation_preserves_case_law_when_corpus_and_code_are_full(monkeypatch):
    from app import instances

    class ManyResults(FakeLegifrance):
        async def search_code_articles(self, *args, **kwargs):
            rows = await super().search_code_articles(*args, **kwargs)
            return [{**rows[0], "source_id": f"code-{i}"} for i in range(5)]

        async def search_regulatory_texts(self, *args, **kwargs):
            rows = await super().search_regulatory_texts(*args, **kwargs)
            return [{**rows[0], "source_id": f"reg-{i}"} for i in range(3)]

    class ManyDecisions(FakeCaseLaw):
        async def search(self, *args, **kwargs):
            rows = await super().search(*args, **kwargs)
            return [{**rows[0], "source_id": f"case-{i}"} for i in range(5)]

    async def corpus_search(*args):
        return [{}] * 4

    monkeypatch.setattr(instances, "_compact_instance_corpus_sources", lambda rows: [
        {"family": "corpus_interne", "source_id": f"corpus-{i}"} for i in range(4)
    ])
    result = await instances.prepare_instance_with_legal_sources(
        "CCP", "Non-renouvellement d'un agent contractuel",
        legifrance_connector=ManyResults(), case_law_connector=ManyDecisions(),
        effective_date=date(2026, 11, 28), corpus_search=corpus_search,
    )
    selected = result["legal_research"]["sources"]
    assert len(selected) == 12
    assert len({item["family"] for item in selected[:8]}) == 4
    assert [item["source_id"] for item in selected if item["family"] == "jurisprudence_administrative"] == [
        "case-0", "case-1", "case-2",
    ]
    assert result["legal_conclusion"] is False


def test_instance_corpus_source_keeps_requested_date():
    from app.instances import _compact_instance_source

    row = _compact_instance_source({
        "title": "Code général de la fonction publique", "requested_date": "2026-11-28",
        "source_type": "CGFP_SNAPSHOT", "excerpt": "Passage documentaire",
    }, "corpus_interne")
    assert row["requested_effective_date"] == "2026-11-28"


@pytest.mark.parametrize(("instance", "codes", "expected"), [
    ("CAP", ["discipline"], "décret n° 89-677"),
    ("CAP", ["availability_reintegration"], "décret n° 86-68"),
    ("CAP", ["reclassement_inaptitude"], "décret n° 85-1054"),
    ("CCP", ["dismissal_after_trial"], "décret n° 88-145"),
    ("CCP", ["discipline", "physical_unfitness"], "décret n° 88-145"),
    ("CAP", ["discipline", "availability_reintegration"], "décret n° 89-229"),
    ("CAP", ["discipline", "refus_titularisation"], "décret n° 89-229"),
    ("CST", ["organisation_travail"], "décret n° 2021-571"),
    ("FS", ["duerp_programme"], "décret n° 85-603"),
    ("CCP", ["qualification_a_completer"], "décret n° 2016-1858"),
])
def test_instance_regulatory_lead_is_specific_only_when_unambiguous(instance, codes, expected):
    from app.instances import _instance_regulatory_query

    query = _instance_regulatory_query(instance, [
        {"code": code, "libelle": "NOM_PRIVE"} for code in codes
    ])
    assert query.startswith(expected)
    assert "NOM_PRIVE" not in query


@pytest.mark.asyncio
async def test_instance_discipline_search_uses_existing_exact_number_connector_once():
    legal = FakeLegifrance()
    result = await prepare_instance_with_legal_sources(
        "CAP", "Sanction disciplinaire NOM_PRIVE", legifrance_connector=legal,
        case_law_connector=FakeCaseLaw(), effective_date=date(2026, 11, 28),
    )
    assert legal.regulatory_queries == [("décret n° 89-677", date(2026, 11, 28), 3)]
    assert result["legal_conclusion"] is False


def test_native_instance_handoff_keeps_bounded_references_and_contradictory_mission():
    from pathlib import Path

    native = Path(__file__).resolve().parents[2] / (
        "android/app/src/main/java/fr/dikevia/commercial/feature/home/NativeHomeScreen.kt"
    )
    source = native.read_text(encoding="utf-8")
    prompt = source.split("private fun buildJurisInstancePrompt(", 1)[1].split(
        "private val instances =", 1
    )[0]
    for code in ('"CST" ->', '"CAP" ->', '"CCP" ->', '"FS", "F3SCT" ->'):
        assert code in prompt
    assert "boundedPreparationSection(data.optString(\"objet\"), 1150)" in prompt
    assert "boundedPreparationSection(pointText, 550)" in prompt
    assert "boundedPreparationSection(documentText, 280)" in prompt
    assert "boundedPreparationSection(qualificationText, 280)" in prompt
    assert "minOf(sources.length(), 8)" in prompt
    assert "RÉFÉRENCES À REVÉRIFIER (pas des preuves acquises)" in prompt
    assert "objections plausibles de l'administration" in prompt
    assert "ne les présente pas comme réellement formulées" in prompt
    assert "contre-arguments et les limites" in prompt
    assert "context.take(3800)" not in prompt
    assert 'source.optString("excerpt")' not in prompt
    assert ".take(5000)" in prompt


def test_native_instance_preparation_is_bound_to_object_date_and_explicit_save():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "android/app/src/main/java/fr/dikevia/commercial"
    home = (root / "feature/home/NativeHomeScreen.kt").read_text(encoding="utf-8")
    activity = (root / "NativePreviewActivity.kt").read_text(encoding="utf-8")
    assert "preparationMatchesObject(instancePreparation, currentPreparationInput)" in home
    assert "requestedPreparation == selectedInstance?.let" in home
    assert "Triple(it, currentPreparationInput, sessionDate.trim())" in home
    assert "requestedPreparation = Triple(it, preparationInput, sessionDate.trim())" in home
    assert "if (currentPreparationMatches)" in home
    assert "val preparationToSave = if (currentPreparationMatches)" in home
    assert 'Brouillon : préparation juridique non effectuée ou à actualiser.' in home
    assert "onSaveSession(code, title, sessionDate, sessionMinutes, preparationToSave)" in home
    save = activity.split("private fun saveInstanceSession(", 1)[1].split(
        "private fun prepareInstance(", 1
    )[0]
    assert "org.json.JSONObject(rawPreparation)" in save
    assert "org.json.JSONObject(instancePreparation)" not in save
    assert 'preparation.optString("instance") != expectedInstance' in save


def test_native_instance_session_form_accepts_agenda_only_and_validates_all_dates():
    from pathlib import Path

    home = (Path(__file__).resolve().parents[2] / "android/app/src/main/java/fr/dikevia/commercial/feature/home/NativeHomeScreen.kt").read_text(encoding="utf-8")
    form = home.split("Les deux champs sont transmis ensemble", 1)[1].split('Text("Mes dossiers de séance"', 1)[0]
    # The date field is rendered before the CST/FS-only regulatory explanation.
    assert form.index('Text("Date de séance (facultatif)")') < form.index('if (selectedInstance == "CST" || selectedInstance == "F3SCT")')
    assert "LocalDate.parse(raw).year in 1..9999" in home
    assert "isError = !sessionDateValid" in form
    assert form.count("sessionDateValid && !") == 2
    assert "instanceAgenda.trim().length >= 3" in form
    assert "instanceObjet.trim().ifBlank { instanceAgenda.trim() }" in form
    assert "sessionTitle = it.take(200)" in form
    assert "visibleSessions.take(20).forEach" in home
    assert 'saved.instanceCode.equals("FS", ignoreCase = true)' in home


@pytest.mark.asyncio
@pytest.mark.parametrize("instance,subject", [
    ("CST", "Réorganisation des horaires"),
    ("CAP", "Recours contre le compte rendu d'entretien professionnel"),
    ("CCP", "Licenciement d'un agent contractuel"),
    ("FS", "Prévention des risques dans un atelier"),
])
@pytest.mark.parametrize("timeout", [None, 0.01])
async def test_instance_keeps_ready_sources_when_a_piste_search_exceeds_its_budget(instance, subject, timeout):
    import asyncio

    class SlowRegulations(FakeLegifrance):
        async def search_regulatory_texts(self, query, effective_date, limit=10):
            await asyncio.sleep(0.03)
            return await super().search_regulatory_texts(query, effective_date, limit=limit)

    result = await prepare_instance_with_legal_sources(
        instance, subject,
        legifrance_connector=SlowRegulations(),
        case_law_connector=FakeCaseLaw(),
        effective_date=date(2026, 12, 10),
        research_timeout_seconds=timeout,
    )

    assert result["points"] and result["documents_a_demander"]
    assert result["legal_conclusion"] is False
    research = result["legal_research"]
    expected = {"cgfp", "jurisprudence_administrative"}
    if timeout is None:
        expected.add("textes_reglementaires")
        assert research["status"] == "SEARCHED"
    else:
        assert research["status"] == "PARTIAL"
        assert research["searches"][1] == {
            "family": "TEXTES_REGLEMENTAIRES", "status": "ERROR", "result_count": 0, "error_type": "TimeoutError",
        }
    assert {source["family"] for source in research["sources"]} == expected
