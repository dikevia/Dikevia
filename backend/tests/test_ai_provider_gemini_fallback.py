"""Regression tests for Gemini retired-model and fallback handling."""
import json

import httpx
import pytest

from app import ai_provider
from app.config import settings


@pytest.mark.asyncio
async def test_quota_cooldowns_do_not_turn_into_provider_timeouts(monkeypatch):
    import time

    model = "gemini-primary-model"
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(settings, "ai_fallback_models", "")
    monkeypatch.setattr(ai_provider, "_gemini_quota_cooldowns", {model: time.monotonic() + 60})

    def forbidden_request(request):
        pytest.fail("A model in quota cooldown must not receive another request")

    async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden_request)) as client:
        with pytest.raises(ai_provider.AIProviderUnavailable, match="Quota"):
            await ai_provider._post_chat_completion(
                client, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                headers={}, payload={"model": model},
            )


@pytest.mark.asyncio
async def test_gemini_model_not_found_uses_configured_fallback_model(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-fallback-model")
    calls = []

    def handler(request):
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == "gemini-primary-model":
            return httpx.Response(404, request=request, json={
                "error": {"status": "NOT_FOUND", "message": "This model is no longer available to new users"}
            })
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": "ok"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await ai_provider._post_chat_completion(
            client, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            headers={"Authorization": "Bearer test"}, payload={"model": "gemini-primary-model"},
        )
    assert response.status_code == 200
    assert calls == ["gemini-primary-model", "gemini-fallback-model"]


@pytest.mark.asyncio
async def test_retired_gemini_flash_lite_alias_is_replaced_by_current_free_fallback(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-2.5-flash-lite")
    calls = []

    def handler(request):
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == "gemini-2.5-flash-lite":
            return httpx.Response(404, request=request, json={
                "error": {"status": "NOT_FOUND", "message": "This model is no longer available to new users"}
            })
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": "ok"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await ai_provider._post_chat_completion(
            client, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            headers={"Authorization": "Bearer test"}, payload={"model": "gemini-2.5-flash-lite"},
        )
    assert response.status_code == 200
    assert calls == ["gemini-2.5-flash-lite", "gemini-3.5-flash-lite"]


@pytest.mark.asyncio
async def test_gemini_availability_uses_free_fallback_after_retired_primary(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "test-gemini-key")
    monkeypatch.setattr(settings, "ai_model", "gemini-2.5-flash-lite")
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-2.5-flash-lite")
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    calls = []

    def handler(request):
        model = request.url.path.rsplit("/", 1)[-1]
        calls.append(model)
        if model == "gemini-2.5-flash-lite":
            return httpx.Response(404, request=request, json={"error": {"status": "NOT_FOUND"}})
        return httpx.Response(200, request=request, json={
            "name": "models/gemini-3.5-flash-lite",
            "supportedGenerationMethods": ["generateContent"],
        })

    result = await ai_provider._check_provider_availability_uncached(transport=httpx.MockTransport(handler))
    assert result == {"status": "MODEL_CONFIGURED"}
    assert calls == ["gemini-2.5-flash-lite", "gemini-3.5-flash-lite"]


def test_gemini_model_not_found_detection_ignores_unrelated_route_404():
    response = httpx.Response(404, json={"error": {"status": "NOT_FOUND", "message": "route not found"}})
    assert ai_provider._is_gemini_model_not_found_response(response) is False


@pytest.mark.asyncio
async def test_optional_gemini_calls_preserve_fallback_for_answer(monkeypatch, caplog):
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-fallback-model")
    monkeypatch.setattr(ai_provider, "_gemini_quota_cooldowns", {})
    calls = []

    def handler(request):
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == "gemini-primary-model":
            return httpx.Response(429, request=request, headers={"Retry-After": "120"})
        return httpx.Response(200, request=request, json={"choices": [{"message": {"content": "ok"}}]})

    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    payload = {"model": "gemini-primary-model"}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await ai_provider._post_chat_completion(
                client, url, headers={}, payload=payload, reserve_fallback_for_answer=True,
            )
        assert calls == ["gemini-primary-model"]
        with pytest.raises(ai_provider.AIProviderUnavailable, match="Quota"):
            await ai_provider._post_chat_completion(
                client, url, headers={}, payload=payload, reserve_fallback_for_answer=True,
            )
        assert calls == ["gemini-primary-model"]
        response = await ai_provider._post_chat_completion(client, url, headers={}, payload=payload)
    assert response.status_code == 200
    assert calls == ["gemini-primary-model", "gemini-fallback-model"]
    assert "AI_PROVIDER_RATE_LIMIT provider=gemini model=gemini-primary-model cooldown_seconds=120 optional=True" in caplog.text


@pytest.mark.parametrize("quota_id,quota_value,category", [
    ("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "20", "DAILY"),
    ("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "5", "PER_MINUTE"),
    ("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "0", "ZERO_LIMIT"),
    ("unknown", "5", "UNKNOWN"),
])
def test_gemini_structured_quota_metadata(quota_id, quota_value, category):
    response = httpx.Response(429, headers={"Retry-After": "75"}, json={
        "error": {
            "message": "Do not log untrusted error text",
            "details": [
                {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                 "violations": [{"quotaId": quota_id, "quotaValue": quota_value}]},
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "123.5s"},
            ],
        },
    })
    assert ai_provider._gemini_quota_details(response) == (category, 123.5)
    assert ai_provider._gemini_retry_after_seconds(response) == 123.5


def test_gemini_quota_metadata_ignores_invalid_and_untyped_values():
    response = httpx.Response(429, json=[{"error": {
        "details": [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "NaNs"},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "-4s"},
            {"quotaId": "PerDay", "quotaValue": "0", "retryDelay": "900s"},
        ]
    }}])
    assert ai_provider._gemini_quota_details(response) == ("UNKNOWN", None)
    assert ai_provider._gemini_retry_after_seconds(response) == 60.0


@pytest.mark.asyncio
async def test_repeated_gemini_capacity_failure_is_not_retried_on_next_turn(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_base_url", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-fallback-model")
    monkeypatch.setattr(ai_provider, "_gemini_quota_cooldowns", {})
    calls = []

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(ai_provider.asyncio, "sleep", no_wait)

    def handler(request):
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == "gemini-primary-model":
            return httpx.Response(503, request=request)
        return httpx.Response(200, request=request, json={"choices": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        for _ in range(2):
            assert (await ai_provider._post_chat_completion(
                client, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                headers={}, payload={"model": "gemini-primary-model"},
            )).status_code == 200
    assert calls == ["gemini-primary-model", "gemini-primary-model", "gemini-fallback-model", "gemini-fallback-model"]
