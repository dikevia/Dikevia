from datetime import date

import httpx
import pytest

from app.phone_documentary_gateway import DocumentaryGateway, GatewayUnavailable

DAY = date(2026, 12, 7)


def gateway(handler):
    return DocumentaryGateway(access_token="test.access", id_token="test.id",
                              organization_id="00000000-0000-4000-8000-000000000001",
                              transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_corpus_discovery_keeps_dates_and_authentication():
    def handler(request):
        assert request.method == "GET"
        assert request.url.scheme == "https"
        assert request.url.host == "dikevia-vector-beta-staging.onrender.com"
        assert request.url.path == "/api/v1/legal/knowledge/search"
        assert request.headers["authorization"] == "Bearer test.access"
        assert request.url.params["effective_date"] == DAY.isoformat()
        assert request.url.params["limit"] == "3"
        return httpx.Response(200, json={"requested_date": DAY.isoformat(),
                                         "results": [{"source_id": "test"}]})
    result = await gateway(handler).search("corpus", public_query="temps partiel",
                                           effective_date=DAY, limit=3)
    assert result["status"] == "DISCOVERY_ONLY"
    assert result["results"] == [{"source_id": "test"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("status,code", [(302, "UPSTREAM_UNAVAILABLE"), (429, "RATE_LIMITED"),
                                        (401, "AUTHORIZATION_REQUIRED"), (503, "UPSTREAM_UNAVAILABLE")])
async def test_no_redirect_or_automatic_retry(status, code):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, headers={"location": "https://example.invalid/"})
    with pytest.raises(GatewayUnavailable, match=code):
        await gateway(handler).search("piste", public_query="temps partiel", effective_date=DAY)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_mismatched_date_is_not_accepted():
    def handler(request):
        return httpx.Response(200, json={"requested_date": "2025-01-01", "results": []})
    with pytest.raises(GatewayUnavailable, match="INVALID_SEARCH_RESPONSE"):
        await gateway(handler).search("jurisprudence", public_query="IFSE", effective_date=DAY)


@pytest.mark.asyncio
async def test_arbitrary_routes_and_ids_are_not_accepted():
    def handler(request):
        pytest.fail("No network call expected")
    client = gateway(handler)
    with pytest.raises(ValueError):
        await client.search("https://example.invalid", public_query="IFSE", effective_date=DAY)
    with pytest.raises(ValueError):
        await client.consult_decision("../admin")


@pytest.mark.asyncio
async def test_decision_is_discovery_only():
    def handler(request):
        assert request.url.path.endswith("/CETATEXT000000000001")
        return httpx.Response(200, json={"verification_status": "TEXTE_INTEGRAL_OFFICIEL_ID_VERIFIE",
                                         "decision": {"text": "Extrait de test"}})
    result = await gateway(handler).consult_decision("CETATEXT000000000001")
    assert result["status"] == "DISCOVERY_ONLY"
