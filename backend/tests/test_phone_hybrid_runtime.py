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
