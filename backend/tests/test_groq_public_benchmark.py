import httpx
import pytest

from app import ai_provider as provider
from app.config import settings


@pytest.fixture
def groq_config(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(settings, "ai_api_key", "gemini-test")
    monkeypatch.setattr(settings, "ai_model", "gemini-test")
    monkeypatch.setattr(settings, "groq_api_key", "groq-test")
    monkeypatch.setattr(settings, "groq_public_benchmark_enabled", True)


@pytest.mark.parametrize("source_type,expected", [
    ("LEGIFRANCE_API", True), ("LEGIFRANCE_LEGI", True),
    ("PERSONAL_DOCUMENT", False), ("LOCAL_DOCUMENT", False),
    ("OTHER_OFFICIAL", False), ("INSTITUTIONAL_GUIDANCE", False),
])
def test_groq_trial_requires_public_sources_and_explicit_scope(groq_config, source_type, expected):
    sources = [{"source_type": source_type}]
    period = {"groq_public_benchmark": True}
    assert provider.groq_public_benchmark_allowed("Définir la NBI", sources, period) is expected
    assert not provider.groq_public_benchmark_allowed("Définir la NBI", sources, {})
    assert not provider.groq_public_benchmark_allowed("Définir la NBI", sources, period, allow_local_documents=True)
    assert not provider.groq_public_benchmark_allowed("Contact test@example.com", sources, period)


@pytest.mark.asyncio
@pytest.mark.parametrize("status,allowed,expected_calls", [
    (429, True, 2), (503, True, 2), (401, True, 1), (429, False, 1), (200, True, 1),
])
async def test_groq_fallback_is_bounded_and_uses_separate_credentials(groq_config, monkeypatch, status, allowed, expected_calls):
    calls = []

    async def primary(client, url, *, headers, payload, budget_seconds, **kwargs):
        calls.append(("gemini", headers["Authorization"]))
        response = httpx.Response(status, request=httpx.Request("POST", url), json={})
        response.raise_for_status()
        return response

    def transport(request):
        calls.append(("groq", request.headers["Authorization"]))
        assert str(request.url) == provider._GROQ_URL
        import json
        body = json.loads(request.content)
        assert body["model"] == "openai/gpt-oss-120b"
        assert body["response_format"] == {"type": "json_object"}
        assert body["messages"] == [{"role": "user", "content": "Question publique"}]
        return httpx.Response(200, json={"model": body["model"]})

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        kwargs = dict(headers={"Authorization": "Bearer gemini-test"},
                      payload={"model": "gemini-test", "messages": [{"role": "user", "content": "Question publique"}]},
                      budget_seconds=5, allow_groq=allowed)
        if status == 200 or (allowed and status in {429, 503}):
            response = await provider._post_mandatory_completion(client, "https://example.com", **kwargs)
            if status != 200:
                assert response.extensions["dikevia_provider"] == "groq"
        else:
            with pytest.raises(httpx.HTTPStatusError):
                await provider._post_mandatory_completion(client, "https://example.com", **kwargs)
    assert len(calls) == expected_calls
    assert calls[0] == ("gemini", "Bearer gemini-test")
    if expected_calls == 2:
        assert calls[1] == ("groq", "Bearer groq-test")
