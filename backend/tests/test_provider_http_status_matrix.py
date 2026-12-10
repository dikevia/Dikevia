"""Regression matrix for transient and non-transient AI provider HTTP failures."""
import httpx
import pytest

from app import ai_provider
from app.config import settings


class SequenceClient:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.models = []

    async def post(self, url, *, headers, json):
        self.models.append(json.get("model"))
        status = self.statuses.pop(0)
        return httpx.Response(
            status,
            request=httpx.Request("POST", url),
            json={"error": {"message": "synthetic provider response"}},
        )


async def _no_wait(_seconds):
    return None


@pytest.fixture(autouse=True)
def _gemini_provider(monkeypatch):
    monkeypatch.setattr(ai_provider, "_gemini_quota_cooldowns", {})
    monkeypatch.setattr(
        settings,
        "ai_api_base_url",
        "https://generativelanguage.googleapis.com/v1beta/openai",
    )
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-2.5-flash-lite")
    monkeypatch.setattr(ai_provider.asyncio, "sleep", _no_wait)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failures_are_not_retried_or_sent_to_fallback(status):
    client = SequenceClient([status, 200])
    payload = {"model": "gemini-2.5-flash"}

    with pytest.raises(httpx.HTTPStatusError) as error:
        await ai_provider._post_chat_completion(
            client,
            "https://example.test/v1/chat/completions",
            headers={"Authorization": "Bearer test-only"},
            payload=payload,
        )

    assert error.value.response.status_code == status
    assert client.models == ["gemini-2.5-flash"]


@pytest.mark.asyncio
async def test_http_429_uses_one_configured_fallback_without_retrying_primary():
    client = SequenceClient([429, 200])
    payload = {"model": "gemini-2.5-flash"}

    response = await ai_provider._post_chat_completion(
        client,
        "https://example.test/v1/chat/completions",
        headers={"Authorization": "Bearer test-only"},
        payload=payload,
    )

    assert response.status_code == 200
    assert client.models == ["gemini-2.5-flash", "gemini-3.5-flash-lite"]


@pytest.mark.asyncio
async def test_http_429_still_fails_when_configured_fallback_is_rate_limited():
    client = SequenceClient([429, 429])
    payload = {"model": "gemini-2.5-flash"}

    with pytest.raises(httpx.HTTPStatusError) as error:
        await ai_provider._post_chat_completion(
            client,
            "https://example.test/v1/chat/completions",
            headers={"Authorization": "Bearer test-only"},
            payload=payload,
        )

    assert error.value.response.status_code == 429
    assert client.models == ["gemini-2.5-flash", "gemini-3.5-flash-lite"]


@pytest.mark.asyncio
async def test_http_500_retries_primary_once_but_does_not_switch_models():
    client = SequenceClient([500, 500, 200])
    payload = {"model": "gemini-2.5-flash"}

    with pytest.raises(httpx.HTTPStatusError) as error:
        await ai_provider._post_chat_completion(
            client,
            "https://example.test/v1/chat/completions",
            headers={"Authorization": "Bearer test-only"},
            payload=payload,
        )

    assert error.value.response.status_code == 500
    assert client.models == ["gemini-2.5-flash", "gemini-2.5-flash"]


@pytest.mark.asyncio
async def test_http_503_retries_primary_then_uses_one_configured_fallback():
    client = SequenceClient([503, 503, 200])
    payload = {"model": "gemini-2.5-flash"}

    response = await ai_provider._post_chat_completion(
        client,
        "https://example.test/v1/chat/completions",
        headers={"Authorization": "Bearer test-only"},
        payload=payload,
    )

    assert response.status_code == 200
    assert client.models == [
        "gemini-2.5-flash",
        "gemini-2.5-flash",
        "gemini-3.5-flash-lite",
    ]

class TimeoutSequenceClient:
    def __init__(self, events):
        self.events = list(events)
        self.models = []

    async def post(self, url, *, headers, json):
        self.models.append(json.get("model"))
        event = self.events.pop(0)
        if event == "timeout":
            raise httpx.ReadTimeout("simulated provider read timeout")
        return httpx.Response(
            event,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": "ok"}}]},
        )


@pytest.mark.asyncio
async def test_gemini_read_timeout_uses_configured_fallback_without_repeating_primary():
    client = TimeoutSequenceClient(["timeout", 200])
    payload = {"model": "gemini-2.5-flash"}

    response = await ai_provider._post_chat_completion(
        client,
        "https://example.test/v1/chat/completions",
        headers={"Authorization": "Bearer test-only"},
        payload=payload,
    )

    assert response.status_code == 200
    assert client.models == [
        "gemini-2.5-flash",
        "gemini-3.5-flash-lite",
    ]


@pytest.mark.asyncio
async def test_non_gemini_read_timeout_does_not_repeat_primary_without_model_fallback(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_base_url", "https://provider.example/v1")
    client = TimeoutSequenceClient(["timeout"])
    payload = {"model": "primary-model"}

    with pytest.raises(httpx.ReadTimeout):
        await ai_provider._post_chat_completion(
            client,
            "https://provider.example/v1/chat/completions",
            headers={"Authorization": "Bearer test-only"},
            payload=payload,
        )

    assert client.models == ["primary-model"]


def test_catalog_confirmed_model_configuration_keeps_success_cache_ttl():
    assert ai_provider._provider_availability_cache_ttl(
        {"status": "MODEL_CONFIGURED"}
    ) == 60.0


@pytest.mark.asyncio
async def test_primary_deadline_reserves_time_for_gemini_fallback(monkeypatch):
    monkeypatch.setattr(settings, "ai_timeout_seconds", 6.0)
    observed = []
    async def bounded_wait(awaitable, timeout):
        observed.append(timeout)
        if len(observed) == 1:
            awaitable.close()
            raise ai_provider.asyncio.TimeoutError()
        return await awaitable
    monkeypatch.setattr(ai_provider.asyncio, "wait_for", bounded_wait)
    client = SequenceClient([200])
    response = await ai_provider._post_chat_completion(
        client, "https://example.test/v1/chat/completions",
        headers={}, payload={"model": "gemini-2.5-flash"},
    )
    assert response.status_code == 200
    assert len(observed) == 2
    assert 0 < observed[0] <= 3.6
    assert observed[1] > 0
    assert client.models == ["gemini-3.5-flash-lite"]


def test_gemini_retry_after_respects_bounded_provider_hint():
    for value, expected in (
        ("120", 120.0), ("3600", 3600.0), ("9999999", 86400.0),
        ("2", 60.0), ("NaN", 60.0), ("invalid", 60.0), ("-1", 60.0),
    ):
        response = httpx.Response(429, headers={"Retry-After": value})
        assert ai_provider._gemini_retry_after_seconds(response) == expected
    assert ai_provider._gemini_retry_after_seconds(httpx.Response(429)) == 60.0


@pytest.mark.asyncio
async def test_available_primary_keeps_entire_budget_if_fallback_is_cooling_down(monkeypatch):
    import time
    monkeypatch.setattr(settings, "ai_timeout_seconds", 6.0)
    monkeypatch.setattr(ai_provider, "_gemini_quota_cooldowns", {
        "gemini-3.5-flash-lite": time.monotonic() + 120,
    })
    observed = []

    async def bounded_wait(awaitable, timeout):
        observed.append(timeout)
        return await awaitable

    monkeypatch.setattr(ai_provider.asyncio, "wait_for", bounded_wait)
    client = SequenceClient([200])
    response = await ai_provider._post_chat_completion(
        client, "https://example.test/v1/chat/completions",
        headers={}, payload={"model": "gemini-2.5-flash"},
    )
    assert response.status_code == 200
    assert client.models == ["gemini-2.5-flash"]
    assert len(observed) == 1
    assert 5.9 < observed[0] <= 6.0


@pytest.mark.asyncio
async def test_http_429_records_longer_retry_after_and_does_not_repeat_primary():
    import time

    class HeaderClient:
        def __init__(self):
            self.models = []

        async def post(self, url, *, headers, json):
            model = json["model"]
            self.models.append(model)
            if model == "gemini-2.5-flash":
                return httpx.Response(429, headers={"Retry-After": "180"},
                                      request=httpx.Request("POST", url))
            return httpx.Response(200, request=httpx.Request("POST", url))

    client = HeaderClient()
    before = time.monotonic()
    for _ in range(2):
        result = await ai_provider._post_chat_completion(
            client, "https://example.test/v1/chat/completions",
            headers={}, payload={"model": "gemini-2.5-flash"},
        )
        assert result.status_code == 200
    assert client.models == [
        "gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite",
    ]
    assert ai_provider._gemini_quota_cooldowns["gemini-2.5-flash"] >= before + 180


@pytest.mark.parametrize("status,http_status,public,allowed", [
    ("HTTP_ERROR", 503, False, True), ("HTTP_ERROR", 403, True, False),
    ("QUOTA_OR_RATE_LIMIT", 429, False, False), ("QUOTA_OR_RATE_LIMIT", 429, True, True),
    ("AUTH_ERROR", 401, True, False), ("MODEL_DISABLED", None, True, False),
    ("MODEL_NOT_FOUND", None, True, False), ("UNAVAILABLE", None, False, True),
])
def test_configured_provider_catalog_5xx_does_not_discard_admissible_evidence(
    monkeypatch, status, http_status, public, allowed,
):
    from app.orchestrator import _provider_catalog_allows_inference

    result = {"status": status, "http_status": http_status}
    monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", True)
    assert _provider_catalog_allows_inference(result, allow_public_rescue=public) is allowed
    if status == "HTTP_ERROR" and http_status == 503:
        monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", False)
        assert not _provider_catalog_allows_inference(result, allow_public_rescue=False)
