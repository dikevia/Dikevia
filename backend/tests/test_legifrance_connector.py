import json
import asyncio
from datetime import date, datetime, timezone
import httpx
import pytest
from app.config import settings
from app.legifrance import LegifranceConnector, LegifranceUnavailable

ARTICLE_ID = "LEGIARTI000012345678"


@pytest.mark.asyncio
async def test_parallel_research_axes_share_only_identical_dated_public_consultations(monkeypatch):
    connector = LegifranceConnector()
    consultations = []
    text_id = "LEGITEXT000005632103"

    async def request(method, path, *, json_body):
        if path == "/search":
            return {"results": [{"id": text_id, "titre": "Décret n° 2002-60", "etat": "VIGUEUR"}]}
        consultations.append(json_body)
        await asyncio.sleep(0.01)
        return {"id": text_id, "texte": "Règles relatives aux indemnités des agents territoriaux. " * 3}

    monkeypatch.setattr(connector, "_request", request)
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    first_date = date(2026, 12, 3)
    with connector.public_consultation_scope("first"):
        expected, sibling, other_day = await asyncio.gather(
            connector.search_regulatory_texts("indemnités agents", first_date),
            connector.search_regulatory_texts("indemnités horaires", first_date),
            connector.search_regulatory_texts("indemnités agents", date(2026, 12, 2)),
        )
    assert expected and sibling and other_day
    assert len(consultations) == 2
    assert consultations[0]["date"] != consultations[1]["date"]

    with connector.public_consultation_scope("second"):
        assert await connector.search_regulatory_texts("indemnités agents", first_date)
    assert len(consultations) == 3


@pytest.mark.asyncio
async def test_legifrance_reuses_one_http_client_for_oauth_and_api_during_lifespan(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    clients = []
    client_type = httpx.AsyncClient

    def create_client(**kwargs):
        client = client_type(**kwargs)
        clients.append(client)
        return client

    def handler(request):
        if request.url.path == "/api/oauth/token":
            assert "Authorization" not in request.headers
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer unit-token"
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(httpx, "AsyncClient", create_client)
    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    async with connector.connection_pool():
        await connector._request("POST", "/search", json_body={"fond": "CODE_DATE"})
        await connector._request("POST", "/search", json_body={"fond": "LODA_DATE"})
        assert len(clients) == 1
        assert not clients[0].is_closed
    assert clients[0].is_closed

@pytest.mark.asyncio
async def test_legifrance_oauth_ping_and_article_roundtrip(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_environment", "sandbox")
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    seen = []
    def handler(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/list/ping"):
            assert request.headers["Authorization"] == "Bearer unit-token"
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path.endswith("/search"):
            body = __import__("json").loads(request.content)
            assert body["fond"] == "CODE_DATE"
            assert body["recherche"]["filtres"][1]["singleDate"] == int(datetime(2025, 11, 16, tzinfo=timezone.utc).timestamp() * 1000)
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {"id": ARTICLE_ID, "num": "L. 123-4", "nomCode": "Code général de la fonction publique", "dateDebut": "2025-01-01", "texte": "Le texte réglementaire officiel est ici suffisamment long pour le test."}})
        return httpx.Response(404)
    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    assert await connector.ping() is True
    results = await connector.search_code_articles("article L. 123-4", date(2025, 11, 16))
    assert len(results) == 1
    assert results[0]["source_id"] == ARTICLE_ID
    assert results[0]["article"] == "L123-4"
    assert results[0]["valid_from"] == "2025-01-01"
    assert results[0]["requested_effective_date"] == "2025-11-16"
    assert results[0]["source_version_id"] == ARTICLE_ID
    assert any(path.endswith("/search") for _, path in seen)
    assert any(path.endswith("/list/ping") for _, path in seen)


@pytest.mark.parametrize(
    ("valid_from", "valid_to"),
    [
        ("2026-12-01", None),
        (None, "2026-11-18"),
    ],
)
@pytest.mark.asyncio
async def test_legifrance_rejects_article_validity_bounds_outside_requested_date(
    monkeypatch, valid_from, valid_to,
):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    requested_date = date(2026, 11, 19)

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            payload = json.loads(request.content)
            assert payload["fond"] == "CODE_DATE"
            assert payload["recherche"]["filtres"][1] == {
                "facette": "DATE_VERSION",
                "singleDate": int(datetime(2026, 11, 19, tzinfo=timezone.utc).timestamp() * 1000),
            }
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            article = {
                "id": ARTICLE_ID,
                "num": "L. 123-4",
                "nomCode": "Code général de la fonction publique",
                "texte": "Disposition officielle suffisamment longue pour le test.",
            }
            if valid_from is not None:
                article["dateDebut"] = valid_from
            if valid_to is not None:
                article["dateFin"] = valid_to
            return httpx.Response(200, json={"article": article})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    assert await connector.search_code_articles(
        "article L. 123-4", requested_date,
    ) == []


@pytest.mark.parametrize(
    ("requested_ref", "returned_num"),
    [
        ("L. 111-1", "L111-1"),
        ("l111-1", "L. 111-1"),
        ("L111-1", "l111-1"),
    ],
)
@pytest.mark.asyncio
async def test_legifrance_accepts_short_official_article_text_when_metadata_matches(
    monkeypatch, requested_ref, returned_num
):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    short_text = "La liberté d'opinion est garantie aux agents publics."

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {
                "id": ARTICLE_ID,
                "num": returned_num,
                "nomCode": "Code général de la fonction publique",
                "etat": "VIGUEUR",
                "texte": short_text,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles(f"article {requested_ref}", date(2026, 11, 19))
    assert len(results) == 1
    assert results[0]["article"] == "L111-1"
    assert results[0]["text"] == short_text
    assert len(results[0]["text"]) == 53
    assert results[0]["applicability_verified_for_date"] is True


@pytest.mark.asyncio
async def test_legifrance_uses_search_article_id_when_get_article_omits_num(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    short_text = "Disposition brève."

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {
                "id": ARTICLE_ID, "texte": short_text,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles("article L. 111-1", date(2026, 11, 19))
    assert len(results) == 1
    assert results[0]["source_id"] == ARTICLE_ID
    assert results[0]["article"] is None
    assert results[0]["text"] == short_text


@pytest.mark.asyncio
async def test_legifrance_second_code_civil_article_control(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    control_text = (
        "La partie envers laquelle l'engagement n'a pas été exécuté, ou l'a été imparfaitement, peut :\n"
        "- refuser d'exécuter ou suspendre l'exécution de sa propre obligation ;\n"
        "- poursuivre l'exécution forcée en nature de l'obligation ;\n"
        "- obtenir une réduction du prix ;\n"
        "- provoquer la résolution du contrat ;\n"
        "- demander réparation des conséquences de l'inexécution.\n"
        "Les sanctions qui ne sont pas incompatibles peuvent être cumulées ; des dommages et intérêts "
        "peuvent toujours s'y ajouter."
    )
    control_html = (
        "<p>La partie envers laquelle l'engagement n'a pas été exécuté, ou l'a été imparfaitement, peut :</p>"
        "<ul><li>refuser d'exécuter ou suspendre l'exécution de sa propre obligation ;</li>"
        "<li>poursuivre l'exécution forcée en nature de l'obligation ;</li>"
        "<li>obtenir une réduction du prix ;</li><li>provoquer la résolution du contrat ;</li>"
        "<li>demander réparation des conséquences de l'inexécution.</li></ul>"
        "<p>Les sanctions qui ne sont pas incompatibles peuvent être cumulées ; des dommages et intérêts "
        "peuvent toujours s'y ajouter.</p>"
    )

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            body = json.loads(request.content)
            assert body["recherche"]["filtres"][0]["valeurs"] == ["Code civil"]
            assert body["recherche"]["champs"][0]["typeChamp"] == "NUM_ARTICLE"
            assert body["recherche"]["champs"][0]["criteres"][0]["valeur"] == "1217"
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {
                "id": ARTICLE_ID, "num": "1217", "nomCode": "Code civil",
                "dateDebut": "2018-10-01", "texte": control_text, "texteHtml": control_html,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles(
        "article 1217", date(2026, 11, 19), code_name="Code civil"
    )
    assert len(results) == 1
    assert results[0]["article"] == "1217"
    assert results[0]["title"].startswith("Code civil")
    assert results[0]["text"] == control_text
    assert "\n- poursuivre l'exécution forcée en nature de l'obligation ;" in results[0]["text"]
    assert len(results[0]["text"]) > 0


@pytest.mark.asyncio
async def test_legifrance_nonexistent_article_returns_no_official_result(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [], "totalResultNumber": 0})
        raise AssertionError("getArticle must not be called without a search result")

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles("article L999-999", date(2026, 11, 19))
    assert results == []


@pytest.mark.asyncio
async def test_legifrance_rejects_non_object_oauth_response(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json=[{"access_token": "unexpected"}])
        raise AssertionError("No API request is expected after invalid OAuth JSON")

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    with pytest.raises(LegifranceUnavailable, match="objet JSON attendu"):
        await connector.ping()


@pytest.mark.asyncio
async def test_legifrance_rejects_incomplete_oauth(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "")
    monkeypatch.setattr(settings, "legifrance_client_secret", "")
    connector = LegifranceConnector()
    with pytest.raises(LegifranceUnavailable):
        await connector.ping()

def test_legifrance_search_payload_uses_code_date_and_article_number(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_code_name", "Code général de la fonction publique")
    payload = LegifranceConnector()._search_payload("article L. 123-4", date(2025, 1, 1))
    assert payload["fond"] == "CODE_DATE"
    assert payload["recherche"]["champs"][0]["criteres"][0]["valeur"] == "L123-4"
    assert payload["recherche"]["typePagination"] == "ARTICLE"
    free_text = LegifranceConnector()._search_payload(
        "régime indemnitaire fonctions supplémentaires", date(2025, 1, 1)
    )
    criterion = free_text["recherche"]["champs"][0]["criteres"][0]
    assert criterion["typeRecherche"] == "UN_DES_MOTS"
    assert criterion["proximite"] == 5
    precise = LegifranceConnector()._search_payload(
        "régime indemnitaire fonctions supplémentaires", date(2025, 1, 1), precise=True
    )
    precise_criterion = precise["recherche"]["champs"][0]["criteres"][0]
    assert precise_criterion["typeRecherche"] == "TOUS_LES_MOTS_DANS_UN_CHAMP"
    assert precise_criterion["proximite"] == 5
    # Exact article references stay exact regardless of keyword mode.
    exact = LegifranceConnector()._search_payload(
        "article L. 123-4", date(2025, 1, 1), precise=True
    )
    assert exact["recherche"]["champs"][0]["criteres"][0]["typeRecherche"] == "EXACTE"
    assert payload["recherche"]["filtres"][1]["singleDate"] == LegifranceConnector._date_epoch_ms(date(2025, 1, 1))



@pytest.mark.asyncio
async def test_legifrance_regulatory_search_uses_broad_mode_only_after_precise_zero_hits(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    search_payloads = []
    text_id = "LEGITEXT000012345678"

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            payload = json.loads(request.content)
            search_payloads.append(payload)
            if len(search_payloads) == 1:
                return httpx.Response(200, json={"results": []})
            return httpx.Response(200, json={"results": [{
                "id": text_id, "titre": "Décret relatif au régime indemnitaire"
            }]})
        if request.url.path.endswith("/consult/legiPart"):
            return httpx.Response(200, json={
                "id": text_id,
                "texte": "Texte réglementaire officiel suffisamment long pour être retenu par le connecteur et son test automatisé."
            })
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts(
        "régime indemnitaire fonctions supplémentaires", date(2025, 1, 1)
    )
    assert len(results) == 1
    assert len(search_payloads) == 2
    first = search_payloads[0]["recherche"]["champs"][0]["criteres"][0]
    second = search_payloads[1]["recherche"]["champs"][0]["criteres"][0]
    assert first["typeRecherche"] == "TOUS_LES_MOTS_DANS_UN_CHAMP"
    assert second["typeRecherche"] == "UN_DES_MOTS"


@pytest.mark.asyncio
async def test_legifrance_code_search_uses_broad_mode_only_after_precise_zero_hits(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    search_payloads = []

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            payload = json.loads(request.content)
            search_payloads.append(payload)
            if len(search_payloads) == 1:
                return httpx.Response(200, json={"results": []})
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {
                "id": ARTICLE_ID, "num": "L123-4",
                "nomCode": "Code général de la fonction publique",
                "texte": "Disposition officielle suffisamment longue pour être conservée dans le résultat de test."
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles(
        "régime indemnitaire fonctions supplémentaires", date(2025, 1, 1)
    )
    assert len(results) == 1
    assert len(search_payloads) == 2
    first = search_payloads[0]["recherche"]["champs"][0]["criteres"][0]
    second = search_payloads[1]["recherche"]["champs"][0]["criteres"][0]
    assert first["typeRecherche"] == "TOUS_LES_MOTS_DANS_UN_CHAMP"
    assert second["typeRecherche"] == "UN_DES_MOTS"


@pytest.mark.asyncio
async def test_legifrance_exact_article_query_rejects_consulted_body_for_another_article(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {
                "id": ARTICLE_ID, "num": "L123-5",
                "nomCode": "Code général de la fonction publique",
                "texte": "Le texte officiel est suffisamment long pour ce test."
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles("article L. 123-4", date(2025, 1, 1))
    assert results == []



def test_legifrance_article_consultation_keeps_all_ten_search_hits():
    payload = {"results": [{"titles": [{"id": f"LEGIARTI{i:012d}", "cid": f"LEGIARTI{i:012d}"}]}
                          for i in range(1, 12)]}
    ids = LegifranceConnector._find_article_ids(payload)
    assert len(ids) == 10
    assert ids[0] == "LEGIARTI000000000001"
    assert ids[-1] == "LEGIARTI000000000010"


def test_legifrance_text_extraction_keeps_distinct_sibling_segments_without_duplicates():
    payload = {"article": {"texte": "Article A complet.", "children": [
        {"texte": "Article B complet."},
        {"texte": "Article A complet."},
    ]}}
    extracted = LegifranceConnector._extract_text(payload)
    assert "Article A complet." in extracted
    assert "Article B complet." in extracted
    assert extracted.count("Article A complet.") == 1



def test_loda_excerpt_selects_relevant_sentences_instead_of_only_the_document_start():
    irrelevant = "Dispositions générales sans rapport avec la question. " * 60
    relevant = (
        "La durée annuelle du temps de travail des agents territoriaux est fixée "
        "dans les conditions prévues par les textes applicables."
    )
    excerpt = LegifranceConnector._relevant_excerpt(
        irrelevant + relevant, "durée annuelle temps de travail agents territoriaux"
    )
    assert len(excerpt) <= 1800
    assert "durée annuelle du temps de travail" in excerpt


def test_legal_excerpt_keeps_rule_and_adjacent_exception_in_one_continuous_passage():
    introduction = "Dispositions générales relatives à la nomination. " * 60
    rule = "Le congé annuel peut être reporté après cessation de l'empêchement."
    exception = "Toutefois, cette faculté est exclue dans les situations prévues au dernier alinéa."
    text = introduction + rule + "\n" + exception

    excerpt = LegifranceConnector._relevant_excerpt(text, "report congé annuel")

    assert rule + "\n" + exception in excerpt
    assert len(excerpt) <= 1800


@pytest.mark.parametrize("unrelated_paragraphs", [1, 60])
def test_regulatory_excerpt_prefers_complete_article_to_unrelated_decree_sections(unrelated_paragraphs):
    relevant = (
        "Article 4\n"
        "Le report du congé annuel est autorisé lorsque l'agent a été empêché de le prendre.\n"
        "La période s'ouvre au retour de l'agent.\n"
        "Une décision individuelle en précise le terme."
    )
    text = "Article 3\n" + ("La nomination est prononcée par l'autorité compétente. " * unrelated_paragraphs) + "\n" + relevant

    assert LegifranceConnector._relevant_excerpt(text, "report congé annuel") == relevant


def test_dated_versions_keep_official_id_and_have_distinct_citation_ids():
    from app.orchestrator import _tag_official_versions, _compare_official_period_versions

    start = date(2024, 1, 1)
    end = date(2025, 1, 1)
    start_sources = _tag_official_versions([{
        "source_type": "LEGIFRANCE_API", "source_id": ARTICLE_ID,
        "article": "L123-4", "text": "Ancienne rédaction officielle de l'article."
    }], start, "START")
    end_sources = _tag_official_versions([{
        "source_type": "LEGIFRANCE_API", "source_id": ARTICLE_ID,
        "article": "L123-4", "text": "Nouvelle rédaction officielle de l'article."
    }], end, "END")

    assert start_sources[0]["source_id"] != end_sources[0]["source_id"]
    assert start_sources[0]["official_source_id"] == ARTICLE_ID
    assert end_sources[0]["requested_effective_date"] == "2025-01-01"
    comparison = _compare_official_period_versions(start_sources, end_sources, start, end)
    assert comparison["changed_text_count"] == 1
    assert comparison["status"] == "ENDPOINTS_COMPARED_NOT_COMPLETE_HISTORY"
    assert set(comparison["matched_source_ids"]) == {
        start_sources[0]["source_id"], end_sources[0]["source_id"]
    }
    assert "modifications intermédiaires" in comparison["limitation"]


def test_version_comparison_does_not_treat_missing_endpoint_result_as_repeal():
    from app.orchestrator import _tag_official_versions, _compare_official_period_versions

    start = date(2024, 1, 1)
    end = date(2025, 1, 1)
    only_start = _tag_official_versions([{
        "source_type": "LEGIFRANCE_LODA", "source_id": "LEGITEXT000012345678",
        "source_version_id": "LEGITEXT000012345678", "full_text": "Texte intégral suffisamment long."
    }], start, "START")
    comparison = _compare_official_period_versions(only_start, [], start, end)
    assert comparison["start_only_search_count"] == 1
    assert comparison["results"][0]["comparison"] == "FOUND_ONLY_IN_START_SEARCH"
    assert "ne prouve pas l'abrogation ou l'inapplicabilité" in comparison["limitation"]


def test_loda_comparison_does_not_merge_different_instrument_kinds_with_same_number():
    from app.orchestrator import _tag_official_versions, _compare_official_period_versions

    start = date(2024, 1, 1)
    end = date(2025, 1, 1)
    start_sources = _tag_official_versions([
        {
            "source_type": "LEGIFRANCE_LODA", "source_id": "LEGITEXT000000000001",
            "source_version_id": "LEGITEXT000000000001", "document_kind": "LAW",
            "official_number": "2024-1", "full_text": "Texte de loi suffisamment long."
        },
        {
            "source_type": "LEGIFRANCE_LODA", "source_id": "LEGITEXT000000000002",
            "source_version_id": "LEGITEXT000000000002", "document_kind": "DECREE",
            "official_number": "2024-1", "full_text": "Texte de décret suffisamment long."
        },
    ], start, "START")
    end_sources = _tag_official_versions([{
        "source_type": "LEGIFRANCE_LODA", "source_id": "LEGITEXT000000000001",
        "source_version_id": "LEGITEXT000000000001", "document_kind": "LAW",
        "official_number": "2024-1", "full_text": "Texte de loi modifié suffisamment long."
    }], end, "END")

    comparison = _compare_official_period_versions(start_sources, end_sources, start, end)
    assert comparison["changed_text_count"] == 1
    assert comparison["start_only_search_count"] == 1
    assert any(item["comparison"] == "FOUND_ONLY_IN_START_SEARCH" for item in comparison["results"])


def test_non_api_sources_need_explicit_validity_covering_the_whole_period():
    from app.orchestrator import _source_covers_period

    start = date(2024, 1, 1)
    end = date(2025, 1, 1)
    assert _source_covers_period(
        {"valid_from": "2020-01-01", "valid_to": "2025-01-01"}, start, end
    )
    assert not _source_covers_period(
        {"valid_from": "2024-06-01", "valid_to": "2025-12-31"}, start, end
    )
    assert not _source_covers_period(
        {"valid_to": "2025-12-31"}, start, end
    )
    assert not _source_covers_period(
        {"valid_from": "2020-01-01", "valid_to": None}, start, end
    )


def test_code_article_excerpt_selects_relevant_sentences_not_only_the_beginning():
    irrelevant = "Dispositions générales sans rapport avec les heures supplémentaires. " * 50
    relevant = (
        "Les indemnités horaires pour travaux supplémentaires sont attribuées "
        "selon les conditions fixées par le texte applicable."
    )
    excerpt = LegifranceConnector._relevant_excerpt(
        irrelevant + relevant, "indemnités horaires travaux supplémentaires"
    )
    assert len(excerpt) <= 1800
    assert "indemnités horaires pour travaux supplémentaires" in excerpt

@pytest.mark.asyncio
async def test_legifrance_ping_falls_back_to_consult_route_only_when_list_route_missing(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_environment", "sandbox")
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/list/ping"):
            return httpx.Response(404)
        if request.url.path.endswith("/consult/ping"):
            return httpx.Response(200, text="pong")
        return httpx.Response(500)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    assert await connector.ping() is True
    assert any(path.endswith("/list/ping") for path in seen)
    assert any(path.endswith("/consult/ping") for path in seen)


@pytest.mark.asyncio
async def test_legifrance_ping_falls_back_when_list_route_returns_upstream_500(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_environment", "production")
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/list/ping"):
            return httpx.Response(500, json={"error": "sensitive-upstream-detail"})
        if request.url.path.endswith("/consult/ping"):
            return httpx.Response(200, text="pong")
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    assert await connector.ping() is True
    assert any(path.endswith("/list/ping") for path in seen)
    assert any(path.endswith("/consult/ping") for path in seen)


@pytest.mark.parametrize("status_code", [401, 403])
@pytest.mark.asyncio
async def test_legifrance_ping_does_not_hide_auth_or_permission_failures(
    monkeypatch, status_code
):
    monkeypatch.setattr(settings, "legifrance_environment", "production")
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/list/ping"):
            return httpx.Response(status_code)
        if request.url.path.endswith("/consult/ping"):
            return httpx.Response(200, text="pong")
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    with pytest.raises(LegifranceUnavailable):
        await connector.ping()
    assert any(path.endswith("/list/ping") for path in seen)
    assert not any(path.endswith("/consult/ping") for path in seen)


@pytest.mark.asyncio
async def test_legifrance_ping_diagnostics_checks_all_routes_independently(monkeypatch, caplog):
    monkeypatch.setattr(settings, "legifrance_environment", "production")
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search/ping"):
            return httpx.Response(200, text="pong")
        if request.url.path.endswith("/consult/ping"):
            return httpx.Response(200, text="pong")
        if request.url.path.endswith("/list/ping"):
            return httpx.Response(500, json={"error": "upstream"})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.ping_diagnostics()
    assert results == {
        "search/ping": 200,
        "consult/ping": 200,
        "list/ping": 500,
    }
    assert "sensitive-upstream-detail" not in caplog.text


@pytest.mark.asyncio
async def test_loda_search_consults_matching_official_text_at_requested_date(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    requested_date = date(2026, 11, 19)
    expected_stamp = int(datetime(2026, 11, 19, tzinfo=timezone.utc).timestamp() * 1000)
    full_text = (
        "Le présent décret fixe les conditions d'attribution des indemnités horaires "
        "pour travaux supplémentaires aux agents territoriaux. "
    ) * 3
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            body = json.loads(request.content)
            assert body["fond"] == "LODA_DATE"
            assert body["recherche"]["champs"][0]["typeChamp"] == "NUM"
            assert body["recherche"]["champs"][0]["criteres"][0] == {
                "typeRecherche": "EXACTE", "valeur": "2002-60", "operateur": "ET"
            }
            assert body["recherche"]["filtres"][0] == {
                "facette": "DATE_VERSION", "singleDate": expected_stamp
            }
            return httpx.Response(200, json={"results": [{
                "titles": [{
                    "id": "LEGITEXT000012345678_01-01-2023",
                    "title": "Décret n° 2002-60 relatif aux indemnités horaires pour travaux supplémentaires",
                }],
                "nature": "DECRET",
                "nor": "FPPA0100150D",
                "date": "2002-01-14",
                "datePublication": "2002-01-15",
                "etat": "VIGUEUR",
            }]})
        if request.url.path.endswith("/consult/legiPart"):
            body = json.loads(request.content)
            assert body == {"date": expected_stamp, "textId": "LEGITEXT000012345678"}
            return httpx.Response(200, json={"text": {
                "id": "LEGITEXT000012345678_01-01-2023", "texte": full_text,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts(
        "décret 2002-60 indemnités horaires pour travaux supplémentaires",
        requested_date,
        limit=3,
    )

    assert len(results) == 1
    source = results[0]
    assert source["source_type"] == "LEGIFRANCE_LODA"
    assert source["source_id"] == "LEGITEXT000012345678"
    assert source["document_kind"] == "DECREE"
    assert source["official_number"] == "2002-60"
    assert source["nor"] == "FPPA0100150D"
    assert source["title"].startswith("Décret n° 2002-60")
    assert source["signature_date"].isoformat() == "2002-01-14"
    assert source["source_status"] == "OFFICIAL_TEXT_ID_VERIFIED"
    assert source["version_status"] == "IN_FORCE"
    assert source["full_text"] == full_text.strip()
    assert "indemnités horaires" in source["excerpt"]
    assert any(path.endswith("/consult/legiPart") for path in seen)



@pytest.mark.parametrize(
    ("valid_from", "valid_to"),
    [
        ("2026-12-01", None),
        (None, "2026-11-18"),
    ],
)
@pytest.mark.asyncio
async def test_loda_search_rejects_metadata_validity_bounds_outside_requested_date(
    monkeypatch, valid_from, valid_to,
):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    requested_date = date(2026, 11, 19)
    expected_stamp = int(datetime(2026, 11, 19, tzinfo=timezone.utc).timestamp() * 1000)

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            payload = json.loads(request.content)
            assert payload["recherche"]["filtres"][0] == {
                "facette": "DATE_VERSION", "singleDate": expected_stamp,
            }
            record = {
                "id": "LEGITEXT000012345678_01-01-2023",
                "titre": "Décret n° 2002-60 relatif aux agents publics",
                "nature": "DECRET",
            }
            if valid_from is not None:
                record["dateDebut"] = valid_from
            if valid_to is not None:
                record["dateFin"] = valid_to
            return httpx.Response(200, json={"results": [record]})
        if request.url.path.endswith("/consult/legiPart"):
            body = json.loads(request.content)
            assert body == {"date": expected_stamp, "textId": "LEGITEXT000012345678"}
            return httpx.Response(200, json={"text": {
                "id": "LEGITEXT000012345678_01-01-2023",
                "texte": "Texte réglementaire officiel suffisamment long pour être conservé dans ce test. " * 2,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    assert await connector.search_regulatory_texts(
        "décret 2002-60 relatif aux agents publics", requested_date,
    ) == []


@pytest.mark.asyncio
async def test_loda_search_rejects_mismatched_consulted_identifier(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            body = json.loads(request.content)
            assert body["recherche"]["champs"][0]["typeChamp"] == "ALL"
            assert body["recherche"]["champs"][0]["criteres"][0]["proximite"] == 5
            return httpx.Response(200, json={"results": [{
                "id": "LEGITEXT000012345678_01-01-2023",
                "titre": "Décret relatif aux agents territoriaux",
            }]})
        if request.url.path.endswith("/consult/legiPart"):
            return httpx.Response(200, json={"text": {
                "id": "LEGITEXT000099999999",
                "texte": "Texte officiel suffisamment long pour dépasser le seuil de validation. " * 3,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts(
        "heures supplémentaires 2024-2025 agents territoriaux", date(2026, 11, 19)
    )
    assert results == []


@pytest.mark.asyncio
async def test_loda_exact_lookup_supports_two_digit_year_decree_numbers(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    seen = []

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            body = json.loads(request.content)
            criterion = body["recherche"]["champs"][0]["criteres"][0]
            seen.append(body["recherche"]["champs"][0]["typeChamp"])
            assert criterion["valeur"] == "91-875"
            assert criterion["typeRecherche"] == (
                "EXACTE" if len(seen) == 1 else "TOUS_LES_MOTS_DANS_UN_CHAMP"
            )
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    assert await connector.search_regulatory_texts(
        "décret n° 91-875", date(2026, 11, 19)
    ) == []
    assert seen == ["NUM", "ALL"]


@pytest.mark.asyncio
async def test_loda_exact_91_875_lookup_preserves_territorial_decree_number(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    full_text = (
        "Décret pris pour l'application de l'article L. 714-4 du CGFP. "
        "L'assemblée délibérante des collectivités territoriales fixe les conditions "
        "d'attribution des indemnités horaires pour travaux supplémentaires. "
    ) * 2

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            body = json.loads(request.content)
            assert body["recherche"]["champs"][0]["typeChamp"] == "NUM"
            assert body["recherche"]["champs"][0]["criteres"][0]["valeur"] == "91-875"
            return httpx.Response(200, json={"results": [{
                "titles": [{
                    "id": "LEGITEXT000052196548_01-07-2026",
                    "title": "Décret n°91-875 du 6 septembre 1991 pris pour l'application de l'article L. 714-4 du CGFP",
                }],
                "nature": "DECRET",
                "nor": "INTB9100377D",
                "date": "1991-09-06",
                "datePublication": "1991-09-07",
                "etat": "VIGUEUR",
            }]})
        if request.url.path.endswith("/consult/legiPart"):
            body = json.loads(request.content)
            assert body["textId"] == "LEGITEXT000052196548"
            return httpx.Response(200, json={"text": {
                "id": "LEGITEXT000052196548", "texte": full_text,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts(
        "décret n° 91-875", date(2026, 11, 19)
    )
    assert len(results) == 1
    assert results[0]["official_number"] == "91-875"
    assert results[0]["nor"] == "INTB9100377D"
    assert results[0]["source_id"] == "LEGITEXT000052196548"
    assert results[0]["full_text"] == full_text.strip()


@pytest.mark.asyncio
async def test_regulatory_search_prefers_complete_requested_article_sections(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    text_id = "LEGITEXT000012345678"
    full_text = (
        "Préambule sans rapport avec la demande.\n"
        "Article 37-1\nDisposition antérieure sans rapport.\n"
        "Article 37-2\nDéclaration d'accident de service et certificat médical requis. "
        "L'agent adresse les pièces à l'autorité territoriale.\n"
        "Article 37-5\nL'autorité dispose d'un délai d'un mois pour instruire la déclaration.\n"
        "Article 37-9\nDisposition postérieure non demandée."
    )

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            payload = json.loads(request.content)
            criterion = payload["recherche"]["champs"][0]["criteres"][0]
            assert criterion["typeRecherche"] == "EXACTE"
            assert criterion["valeur"] == "87-602"
            return httpx.Response(200, json={"results": [{
                "id": text_id, "titre": "Décret n° 87-602 du 30 juillet 1987",
                "dateTexte": "1987-07-30",
            }]})
        if request.url.path.endswith("/consult/legiPart"):
            return httpx.Response(200, json={"id": text_id, "texte": full_text})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts(
        "décret n° 87-602 articles 37-2 37-5 CITIS accident déclaration imputabilité",
        date(2026, 11, 22),
    )
    assert len(results) == 1
    assert "Article 37-2" in results[0]["excerpt"]
    assert "Article 37-5" in results[0]["excerpt"]
    assert "Article 37-1" not in results[0]["excerpt"]
    assert "Article 37-9" not in results[0]["excerpt"]
    assert results[0]["full_text"] == full_text


def test_requested_excerpt_extracts_targeted_amendments_from_long_decree_article():
    prefix = "Article 3\n" + ("Disposition générale sans lien avec le CITIS. " * 450)
    full_text = (
        prefix
        + "\n2° L'article 13-2 est remplacé par les dispositions suivantes :\n"
        + "« Art. 13-2. - La décision relative au temps partiel thérapeutique intervient au plus tard trente jours. »\n"
        + "3° L'article 13-5 est remplacé par les dispositions suivantes :\n"
        + "« Art. 13-5. - Les conclusions médicales peuvent être contestées devant le conseil médical. »\n"
        + "11° Le 2° de l'article 37-2 est remplacé par les dispositions suivantes :\n"
        + "« Un certificat médical indique la nature et le siège des lésions. »\n"
        + "12° Après l'article 37-9, il est inséré un article 37-9-1 ainsi rédigé :\n"
        + "« Art. 37-9-1. - Les dispositions des articles 26-1, 28, 31-2 et 34-1 s'appliquent au CITIS. »\n"
        + "13° Les articles 13-4, 13-6 et 37-15 sont abrogés."
    )
    citis = LegifranceConnector._requested_article_excerpt(
        full_text,
        "décret n° 2026-705 article 3 modifie articles 37-2 et 37-9-1 CITIS",
    )
    assert "nature et le siège des lésions" in citis
    assert "s'appliquent au CITIS" in citis
    assert "temps partiel thérapeutique" not in citis
    assert len(citis) < 5000

    tpt = LegifranceConnector._requested_article_excerpt(
        full_text,
        "décret n° 2026-705 article 3 modifie articles 13-2 et 13-5 temps partiel thérapeutique",
    )
    assert "trente jours" in tpt
    assert "contestées devant le conseil médical" in tpt
    assert "s'appliquent au CITIS" not in tpt


@pytest.mark.asyncio
async def test_legifrance_bounds_concurrent_requests_and_refreshes_oauth_once(monkeypatch):
    import asyncio

    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    class TrackingTransport(httpx.AsyncBaseTransport):
        def __init__(self):
            self.active = 0
            self.max_active = 0
            self.token_calls = 0

        async def handle_async_request(self, request):
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                await asyncio.sleep(0.005)
                if request.url.path == "/api/oauth/token":
                    self.token_calls += 1
                    return httpx.Response(
                        200, json={"access_token": "shared-token", "expires_in": 3600},
                        request=request,
                    )
                return httpx.Response(200, json={"ok": True}, request=request)
            finally:
                self.active -= 1

        async def aclose(self):
            return None

    transport = TrackingTransport()
    connector = LegifranceConnector(transport=transport)
    results = await asyncio.gather(*[
        connector._request("GET", "/diagnostic") for _ in range(16)
    ])

    assert len(results) == 16
    assert all(result == {"ok": True} for result in results)
    assert transport.token_calls == 1
    assert transport.max_active <= 4


@pytest.mark.parametrize(
    ("nature", "title", "expected"),
    [
        ("DECRET", "Texte réglementaire", "DECREE"),
        ("ARRETE", "Texte réglementaire", "ORDER"),
        ("LOI", "Texte législatif", "LAW"),
        ("ORDONNANCE", "Texte", "ORDONNANCE"),
        ("CIRCULAIRE", "Instruction", "CIRCULAR"),
        ("NATURE_INCONNUE", "Acte administratif non qualifié", "OTHER"),
        (None, "Décret n° 2002-60", "DECREE"),
        (None, "Loi n° 2024-100", "LAW"),
        (None, "Code général de la fonction publique", "CODE"),
        (None, "Acte administratif non qualifié", "OTHER"),
    ],
)
def test_loda_document_kind_uses_official_nature_and_never_defaults_unknown_to_law(
    nature, title, expected,
):
    from app.legifrance import _loda_document_kind

    assert _loda_document_kind(nature, title, None) == expected


@pytest.mark.parametrize(
    ("raw_status", "expected"),
    [
        ("VIGUEUR", "IN_FORCE"),
        ("ABROGE", "REPEALED"),
        ("ABROGÉ", "REPEALED"),
        ("PÉRIMÉ", "NOT_IN_FORCE"),
        ("NON EN VIGUEUR", "NOT_IN_FORCE"),
        ("PLUS EN VIGUEUR", "NOT_IN_FORCE"),
        ("ABROGÉ PARTIELLEMENT", "UNKNOWN"),
        ("VIGUEUR DIFFÉRÉE", "UNKNOWN"),
        (None, "UNKNOWN"),
    ],
)
def test_loda_version_status_does_not_promote_qualified_or_negative_labels(raw_status, expected):
    from app.legifrance import _loda_version_status

    assert _loda_version_status(raw_status) == expected

@pytest.mark.asyncio
async def test_code_article_keeps_compact_display_excerpt_and_expanded_analysis_excerpt(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    clauses = [
        f"La rémunération et les indemnités des agents sont encadrées par la disposition numéro {index}."
        for index in range(35)
    ]
    exception = "Toutefois, l'indemnité de rémunération n'est pas due lorsque les conditions prévues ne sont pas réunies."
    full_text = "\\n".join(["Article L. 123-4.", *clauses, exception])

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": ARTICLE_ID}]})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {
                "id": ARTICLE_ID, "num": "L. 123-4",
                "nomCode": "Code général de la fonction publique",
                "texte": full_text,
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles(
        "article L. 123-4 rémunération indemnité", date(2026, 11, 24),
    )

    assert len(results) == 1
    assert len(results[0]["excerpt"]) <= 1800
    assert len(results[0]["analysis_excerpt"]) > 1800
    assert exception in results[0]["analysis_excerpt"]
    assert exception not in results[0]["excerpt"]

@pytest.mark.asyncio
async def test_legifrance_invalid_client_is_classified_without_logging_provider_details(
    monkeypatch, caplog,
):
    monkeypatch.setattr(settings, "legifrance_environment", "sandbox")
    monkeypatch.setattr(settings, "legifrance_client_id", "configured-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "never-log-this-secret")

    def handler(request):
        assert request.url.path == "/api/oauth/token"
        return httpx.Response(
            400,
            json={
                "error": "invalid_client",
                "error_description": "invalid client never-log-this-secret",
            },
        )

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    caplog.set_level("WARNING", logger="dikevia.legifrance")

    with pytest.raises(LegifranceUnavailable, match="invalid_client"):
        await connector._get_token()

    assert "PISTE_OAUTH_TOKEN_REJECTED status=400 error_code=invalid_client" in caplog.text
    assert "never-log-this-secret" not in caplog.text
    assert "error_description" not in caplog.text



@pytest.mark.asyncio
async def test_code_article_consultations_are_parallel_bounded_and_stably_ordered(monkeypatch):
    """Slow PISTE article reads run concurrently, without bypassing legal controls."""
    import asyncio

    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    ids = [f"LEGIARTI00000000000{i}" for i in range(10)]
    active = 0
    peak = 0

    async def handler(request):
        nonlocal active, peak
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": item} for item in ids]})
        if request.url.path.endswith("/consult/getArticle"):
            article_id = json.loads(request.content)["id"]
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.03 if article_id != ids[0] else 0.06)
            finally:
                active -= 1
            return httpx.Response(200, json={"article": {
                "id": article_id,
                "num": "L. 712-12",
                "nomCode": "Code général de la fonction publique",
                "dateDebut": "2022-03-01",
                "texte": "Texte officiel applicable à la fonction publique territoriale.",
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles("article L712-12", date(2026, 12, 1))
    assert 1 < peak <= 4
    assert len(results) == 10
    assert [row["source_id"] for row in results] == ids
    assert all(row["version_status"] == "IN_FORCE_ON_REQUESTED_DATE" for row in results)


@pytest.mark.asyncio
async def test_loda_consultations_are_parallel_bounded_and_stably_ordered(monkeypatch):
    import asyncio

    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    ids = [f"LEGITEXT00000000000{i}" for i in range(6)]
    active = 0
    peak = 0

    async def handler(request):
        nonlocal active, peak
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{
                "id": identifier, "titre": "Décret n° 87-602 de test", "etat": "VIGUEUR",
            } for identifier in ids]})
        assert request.url.path.endswith("/consult/legiPart")
        identifier = json.loads(request.content)["textId"]
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.03 if identifier == ids[0] else 0.01)
            if identifier == ids[1]:
                raise httpx.ReadTimeout("Consultation timed out", request=request)
            return httpx.Response(200, json={
                "textId": identifier,
                "texte": "Ce texte réglementaire décrit les conditions de travail des agents territoriaux. " * 3,
            })
        finally:
            active -= 1

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts("décret n° 87-602", date(2026, 12, 2), 6)
    assert 1 < peak <= 4
    assert [row["source_id"] for row in results] == [ids[0], *ids[2:]]


@pytest.mark.asyncio
async def test_code_article_one_failed_consultation_does_not_discard_verified_siblings(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    ids = [f"LEGIARTI00000000000{i}" for i in range(3)]

    async def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": item} for item in ids]})
        if request.url.path.endswith("/consult/getArticle"):
            article_id = json.loads(request.content)["id"]
            if article_id == ids[1]:
                return httpx.Response(503)
            if article_id == ids[2]:
                return httpx.Response(200, json={"article": {
                    "id": article_id, "num": "L. 712-12",
                    "dateDebut": "2027-01-01",
                    "texte": "Cette version future n'est pas applicable à la date des faits.",
                }})
            return httpx.Response(200, json={"article": {
                "id": article_id, "num": "L. 712-12",
                "dateDebut": "2022-03-01",
                "texte": "Article en vigueur applicable à la date demandée.",
            }})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_code_articles("article L712-12", date(2026, 12, 1))
    assert [row["source_id"] for row in results] == [ids[0]]


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_all", [False, True])
async def test_loda_keeps_verified_siblings_and_distinguishes_total_consult_failure(monkeypatch, fail_all):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    ids = ["LEGITEXT000000000001", "LEGITEXT000000000002"]

    async def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": item, "titre": "Décret n° 2002-60"} for item in ids]})
        selected = json.loads(request.content)["textId"]
        if selected == ids[0] or fail_all:
            return httpx.Response(503)
        return httpx.Response(200, json={"text": {"id": selected, "texte": "Règle réglementaire. " * 20}})

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    if fail_all:
        with pytest.raises(LegifranceUnavailable, match="Toutes les consultations LODA"):
            await connector.search_regulatory_texts("décret n° 2002-60", date(2026, 12, 2))
    else:
        results = await connector.search_regulatory_texts("décret n° 2002-60", date(2026, 12, 2))
        assert [row["source_id"] for row in results] == [ids[1]]


@pytest.mark.asyncio
async def test_code_search_reports_total_consult_failure_instead_of_empty_search(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")

    async def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": "LEGIARTI000000000001"}]})
        return httpx.Response(503)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    with pytest.raises(LegifranceUnavailable, match="Toutes les consultations du code"):
        await connector.search_code_articles("article L822-22", date(2026, 12, 2))


@pytest.mark.asyncio
async def test_search_429_cooldown_preserves_direct_consultation(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    searches = 0

    def handler(request):
        nonlocal searches
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            searches += 1
            if searches == 1:
                return httpx.Response(429, headers={"Retry-After": "120"})
            return httpx.Response(200, json={"results": []})
        if request.url.path.endswith("/consult/getArticle"):
            return httpx.Response(200, json={"article": {"id": ARTICLE_ID}})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    with pytest.raises(LegifranceUnavailable, match="429"):
        await connector._request("POST", "/search")
    import time
    assert connector._search_quota_until - time.monotonic() > 110
    with pytest.raises(LegifranceUnavailable, match="429"):
        await connector._request("POST", "/search")
    assert searches == 1
    assert (await connector._request("POST", "/consult/getArticle"))["article"]["id"] == ARTICLE_ID
    connector._search_quota_until = 0.0
    assert await connector._request("POST", "/search") == {"results": []}
    assert searches == 2


@pytest.mark.parametrize("header, expected", [(None, 60), ("bad", 60), ("120", 120), ("0", 1)])
def test_piste_search_retry_delay(header, expected):
    from app.legifrance import _search_retry_delay
    headers = {"Retry-After": header} if header is not None else {}
    assert _search_retry_delay(httpx.Response(429, headers=headers)) == expected
@pytest.mark.asyncio
@pytest.mark.parametrize("consolidated_match", [True, False])
async def test_loda_exact_number_has_one_dated_fallback_without_promoting_jorf_or_cross_references(
    monkeypatch, consolidated_match,
):
    connector = LegifranceConnector()
    searches = []
    consultations = []
    date_scoped = date(2026, 12, 3)
    consolidated_id = "LEGITEXT000012345678"
    unrelated_id = "LEGITEXT000023456789"

    async def request(method, path, *, json_body):
        if path == "/search":
            query = json_body["recherche"]
            searches.append(query)
            if len(searches) == 1:
                return {"results": []}
            candidates = [
                {
                    "id": "JORFTEXT000041894324",
                    "title": "Décret n° 2020-592 relatif aux heures complémentaires",
                    "linked_text": {"id": unrelated_id, "title": "Texte cité dans le décret"},
                },
                {"id": unrelated_id, "title": "Décret n° 2026-101 modifiant le décret n° 2020-592"},
            ]
            if consolidated_match:
                candidates.append({
                    "titles": [{
                        "id": consolidated_id,
                        "title": "Décret n° 2020-592 relatif aux heures complémentaires",
                    }],
                    "nature": "DECRET",
                    "etat": "VIGUEUR",
                })
            return {"results": candidates}
        consultations.append(json_body)
        return {
            "id": json_body["textId"],
            "texte": "Règles relatives aux heures complémentaires dans la fonction publique territoriale. " * 3,
        }

    monkeypatch.setattr(connector, "_request", request)
    sources = await connector.search_regulatory_texts(
        "décret n° 2020-592 relatif aux heures complémentaires", date_scoped,
    )
    assert [query["champs"][0]["typeChamp"] for query in searches] == ["NUM", "ALL"]
    assert searches[0]["filtres"] == searches[1]["filtres"] == [{
        "facette": "DATE_VERSION", "singleDate": connector._date_epoch_ms(date_scoped),
    }]
    assert [source["source_id"] for source in sources] == ([consolidated_id] if consolidated_match else [])
    assert [item["textId"] for item in consultations] == ([consolidated_id] if consolidated_match else [])


@pytest.mark.asyncio
async def test_parallel_searches_reuse_the_same_piste_payload_only_within_the_turn(monkeypatch):
    from app.config import settings
    from app.legifrance import LegifranceConnector

    monkeypatch.setattr(settings, "legifrance_client_id", "mock-id")
    monkeypatch.setattr(settings, "legifrance_client_secret", "mock-secret")
    paths = []

    async def transport(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "mock-token", "expires_in": 3600})
        return httpx.Response(200, json={"results": []})

    connector = LegifranceConnector(transport=httpx.MockTransport(transport))
    payload = {"fond": "LODA_DATE", "recherche": {"dateVersion": 1796342400000}}
    with connector.public_consultation_scope("first"):
        await asyncio.gather(
            connector._request("POST", "/search", json_body=payload),
            connector._request("POST", "/search", json_body=dict(reversed(list(payload.items())))),
        )
        assert sum(path.endswith("/search") for path in paths) == 1
        await connector._request("POST", "/search", json_body={**payload, "fond": "CODE_DATE"})
        assert sum(path.endswith("/search") for path in paths) == 2
        # The orchestrator re-enters the scope for a refinement pass.
        with connector.public_consultation_scope("first"):
            await connector._request("POST", "/search", json_body=payload)
            assert sum(path.endswith("/search") for path in paths) == 2
        # An unrelated request must never inherit these cached payloads.
        with connector.public_consultation_scope("unrelated"):
            await connector._request("POST", "/search", json_body=payload)
            assert sum(path.endswith("/search") for path in paths) == 3
        await connector._request("POST", "/search", json_body=payload)
        assert sum(path.endswith("/search") for path in paths) == 3

    with connector.public_consultation_scope("second"):
        await connector._request("POST", "/search", json_body=payload)
    assert sum(path.endswith("/search") for path in paths) == 4


@pytest.mark.asyncio
async def test_graph_exact_id_requires_identity_and_date_search(monkeypatch):
    connector = LegifranceConnector()
    calls = []

    async def request(method, path, *, json_body):
        calls.append((path, json_body))
        if path == "/consult/getArticle":
            return {"article": {"id": ARTICLE_ID, "num": "L. 123-4",
                    "nomCode": "Code général de la fonction publique",
                    "dateDebut": "2025-01-01", "etat": "VIGUEUR",
                    "texte": "Texte officiel de test."}}
        assert path == "/search"
        assert json_body["fond"] == "CODE_DATE"
        assert json_body["recherche"]["filtres"][1]["singleDate"] == connector._date_epoch_ms(date(2026, 12, 6))
        return {"results": [{"id": ARTICLE_ID}, {"id": "LEGIARTI000000000001"}]}

    monkeypatch.setattr(connector, "_request", request)
    with connector.public_consultation_scope("graph-test"):
        result = await connector.search_code_articles(ARTICLE_ID, date(2026, 12, 6))
    assert [item["source_id"] for item in result] == [ARTICLE_ID]
    assert [path for path, _ in calls] == ["/consult/getArticle", "/search"]


@pytest.mark.asyncio
@pytest.mark.parametrize("detail", [
    {"article": {"id": "LEGIARTI000000000001", "num": "L123-4", "nomCode": "CGFP"}},
    {"article": {"id": ARTICLE_ID, "num": "5", "texte": "Article réglementaire"}},
])
async def test_graph_exact_id_rejects_missing_or_mismatched_metadata(monkeypatch, detail):
    connector = LegifranceConnector()

    async def request(method, path, *, json_body):
        assert path == "/consult/getArticle"
        return detail

    monkeypatch.setattr(connector, "_request", request)
    assert await connector.search_code_articles(ARTICLE_ID, date(2026, 12, 6)) == []


@pytest.mark.asyncio
async def test_graph_exact_id_not_returned_for_requested_date(monkeypatch):
    connector = LegifranceConnector()

    async def request(method, path, *, json_body):
        if path == "/consult/getArticle":
            assert json_body["id"] == ARTICLE_ID
            return {"article": {"id": ARTICLE_ID, "num": "L123-4", "nomCode": "CGFP"}}
        return {"results": [{"id": "LEGIARTI000000000001"}]}

    monkeypatch.setattr(connector, "_request", request)
    assert await connector.search_code_articles(ARTICLE_ID, date(2026, 12, 6)) == []


@pytest.mark.asyncio
async def test_quota_reads_coalesce_only_within_turn(monkeypatch):
    connector = LegifranceConnector()
    calls = []

    async def restore():
        calls.append(True)
        await asyncio.sleep(0.01)

    monkeypatch.setattr(connector, "_restore_search_quota", restore)
    with connector.public_consultation_scope("first"):
        await asyncio.gather(*(connector._refresh_search_quota_for_turn() for _ in range(8)))
        assert len(calls) == 1
        state = connector._consultations.get()
        state.quota_checked_at -= 2
        await connector._refresh_search_quota_for_turn()
        assert len(calls) == 2

    with connector.public_consultation_scope("second"):
        await connector._refresh_search_quota_for_turn()
        assert len(calls) == 3

    await connector._refresh_search_quota_for_turn()
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_coalesced_quota_refresh_preserves_active_cooldown(monkeypatch):
    import time
    connector = LegifranceConnector()
    calls = []

    async def restore():
        calls.append(True)
        connector._search_quota_until = time.monotonic() + 60

    monkeypatch.setattr(connector, "_restore_search_quota", restore)
    with connector.public_consultation_scope("first"):
        await asyncio.gather(*(connector._refresh_search_quota_for_turn() for _ in range(4)))
        assert len(calls) == 1
        assert connector._search_quota_until > time.monotonic()


@pytest.mark.asyncio
async def test_loda_reuses_text_extraction_only_for_same_dated_response_and_turn(monkeypatch):
    connector = LegifranceConnector()
    text_id = "LEGITEXT000005632103"
    text = "Règles relatives aux indemnités des agents territoriaux. " * 4
    consultations, extractions = [], []
    original_extract = connector._extract_text

    async def request(method, path, *, json_body):
        if path == "/search":
            return {"results": [{"id": text_id, "titre": "Décret n° 2002-60", "etat": "VIGUEUR"}]}
        consultations.append(json_body)
        await asyncio.sleep(0)
        return {"id": text_id, "texte": text}

    def extract(detail):
        extractions.append(True)
        return original_extract(detail)

    monkeypatch.setattr(connector, "_request", request)
    monkeypatch.setattr(connector, "_extract_text", extract)
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", True)
    day = date(2026, 12, 3)
    with connector.public_consultation_scope("first"):
        rows = await asyncio.gather(
            connector.search_regulatory_texts("indemnités agents", day),
            connector.search_regulatory_texts("indemnités horaires", day),
            connector.search_regulatory_texts("indemnités agents", date(2026, 12, 2)),
        )
        assert all(row and row[0]["full_text"] == text.strip() for row in rows)
        state = connector._consultations.get()
        assert state.loda_extractions == 2
        assert state.loda_text_reuses == 1
        assert len(consultations) == len(extractions) == 2
    with connector.public_consultation_scope("second"):
        assert await connector.search_regulatory_texts("indemnités agents", day)
        assert len(consultations) == len(extractions) == 3
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", False)
    with connector.public_consultation_scope("disabled"):
        await connector.search_regulatory_texts("indemnités agents", day)
        await connector.search_regulatory_texts("indemnités horaires", day)
        assert len(consultations) == 4
        assert len(extractions) == 5


def test_loda_extraction_cache_never_admits_mismatched_response(monkeypatch):
    connector = LegifranceConnector()
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", True)
    text_id = "LEGITEXT000005632103"
    stamp = connector._date_epoch_ms(date(2026, 12, 3))
    detail = {"id": "LEGITEXT000000000001", "texte": "Texte synthétique de contrôle. " * 5}
    with connector.public_consultation_scope("test"):
        state = connector._consultations.get()
        state.responses[(connector.environment, "/consult/legiPart",
                         (("date", stamp), ("textId", text_id)))] = detail
        assert connector._verified_loda_text(detail, text_id, stamp)[0] is False
        assert connector._verified_loda_text(detail, text_id, stamp)[0] is False
        assert not state.loda_texts
        assert state.loda_extractions == 2
        assert state.loda_text_reuses == 0


def test_article_excerpt_pair_ranks_sentences_only_once(monkeypatch):
    import re
    from app.legifrance import LegifranceConnector

    rule = "Le report du congé annuel est autorisé."
    exception = "Toutefois, cette règle est soumise à une condition."
    text = ("Disposition indépendante. " * 400) + rule + " " + exception
    calls = []
    original = re.split

    def counted_split(pattern, value, *args, **kwargs):
        calls.append(pattern)
        return original(pattern, value, *args, **kwargs)

    monkeypatch.setattr(re, "split", counted_split)
    compact, expanded = LegifranceConnector._relevant_excerpts(text, "report congé annuel", (1800, 8000))
    assert len(calls) == 1
    assert compact == expanded == rule + " " + exception


def test_article_excerpt_pair_keeps_independent_rendering_budgets():
    from app.legifrance import LegifranceConnector

    rule = "Le report du congé annuel est autorisé."
    exception = "Toutefois, cette règle est soumise à une condition."
    text = ("Disposition indépendante. " * 400) + rule + " " + exception
    compact, expanded = LegifranceConnector._relevant_excerpts(
        text, "report congé annuel", (len(rule) + 3, 8000),
    )
    assert compact == rule
    assert expanded == rule + " " + exception


def test_article_excerpt_pair_preserves_complete_matching_article():
    from app.legifrance import LegifranceConnector

    target = "Article 2\nLe report du congé annuel est autorisé."
    text = "Article 1\n" + ("Disposition indépendante. " * 400) + "\n" + target
    assert LegifranceConnector._relevant_excerpts(text, "report congé annuel", (1800, 8000)) == (target, target)
    assert LegifranceConnector._relevant_excerpts("Texte court.", "de la", (5, 8000)) == ("Texte", "Texte court.")


def test_scoped_regulatory_excerpt_keeps_long_article_separate():
    # The competing article contains a highly ranked sentence but fewer
    # distinct search terms across its complete text.
    competing = "Article 1\n" + (
        "Le report du congé est autorisé. " * 20
    )
    target = (
        "Article 2\nLe congé annuel peut être reporté après une absence médicale.\n"
        + "Disposition indépendante applicable aux bénéficiaires.\n" * 36
        + "Toutefois, cette faculté est exclue dans certaines situations."
    )
    text = competing + "\n" + target
    compact, expanded = LegifranceConnector._relevant_excerpts(
        text, "report congé annuel absence médicale", (1800, 3500),
        preserve_article_scope=True,
    )
    assert len(target) > 1800 and len(target) < 3500
    assert "Le congé annuel peut être reporté" in compact
    assert "Le report du congé est autorisé." not in compact
    assert expanded == target
    assert "Toutefois" in expanded
    assert compact in expanded


def test_scoped_regulatory_excerpt_does_not_change_exact_short_article():
    target = "Article 2\nLe congé annuel peut être reporté après une absence médicale."
    text = "Article 1\nDisposition indépendante.\n" + target
    assert LegifranceConnector._relevant_excerpts(
        text, "congé annuel absence médicale", (1800, 3500), preserve_article_scope=True,
    ) == (target, target)


@pytest.mark.asyncio
@pytest.mark.parametrize("fragmented", [False, True])
async def test_loda_scoped_analysis_excerpt_keeps_full_article_and_not_other_provisions(monkeypatch, fragmented):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    monkeypatch.setattr(settings, "juris_explicit_coverage_enabled", True)
    text_id = "LEGITEXT000012345678"
    target = (
        "Article 2\nLe congé annuel peut être reporté après une absence médicale.\n"
        + "Disposition indépendante applicable aux bénéficiaires.\n" * 36
        + "Toutefois, cette faculté est exclue dans certaines situations."
    )
    if fragmented:
        target += "\nLe report du congé annuel reste soumis aux exceptions précisées ci-dessus."
    full_text = "Article 1\n" + ("Le report du congé est autorisé. " * 20) + "\n" + target

    def handler(request):
        if request.url.path == "/api/oauth/token":
            return httpx.Response(200, json={"access_token": "unit-token", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{
                "id": text_id, "titre": "Décret n° 85-1250 du 26 novembre 1985",
                "dateTexte": "1985-11-26",
            }]})
        if request.url.path.endswith("/consult/legiPart"):
            return httpx.Response(200, json={"id": text_id, "texte": full_text})
        return httpx.Response(404)

    connector = LegifranceConnector(transport=httpx.MockTransport(handler))
    results = await connector.search_regulatory_texts(
        "décret n° 85-1250 report congé annuel absence médicale", date(2026, 12, 12),
    )
    assert len(results) == 1
    record = results[0]
    assert len(record["excerpt"]) <= 1800
    assert "Le report du congé est autorisé." not in record["excerpt"]
    assert record["analysis_excerpt"] == target
    assert record["analysis_excerpt"] in record["full_text"]
    if fragmented:
        assert " … " in record["excerpt"]
        assert record["excerpt"] not in record["analysis_excerpt"]
        assert all(part in target for part in record["excerpt"].split(" … "))
    else:
        assert record["excerpt"] in record["analysis_excerpt"]


def test_expanded_regulatory_passage_requires_literal_ordered_fragments():
    first = "La règle initiale est applicable."
    last = "Toutefois, cette règle connaît une exception."
    text = first + " " + ("Disposition intermédiaire. " * 10) + last
    expand = LegifranceConnector._expanded_regulatory_passage
    assert expand(text, first + " … " + last, text) == text
    assert expand(text, last + " … " + first, text) == ""
    assert expand(text, first + " … Texte inventé.", text) == ""
    assert expand(text, first + " … " + last, text.replace("exception", "condition")) == ""
    assert expand(text, first + " … ", text) == ""
    assert expand(text, first + " … " + last, first + " … " + last) == ""


def test_explicit_regulatory_refs_ignore_numbers_in_other_query_terms():
    assert LegifranceConnector._requested_regulatory_refs(
        "décret n° 91-875 articles 2, 3 et 5-1 IFSE durée 22 mois décret 2014-513"
    ) == ["2", "3", "5-1"]
    assert LegifranceConnector._requested_regulatory_refs(
        "article 5-1 et article 5-2 report congés 15 mois"
    ) == ["5-1", "5-2"]
    assert LegifranceConnector._requested_regulatory_refs(
        "articles L. 714-4 régime indemnitaire décret 91-875"
    ) == []


def test_strict_regulatory_selection_keeps_simple_and_compound_articles():
    first = "Article 2\nDisposition initiale applicable aux agents."
    unrelated = "Article 3\nDisposition sans rapport."
    last = "Article 5-1\nDisposition complémentaire et exception."
    text = "\n".join([first, unrelated, last])
    query = "articles 2 et 5-1 conditions 22 mois"
    assert LegifranceConnector._requested_article_excerpt(
        text, query, strict_references=True,
    ) == first + "\n\n" + last
    assert LegifranceConnector._requested_article_excerpt(
        text, query, max_chars=30, strict_references=True,
    ) == ""


def test_strict_regulatory_selection_preserves_existing_amendment_path():
    text = ("Article 3\nDisposition générale.\n"
            "2° L'article 13-2 est remplacé par les dispositions suivantes :\n"
            "« La décision intervient dans les conditions prévues. »\n"
            "3° L'article 37-2 est remplacé par les dispositions suivantes :\n"
            "« Un certificat médical est requis. »")
    selected = LegifranceConnector._requested_article_excerpt(
        text, "article 3 modifie articles 37-2 CITIS", strict_references=True,
    )
    assert "Un certificat médical est requis." in selected
    assert "La décision intervient" not in selected
