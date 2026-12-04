"""Shared cooldown must survive connector recreation without blocking consultation."""
import httpx
import pytest
from app import db
from app.config import settings
from app.legifrance import LegifranceConnector, LegifranceUnavailable


@pytest.mark.asyncio
async def test_search_cooldown_shared_across_connector_instances(monkeypatch):
    monkeypatch.setattr(settings, "legifrance_client_id", "test-client")
    monkeypatch.setattr(settings, "legifrance_client_secret", "test-secret")
    stored = {}
    calls = []

    class FakePool:
        def acquire(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def fetchval(self, sql, environment):
            return stored.get(environment)

        async def execute(self, sql, environment, delay):
            stored[environment] = max(stored.get(environment, 0), delay)

    monkeypatch.setattr(db, "get_pool", lambda: FakePool())

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "test", "expires_in": 3600})
        if request.url.path.endswith("/search"):
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(200, json={"article": {"id": "test"}})

    first = LegifranceConnector(transport=httpx.MockTransport(handler))
    with pytest.raises(LegifranceUnavailable, match="429"):
        await first._request("POST", "/search")
    second = LegifranceConnector(transport=httpx.MockTransport(handler))
    before = len(calls)
    with pytest.raises(LegifranceUnavailable, match="429"):
        await second._request("POST", "/search")
    assert len(calls) == before
    assert (await second._request("POST", "/consult/getArticle"))["article"]["id"] == "test"
