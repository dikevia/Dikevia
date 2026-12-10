"""No external calls: prove restricted local entry point preserves remote API contract."""
import httpx
import pytest

from app.phone_hybrid_runtime import create_app

HEADERS = {"Authorization": "Bearer test.access", "X-OIDC-ID-Token": "test.id",
           "X-Organization-ID": "00000000-0000-4000-8000-000000000001"}


def local(handler):
    app = create_app(httpx.MockTransport(handler))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                             base_url="http://127.0.0.1:18000")


@pytest.mark.asyncio
async def test_local_health_is_explicit_about_remaining_cloud_work():
    def forbidden(request):
        pytest.fail("Health must not call Render")
    async with local(forbidden) as client:
        response = await client.get("/ready")
        assert response.json() == {"status": "LOCAL_BRIDGE_READY", "orchestrator": "RENDER",
                                   "local_models": "NOT_CONNECTED", "remote_readiness": "NOT_CHECKED"}


@pytest.mark.asyncio
async def test_chat_preserves_answer_and_verification_status():
    expected = {"answer": "Réponse documentaire", "verification_status": "PARTIELLEMENT_VERIFIE"}
    def handler(request):
        assert request.url.host == "dikevia-vector-beta-staging.onrender.com"
        assert request.url.scheme == "https"
        assert request.url.path == "/api/v1/chat/ask"
        assert request.headers["authorization"] == "Bearer test.access"
        assert request.headers["x-oidc-id-token"] == "test.id"
        assert "cookie" not in request.headers
        assert request.method == "POST"
        return httpx.Response(200, json=expected)
    async with local(handler) as client:
        response = await client.post("/api/v1/chat/ask", headers=HEADERS,
                                     json={"question": "Temps partiel"})
    assert response.status_code == 200 and response.json() == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,headers,status", [
    ("GET", "/api/v1/platform/private-members", HEADERS, 404),
    ("GET", "/api/v1/organizations", {}, 401),
    ("GET", "/api/v1/organizations?url=https://example.invalid", HEADERS, 400),
    ("GET", "/api/v1/organizations", {**HEADERS, "Host": "example.invalid"}, 400),
    ("POST", "/api/v1/chat/ask", {**HEADERS, "Content-Type": "text/plain"}, 415),
])
async def test_rejects_unexpected_routes_and_headers(method, path, headers, status):
    def forbidden(request):
        pytest.fail("Rejected request reached the upstream")
    async with local(forbidden) as client:
        response = await client.request(method, path, headers=headers)
        assert response.status_code == status


@pytest.mark.asyncio
@pytest.mark.parametrize("status,expected", [(302, 502), (429, 429), (503, 503)])
async def test_no_retry_or_redirect(status, expected):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, json={"detail": "test"},
                              headers={"location": "https://example.invalid", "retry-after": "10"})
    async with local(handler) as client:
        response = await client.get("/api/v1/organizations", headers=HEADERS)
    assert response.status_code == expected
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_upstream_session_cookies_not_reused():
    def handler(request):
        assert "cookie" not in request.headers
        return httpx.Response(200, json=[], headers={"set-cookie": "session=test; Path=/"})
    async with local(handler) as client:
        for _ in range(2):
            assert (await client.get("/api/v1/organizations", headers=HEADERS)).status_code == 200


DOSSIER = "/api/v1/chat/conversations/00000000-0000-4000-8000-000000000002/dossier"


@pytest.mark.asyncio
async def test_dossier_routes_preserve_auth_and_pdf_contract():
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path))
        assert request.headers["authorization"] == HEADERS["Authorization"]
        assert request.headers["x-organization-id"] == HEADERS["X-Organization-ID"]
        if request.url.path.endswith("/pdf"):
            assert request.headers["accept"] == "application/pdf"
            return httpx.Response(200, content=b"%PDF-1.4\n%%EOF", headers={"content-type": "application/pdf"})
        if request.method == "POST":
            assert request.content == b""
        if request.method == "PUT":
            assert b"expected_updated_at" in request.content
        return httpx.Response(201 if request.method == "POST" else 200, json={"content": {}})
    async with local(handler) as client:
        assert (await client.get(DOSSIER, headers=HEADERS)).status_code == 200
        assert (await client.post(DOSSIER, headers=HEADERS)).status_code == 201
        assert (await client.put(DOSSIER, headers=HEADERS, json={"expected_updated_at": "test"})).status_code == 200
        response = await client.get(DOSSIER + "/pdf", headers=HEADERS)
        assert response.content.startswith(b"%PDF-")
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["cache-control"] == "no-store"
    assert len(calls) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("route,query", [
    ("/api/v1/legal/knowledge/search", {"q": "Temps partiel", "effective_date": "2026-12-08", "limit": "12"}),
    ("/api/v1/legal/jurisprudence/administrative/search", {"q": "Sanction disciplinaire"}),
])
async def test_library_query_forwarded_without_broadening_scope(route, query):
    def handler(request):
        assert request.url.path == route
        assert dict(request.url.params) == query
        assert request.headers["x-oidc-id-token"] == HEADERS["X-OIDC-ID-Token"]
        return httpx.Response(200, json={"results": []})
    async with local(handler) as client:
        assert (await client.get(route, params=query, headers=HEADERS)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "/api/v1/legal/knowledge/search?q=abc&q=def",
    "/api/v1/legal/knowledge/search?q=abc&effective_date=2026-02-30",
    "/api/v1/legal/knowledge/search?q=abc&limit=100",
    "/api/v1/legal/jurisprudence/administrative/search?q=abc&limit=12",
    "/api/v1/legal/knowledge/search?q=abc&url=https://example.invalid",
    "/api/v1/legal/knowledge/search",
])
async def test_library_rejects_unexpected_query_before_network(path):
    def forbidden(request):
        pytest.fail("Invalid query reached upstream")
    async with local(forbidden) as client:
        assert (await client.get(path, headers=HEADERS)).status_code == 400


@pytest.mark.asyncio
async def test_pdf_rejects_non_pdf_success_and_preserves_json_error():
    def handler(request):
        return httpx.Response(200, content=b"not a pdf", headers={"content-type": "application/pdf"})
    async with local(handler) as client:
        assert (await client.get(DOSSIER + "/pdf", headers=HEADERS)).status_code == 502
        assert (await client.get(DOSSIER + "/pdf")).status_code == 401
    def denied(request):
        return httpx.Response(403, json={"detail": "Accès refusé"})
    async with local(denied) as client:
        response = await client.get(DOSSIER + "/pdf", headers=HEADERS)
        assert response.status_code == 403
        assert response.json() == {"detail": "Accès refusé"}


@pytest.mark.asyncio
async def test_dossier_creation_refuses_unexpected_body():
    def forbidden(request):
        pytest.fail("Unexpected creation body reached upstream")
    async with local(forbidden) as client:
        assert (await client.post(DOSSIER, headers=HEADERS, json={"content": "unexpected"})).status_code == 400


@pytest.mark.asyncio
async def test_dossier_refresh_and_editable_export_forward_only_the_expected_methods():
    from app.dossier_export import ODT_MIME, render_legal_dossier_odt
    document = render_legal_dossier_odt({"title": "Recette FPT"}, "test")
    reached = []

    def handler(request):
        reached.append(request.url.path)
        assert request.headers["authorization"] == HEADERS["Authorization"]
        assert request.headers["x-oidc-id-token"] == HEADERS["X-OIDC-ID-Token"]
        assert request.headers["x-organization-id"] == HEADERS["X-Organization-ID"]
        if request.url.path.endswith("/refresh"):
            import json
            assert json.loads(request.content) == {"expected_updated_at": "revision"}
            return httpx.Response(409, json={"detail": "Révision périmée"})
        assert request.headers["accept"] == ODT_MIME
        return httpx.Response(200, content=document, headers={"content-type": ODT_MIME})
    async with local(handler) as client:
        response = await client.post(DOSSIER + "/refresh", headers=HEADERS, json={"expected_updated_at": "revision"})
        assert response.status_code == 409 and response.json()["detail"] == "Révision périmée"
        response = await client.get(DOSSIER + "/odt", headers=HEADERS)
        assert response.content == document and response.headers["cache-control"] == "no-store"
        assert (await client.get(DOSSIER + "/refresh", headers=HEADERS)).status_code == 404
        assert (await client.post(DOSSIER + "/odt", headers=HEADERS)).status_code == 404
    assert reached == [DOSSIER + "/refresh", DOSSIER + "/odt"]
