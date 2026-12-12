import httpx
import pytest

from app import ai_provider as provider
from app.config import settings


@pytest.fixture
def groq_config(monkeypatch):
    monkeypatch.setattr(provider, "_groq_quota_cooldowns", {})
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
        assert body["include_reasoning"] is False
        assert "reasoning_format" not in body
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


def test_groq_accepts_only_verified_open_data_case_law(groq_config):
    period = {"groq_public_benchmark": True}
    source = {
        "source_type": "OTHER_OFFICIAL", "source_key": "JUSTICE_ADMIN_OPEN_DATA",
        "document_kind": "ADMIN_CASELAW", "source_registry_status": "VERIFIED",
        "source_full_text_ingestion_allowed": True, "content_kind": "FULL_TEXT",
        "source_license_name": "Licence Ouverte 2.0", "source_status": "OFFICIAL_XML_IMPORTED",
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    def allowed(row):
        return provider.groq_public_benchmark_allowed(
            "Quelles sanctions disciplinaires en FPT ?", [row], period,
        )
    assert allowed(source)
    for field, value in (
        ("source_key", "PRIVATE_BIP"), ("private_test_only", True),
        ("raw_metadata", {"private_test_only": True}), ("content_kind", "METADATA"),
        ("citation_integrity", {"valid": True}), ("source_registry_status", "UNKNOWN"),
        ("source_full_text_ingestion_allowed", False), ("source_license_name", ""),
    ):
        assert not allowed({**source, field: value})
    assert not allowed({**source, "source_type": "PERSONAL_DOCUMENT"})


@pytest.mark.asyncio
@pytest.mark.parametrize("groq_status, expected", [(200, ["groq"]), (429, ["groq", "gemini"]), (503, ["groq", "gemini"]), (413, ["groq", "gemini"])])
async def test_public_synthesis_groq_first_then_gemini(groq_config, monkeypatch, groq_status, expected):
    calls = []

    async def primary(client, url, *, headers, payload, budget_seconds, **kwargs):
        calls.append("gemini")
        assert headers["Authorization"] == "Bearer gemini-test"
        return httpx.Response(200, request=httpx.Request("POST", url), json={})

    def transport(request):
        import json
        calls.append("groq")
        assert request.headers["Authorization"] == "Bearer groq-test"
        body = json.loads(request.content)
        assert body["include_reasoning"] is False
        assert "reasoning_format" not in body
        return httpx.Response(groq_status, json={})

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        await provider._post_mandatory_completion(
            client, "https://example.com", headers={"Authorization": "Bearer gemini-test"},
            payload={"messages": [{"role": "user", "content": "Question publique"}]},
            budget_seconds=5, allow_groq=True, groq_first=True,
        )
    assert calls == expected


@pytest.mark.asyncio
async def test_entailment_prefers_gemini_even_after_groq_generation(groq_config, monkeypatch):
    async def primary(client, url, *, headers, payload, budget_seconds, **kwargs):
        assert "preferred_model" not in kwargs
        return httpx.Response(200, request=httpx.Request("POST", url), json={})

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: pytest.fail("Groq called"))) as client:
        await provider._post_mandatory_completion(
            client, "https://example.com", headers={"Authorization": "Bearer gemini-test"},
            payload={"messages": [{"role": "user", "content": "Question publique"}]},
            budget_seconds=5, allow_groq=True, preferred_model=provider._GROQ_MODEL,
        )


def test_groq_routing_diagnostics_do_not_log_document_or_question(groq_config, caplog):
    import logging

    caplog.set_level(logging.INFO, logger=provider.logger.name)
    question = "Une question publique de test"
    sources = [{"source_type": "LEGIFRANCE_API", "excerpt": "EXTRAIT_SANS_JOURNAL"}]
    period = {"groq_public_benchmark": True}
    assert provider._log_groq_route(question, sources, period)
    assert "provider=groq reason=ELIGIBLE" in caplog.text
    assert not provider._log_groq_route(question, sources, period, history_present=True)
    assert "provider=gemini reason=OUTSIDE_PUBLIC_TRIAL" in caplog.text
    assert not provider._log_groq_route(question, [{"source_type": "INSTITUTIONAL_GUIDANCE"}], period)
    assert "provider=gemini reason=SOURCE_NOT_ELIGIBLE" in caplog.text
    assert question not in caplog.text
    assert "EXTRAIT_SANS_JOURNAL" not in caplog.text
    assert "groq-test" not in caplog.text


def test_literal_quote_repair_preserves_claims_and_rejects_unoffered_quotes():
    passage = "Le comité rend son avis avant la décision. Le dossier contient les modalités prévues."
    payload = {"claims": [
        {"text": "Un avis intervient avant la décision.", "source_id": "source-A", "axis": "AXE_1", "quote": "citation inventée qui ne figure pas dans le texte"},
        {"text": "Le dossier contient les modalités prévues.", "source_id": "source-A", "axis": "AXE_2", "quote": "Le dossier contient les modalités prévues."},
    ]}
    sources = [{"identifiant_source": "source-A", "admissible_pour_citation": True, "extrait": passage}]
    targets = provider._literal_quote_repair_candidates(payload, sources)
    assert targets == {0: passage}
    assert provider._apply_literal_quote_repairs(payload, {"repairs": [
        {"index": 1, "quote": "Le comité rend son avis avant la décision."},
        {"index": 0, "quote": "Un passage absent de la source officielle."},
    ]}, targets) == 0
    before = dict(payload["claims"][0])
    assert provider._apply_literal_quote_repairs(payload, {"repairs": [
        {"index": 0, "quote": "Le comité rend son avis avant la décision.", "text": "Ne pas reprendre ce texte."},
    ]}, targets) == 1
    assert payload["claims"][0] == {**before, "quote": "Le comité rend son avis avant la décision."}
    assert provider._literal_quote_repair_candidates(payload, sources) == {}
    assert provider._literal_quote_repair_candidates({"claims": [before]}, sources * 2) == {}


@pytest.mark.asyncio
async def test_db_dns_retry_only_for_transient_resolution(monkeypatch):
    import socket
    from types import SimpleNamespace
    from app import db

    calls = []
    async def connect(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise socket.gaierror(socket.EAI_AGAIN, "temporary")
        return "connected"
    async def no_wait(_):
        pass
    monkeypatch.setattr(db, "asyncpg", SimpleNamespace(connect=connect))
    monkeypatch.setattr(db.asyncio, "sleep", no_wait)
    assert await db._connect_with_dns_retry("test") == "connected"
    assert len(calls) == 3
    async def permanent_failure(*args, **kwargs):
        calls.append(1)
        raise socket.gaierror(socket.EAI_NONAME, "permanent")
    monkeypatch.setattr(db.asyncpg, "connect", permanent_failure)
    with pytest.raises(socket.gaierror):
        await db._connect_with_dns_retry("test")
    assert len(calls) == 4


def test_entailment_diagnostics_separate_model_and_validator_without_private_text():
    parsed = {"verdicts": [
        {"verdict": "SUPPORTED", "support_quote": "SECRET_EXCERPT"},
        {"verdict": "INSUFFICIENT"},
        {"verdict": "SECRET_PAYLOAD"},
    ]}
    validation = {"invalid": [
        "verdict_0:support_quote_not_in_transmitted_excerpt",
        "verdict_1:not_supported",
        "verdict_2:SECRET_PAYLOAD",
    ]}
    model, rejected = provider._entailment_diagnostic_counts(parsed, validation)
    assert model == {"SUPPORTED": 1, "INSUFFICIENT": 1, "INVALID": 1}
    assert rejected == {"support_quote_not_in_transmitted_excerpt": 1, "not_supported": 1, "OTHER": 1}
    assert "SECRET" not in repr((model, rejected))


@pytest.mark.asyncio
async def test_groq_413_logs_only_size_and_keeps_full_gemini_payload(groq_config, monkeypatch, caplog):
    messages = [{"role": "user", "content": "PUBLIC_TEST_PASSAGE_NOT_IN_LOG"}]
    async def primary(client, url, *, headers, payload, budget_seconds, **kwargs):
        assert payload["messages"] == messages
        return httpx.Response(200, request=httpx.Request("POST", url), json={})

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(
        413, headers={"x-ratelimit-limit-tokens": "8000"},
        json={"error": {"message": "PRIVATE_ERROR_BODY_NOT_IN_LOG"}},
    ))) as client:
        await provider._post_mandatory_completion(
            client, "https://example.com", headers={"Authorization": "Bearer gemini-test"},
            payload={"messages": messages}, budget_seconds=5, allow_groq=True, groq_first=True,
        )
    assert "AI_GROQ_REQUEST_TOO_LARGE" in caplog.text
    assert "token_limit=8000" in caplog.text
    assert "http_status=413" in caplog.text
    assert "PUBLIC_TEST_PASSAGE_NOT_IN_LOG" not in caplog.text
    assert "PRIVATE_ERROR_BODY_NOT_IN_LOG" not in caplog.text
    assert "groq-test" not in caplog.text


@pytest.mark.parametrize("employer", ["VILLE_SAINT_ETIENNE", "SAINT_ETIENNE_METROPOLE"])
def test_public_groq_route_drops_only_builtin_employer_metadata(groq_config, employer):
    from app.orchestrator import _groq_public_employer_context

    question = "Quelles règles régissent les cycles de travail dans la FPT ?"
    context = {
        "contexte_conversationnel_juridique": {
            "employeur_selectionne": employer, "agent_status_declare": "TITULAIRE",
        },
        "employer_document_scope": "LOCAL_EMPLOYER_SELECTED",
        "research_priorities": ["CODE_GENERAL_FONCTION_PUBLIQUE", "VALIDATED_LOCAL_COLLECTIVITY_ACTS_AND_DOCUMENTS"],
        "axes_recherche_documentaire": ["cycles de travail", "consultation du CST"],
    }
    public_context = _groq_public_employer_context(employer, question, context)
    assert public_context is not None
    assert public_context["contexte_conversationnel_juridique"]["employeur_selectionne"] is None
    assert public_context["contexte_conversationnel_juridique"]["agent_status_declare"] == "TITULAIRE"
    assert public_context["employer_document_scope"] == "NATIONAL_CORPUS_ONLY"
    assert public_context["research_priorities"] == ["CODE_GENERAL_FONCTION_PUBLIQUE"]
    assert public_context["axes_recherche_documentaire"] == context["axes_recherche_documentaire"]
    assert context["contexte_conversationnel_juridique"]["employeur_selectionne"] == employer
    assert provider._log_groq_route(
        question, [{"source_type": "LEGIFRANCE_API"}],
        {"groq_public_benchmark": True}, employer="NATIONAL",
    )
    assert _groq_public_employer_context(employer, "Quel règlement à Saint-Étienne ?", context) is None
    assert _groq_public_employer_context(
        employer, question, {**context, "axes_recherche_documentaire": ["arrêté de Saint-Étienne"]},
    ) is None
    assert _groq_public_employer_context("CUSTOM_EMPLOYER", question, context) is None
    assert _groq_public_employer_context("NATIONAL", question, context) is context


@pytest.mark.asyncio
async def test_groq_quota_skips_future_calls_and_recovers(groq_config, monkeypatch):
    calls = []

    async def primary(client, url, *, headers, payload, budget_seconds, **kwargs):
        calls.append("gemini")
        return httpx.Response(200, request=httpx.Request("POST", url), json={})

    def transport(request):
        calls.append("groq")
        if calls.count("groq") == 1:
            return httpx.Response(429, headers={"Retry-After": "120"}, json={})
        return httpx.Response(200, json={})

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        kwargs = dict(headers={"Authorization": "Bearer gemini-test"},
                      payload={"messages": [{"role": "user", "content": "Question publique"}]},
                      budget_seconds=5, allow_groq=True, groq_first=True)
        await provider._post_mandatory_completion(client, "https://example.com", **kwargs)
        assert provider._groq_quota_cooldowns[provider._GROQ_MODEL] > provider.time.monotonic() + 100
        await provider._post_mandatory_completion(client, "https://example.com", **kwargs)
        assert calls == ["groq", "gemini", "gemini"]
        provider._groq_quota_cooldowns[provider._GROQ_MODEL] = provider.time.monotonic() - 1
        response = await provider._post_mandatory_completion(client, "https://example.com", **kwargs)
        assert response.extensions["dikevia_provider"] == "groq"
        assert calls == ["groq", "gemini", "gemini", "groq"]


@pytest.mark.asyncio
async def test_both_quotas_unavailable_do_not_retry_groq(groq_config, monkeypatch):
    provider._groq_quota_cooldowns[provider._GROQ_MODEL] = provider.time.monotonic() + 120

    async def primary(*args, **kwargs):
        raise provider.AIProviderQuotaUnavailable("Gemini quota exhausted")

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: pytest.fail("Groq called during cooldown"))) as client:
        with pytest.raises(provider.AIProviderQuotaUnavailable):
            await provider._post_mandatory_completion(
                client, "https://example.com", headers={"Authorization": "Bearer gemini-test"},
                payload={"messages": [{"role": "user", "content": "Question publique"}]},
                budget_seconds=5, allow_groq=True, groq_first=True,
            )


@pytest.mark.asyncio
async def test_optional_public_failover_reserves_gemini_and_minimizes_groq(groq_config, monkeypatch):
    calls = []
    private_messages = [{"role": "user", "content": "CONTEXT_NOT_FOR_GROQ"}]
    public_messages = [{"role": "user", "content": "Question publique"}]

    async def primary(client, url, *, headers, payload, budget_seconds, **kwargs):
        calls.append("gemini")
        assert kwargs["reserve_fallback_for_answer"] is True
        assert payload["messages"] == private_messages
        response = httpx.Response(429, request=httpx.Request("POST", url), json={})
        response.raise_for_status()

    def transport(request):
        import json
        calls.append("groq")
        assert json.loads(request.content)["messages"] == public_messages
        return httpx.Response(200, json={})

    monkeypatch.setattr(provider, "_post_chat_completion", primary)
    monkeypatch.setattr(provider, "gemini_primary_in_cooldown", lambda: False)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        kwargs = dict(headers={"Authorization": "Bearer gemini-test"},
                      payload={"messages": private_messages}, budget_seconds=5,
                      groq_messages=public_messages)
        response = await provider._post_optional_completion(client, "https://example.com", allow_groq=True, **kwargs)
        assert response.extensions["dikevia_provider"] == "groq"
        assert calls == ["gemini", "groq"]
        monkeypatch.setattr(provider, "gemini_primary_in_cooldown", lambda: True)
        await provider._post_optional_completion(client, "https://example.com", allow_groq=True, **kwargs)
        assert calls == ["gemini", "groq", "groq"]
        with pytest.raises(httpx.HTTPStatusError):
            await provider._post_optional_completion(client, "https://example.com", allow_groq=False, **kwargs)
        assert calls == ["gemini", "groq", "groq", "gemini"]


def test_optional_groq_requires_explicit_public_scope(groq_config):
    assert provider.groq_optional_available("Définir la NBI", public_request=True)
    assert not provider.groq_optional_available("Définir la NBI")
    assert not provider.groq_optional_available("Contact test@example.com", public_request=True)
    provider._groq_quota_cooldowns[provider._GROQ_MODEL] = provider.time.monotonic() + 120
    assert not provider.groq_optional_available("Définir la NBI", public_request=True)


@pytest.mark.parametrize("employer", ["Ville de Saint-Étienne", "Saint-Étienne Métropole"])
def test_public_groq_scope_accepts_resolved_builtin_display_names(groq_config, employer):
    from app.orchestrator import _groq_public_employer_context

    question = "Quels sont les droits d'un fonctionnaire territorial ?"
    context = {
        "contexte_conversationnel_juridique": {"employeur_selectionne": employer},
        "employer_document_scope": "LOCAL_EMPLOYER_SELECTED",
        "research_priorities": ["CODE_GENERAL_FONCTION_PUBLIQUE", "VALIDATED_LOCAL_COLLECTIVITY_ACTS_AND_DOCUMENTS"],
    }
    result = _groq_public_employer_context(employer, question, context)
    assert result is not None
    assert result["contexte_conversationnel_juridique"]["employeur_selectionne"] is None
    assert result["employer_document_scope"] == "NATIONAL_CORPUS_ONLY"
    assert employer not in str(result)
    assert context["contexte_conversationnel_juridique"]["employeur_selectionne"] == employer
    for local_question in (
        "Quels sont les droits dans ma collectivité ?",
        "Que prévoit le règlement intérieur de la FPT ?",
        "Quelles règles applique Saint-Étienne ?",
    ):
        assert _groq_public_employer_context(employer, local_question, context) is None


def test_selected_collectivity_does_not_veto_national_question_when_pilot_enabled(monkeypatch):
    from app.orchestrator import _groq_public_local_selection

    national = "Quels sont les droits d'un fonctionnaire territorial ?"
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", False)
    assert not _groq_public_local_selection("Ville de Saint-Étienne", national, "selected")
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", True)
    assert _groq_public_local_selection("Ville de Saint-Étienne", national, "selected")
    assert not _groq_public_local_selection("Ville de Saint-Étienne", "Quels sont mes droits ?", "selected")
    assert not _groq_public_local_selection("Ville de Saint-Étienne", "Quel règlement intérieur en FPT ?", "selected")
    assert not _groq_public_local_selection("Autre collectivité", national, "selected")
    assert not _groq_public_local_selection("NATIONAL", national, "selected")
    assert _groq_public_local_selection("NATIONAL", national, None)


def test_local_card_exception_never_authorizes_provider_transfer(groq_config, monkeypatch):
    from app.orchestrator import _groq_only_local_documentary_cards

    card = {
        "source_type": "LOCAL_DOCUMENT", "founder_approved_text": True,
        "reference_role": "FACTUAL_CONTEXT_ONLY",
        "analysis_eligible": False, "claim_eligible": False,
        "citation_integrity": {"valid": True,
                               "verification_scope": "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND"},
        "excerpt": "ARCHIVE_SYNTHETIQUE_NON_TRANSMISSIBLE",
    }
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", True)
    assert _groq_only_local_documentary_cards([card])
    assert not provider._groq_public_source(card)
    for changes in (
        {"transfer_status": "TRANSMITTED_FOR_THIS_REQUEST"},
        {"founder_approved_text": False}, {"analysis_eligible": True},
        {"claim_eligible": True}, {"source_type": "PERSONAL_DOCUMENT"},
        {"citation_integrity": {"valid": False}},
    ):
        assert not _groq_only_local_documentary_cards([{**card, **changes}])
    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", False)
    assert not _groq_only_local_documentary_cards([card])
    assert _groq_only_local_documentary_cards([])


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled, allowed, expected_gemini_calls", [
    (False, True, 2), (True, True, 1), (True, False, 2),
])
async def test_public_capacity_policy_skips_only_eligible_gemini_retries(
    groq_config, monkeypatch, enabled, allowed, expected_gemini_calls,
):
    monkeypatch.setattr(provider, "_gemini_quota_cooldowns", {})
    monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", enabled)
    calls = []

    def transport(request):
        calls.append(request.url.host)
        if str(request.url) == provider._GROQ_URL:
            return httpx.Response(200, json={})
        return httpx.Response(503, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        kwargs = dict(
            headers={"Authorization": "Bearer gemini-test"},
            payload={"model": settings.ai_model, "messages": [{"role": "user", "content": "Question publique"}]},
            budget_seconds=5, allow_groq=allowed, reserve_fallback_for_answer=True,
        )
        if allowed:
            response = await provider._post_mandatory_completion(client, "https://gemini.test", **kwargs)
            assert response.extensions["dikevia_provider"] == "groq"
        else:
            with pytest.raises(httpx.HTTPStatusError) as error:
                await provider._post_mandatory_completion(client, "https://gemini.test", **kwargs)
            assert error.value.response.status_code == 503
    assert calls == ["gemini.test"] * expected_gemini_calls + (["api.groq.com"] if allowed else [])


@pytest.mark.asyncio
async def test_groq_capacity_cooldown_skips_calls_until_expiry(groq_config, monkeypatch):
    monkeypatch.setattr(provider, "_gemini_quota_cooldowns", {})
    monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", True)
    calls = []

    def transport(request):
        calls.append(request.url.host)
        if str(request.url) == provider._GROQ_URL and calls.count("api.groq.com") == 1:
            return httpx.Response(503, json={})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        kwargs = dict(
            headers={"Authorization": "Bearer gemini-test"},
            payload={"model": settings.ai_model, "messages": [{"role": "user", "content": "Question publique"}]},
            budget_seconds=5, allow_groq=True, groq_first=True,
        )
        for _ in range(2):
            await provider._post_mandatory_completion(client, "https://gemini.test", **kwargs)
        assert calls == ["api.groq.com", "gemini.test", "gemini.test"]
        provider._groq_quota_cooldowns[provider._GROQ_MODEL] = provider.time.monotonic() - 1
        response = await provider._post_mandatory_completion(client, "https://gemini.test", **kwargs)
    assert response.extensions["dikevia_provider"] == "groq"
    assert calls[-1] == "api.groq.com"


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_public_generation_reserves_relay_before_outer_deadline(groq_config, monkeypatch, enabled):
    import asyncio

    monkeypatch.setattr(provider, "_gemini_quota_cooldowns", {})
    monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", enabled)
    calls = []
    waiting = asyncio.Event()

    async def transport(request):
        calls.append(request.url.host)
        if str(request.url) == provider._GROQ_URL:
            await waiting.wait()
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"claims":[]}'}}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(transport), **kwargs,
    ))
    generation = provider.analyze_question(
        question="Quels sont les droits des agents territoriaux ?",
        employer="NATIONAL", facts_date=None, facts_period={"groq_public_benchmark": True},
        sources=[{
            "source_type": "LEGIFRANCE_API", "source_id": "PUBLIC",
            "requested_effective_date": "2026-12-10", "excerpt": "Passage public de test.",
        }],
        generation_budget_seconds=1.0,
    )
    if enabled:
        result = await asyncio.wait_for(generation, timeout=1.0)
        assert result.content == '{"claims":[]}'
        assert calls == ["api.groq.com", "generativelanguage.googleapis.com"]
    else:
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(generation, timeout=1.0)
        assert calls == ["api.groq.com"]


@pytest.mark.asyncio
@pytest.mark.parametrize("budget,calls_expected", [(12, ["groq", "gemini", "gemini"]),
                                                  (5, ["groq", "gemini", "groq", "gemini"])])
async def test_public_groq_timeout_fails_over_and_skips_only_after_a_material_budget(
    groq_config, monkeypatch, budget, calls_expected,
):
    monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", True)
    calls = []

    async def gemini(*args, **kwargs):
        calls.append("gemini")
        return httpx.Response(200, request=httpx.Request("POST", "https://example.test"), json={})

    def timeout(request):
        calls.append("groq")
        raise httpx.ReadTimeout("Transport synthétique", request=request)

    monkeypatch.setattr(provider, "_post_chat_completion", gemini)
    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        for _ in range(2):
            assert (await provider._post_mandatory_completion(
                client, "https://example.test", headers={"Authorization": "Bearer gemini-test"},
                payload={"messages": [{"role": "user", "content": "Question publique"}]},
                budget_seconds=budget, allow_groq=True, groq_first=True,
            )).status_code == 200
    assert calls == calls_expected


@pytest.mark.asyncio
@pytest.mark.parametrize("groq_status", [200, 413])
@pytest.mark.parametrize("strict_guide", [False, True])
async def test_public_synthesis_sends_compact_literal_evidence_and_rescues_with_full_payload(
    groq_config, monkeypatch, groq_status, strict_guide,
):
    import json
    from app.legal_assurance import validate_claim_evidence

    monkeypatch.setattr(settings, "juris_short_citation_ids_enabled", False)
    proof = "L'agent territorial peut demander un repos dans les conditions définies par le texte."
    extra = "Les dossiers sont classés selon la procédure prévue pour leur conservation."
    source_id = "LEGIARTI000012345678"
    sources = [{
        "source_type": "LEGIFRANCE_API", "source_id": source_id if i == 0 else f"PUBLIC_{i}",
        "article": "L123-4", "title": f"Disposition publique de test {i}", "excerpt": proof,
        "full_text": proof + (" Suite de la disposition sans valeur de cas pratique." * 180) + " " + extra,
        "content_kind": "FULL_TEXT", "requested_effective_date": "2026-12-10",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "public_service_scope": "FPT",
        "analysis_eligible": True, "official_source": True, "citation_integrity": {"valid": True},
    } for i in range(11)]
    question = "Comment fonctionne le repos dans la fonction publique territoriale ?"
    if strict_guide:
        monkeypatch.setattr(settings, "juris_strict_citable_evidence_enabled", True)
        sources.append({**sources[0], "source_type": "INSTITUTIONAL_GUIDANCE", "source_id": "guide",
                        "claim_eligible": False, "source_full_text_ingestion_allowed": True,
                        "citation_integrity": {"valid": True, "text_hash_verified": True},
                        "raw_metadata": {"source_registry_status": "APPROVED", "reuse_status": "APPROVED"},
                        "title": "GUIDE_SENTINEL"})
    calls = []

    def transport(request):
        data = json.loads(request.content)
        user = json.loads(data["messages"][1]["content"])
        docs = user["extraits_documentaires_valides"]
        if strict_guide and request.url.host == "api.groq.com":
            assert "GUIDE_SENTINEL" not in str(user)
        calls.append((request.url.host, len(request.content), docs))
        if str(request.url) == provider._GROQ_URL and groq_status == 413:
            return httpx.Response(413, headers={"x-ratelimit-limit-tokens": "8000"})
        claim = {"text": "L'agent territorial peut demander un repos dans les conditions du texte.",
                 "source_id": docs[0]["identifiant_source"], "quote": proof}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"claims": [claim]})}}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(transport), **kwargs,
    ))
    result = await provider.analyze_question(
        question=question, employer="NATIONAL", facts_date="2026-12-10", sources=sources,
        facts_period={"groq_public_benchmark": True}, require_claim_evidence=True,
    )
    assert calls[0][0] == "api.groq.com"
    assert calls[0][1] < 10000 and len(calls[0][2]) == 4
    if groq_status == 200:
        assert len(calls) == 1
        assert result.provider == "groq"
        assert result.transmitted_excerpts[source_id] == proof
        assert len(result.transmitted_source_ids) == 4
    else:
        assert [host for host, _, _ in calls] == ["api.groq.com", "generativelanguage.googleapis.com"]
        assert calls[1][1] > 90000 and len(calls[1][2]) == 11
        assert len(result.transmitted_source_ids) == (12 if strict_guide else 11)
    parsed = provider.parse_generated_claims(result.content)
    assert validate_claim_evidence(parsed, sources, transmitted_excerpts=result.transmitted_excerpts)["claims"]
    if groq_status == 200:
        parsed["claims"][0].update(text=extra, quote=extra)
        rejected = validate_claim_evidence(parsed, sources, transmitted_excerpts=result.transmitted_excerpts)
        assert not rejected["claims"]



def test_compact_synthesis_keeps_advisory_questions_and_requires_bound_axes():
    import json

    proof = "Les conditions du texte et ses exceptions figurent dans ce passage officiel."
    payload = {
        "qualification_juridique_pre_recherche": {
            "axes_recherche_documentaire": ["AXE_1"],
            "questions_juridiques_indicatives": ["Quelle condition est déterminante ?"],
        },
        "question_actuelle": "Quelles conditions s'appliquent ?",
        "date_de_reference_pour_la_recherche": "2026-12-11",
        "extraits_documentaires_valides": [{
            "identifiant_source": "S1", "admissible_pour_citation": True,
            "axes_citables": ["AXE_1"], "extrait": proof,
        }],
    }
    messages = provider._compact_public_synthesis(payload, {})
    assert messages is not None
    assert "axis doit appartenir aux axes_citables" in messages[0]["content"]
    assert "Les questions indicatives ne sont pas des axes imposés" in messages[0]["content"]
    context = json.loads(messages[1]["content"])["qualification_juridique_pre_recherche"]
    assert context["axes_recherche_documentaire"] == ["AXE_1"]
    assert context["questions_juridiques_indicatives"] == ["Quelle condition est déterminante ?"]


@pytest.mark.asyncio
async def test_generation_format_retry_does_not_expand_groq_evidence_or_switch_credentials(groq_config, monkeypatch):
    import json
    from app.legal_assurance import validate_claim_evidence

    monkeypatch.setattr(settings, "juris_generation_format_recovery_enabled", True)
    proof = "L'agent territorial peut demander un repos dans les conditions définies par le texte."
    sources = [{
        "source_type": "LEGIFRANCE_API", "source_id": f"PUBLIC_{i}",
        "article": "L123-4", "title": f"Disposition publique synthétique {i}", "excerpt": proof,
        "content_kind": "FULL_TEXT", "requested_effective_date": "2026-12-10",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "public_service_scope": "FPT",
        "analysis_eligible": True, "official_source": True, "citation_integrity": {"valid": True},
    } for i in range(6)]
    calls = []

    def transport(request):
        data = json.loads(request.content)
        assert str(request.url) == provider._GROQ_URL
        assert request.headers["Authorization"] == "Bearer groq-test"
        docs = json.loads(data["messages"][1]["content"])["extraits_documentaires_valides"]
        calls.append(docs)
        claim = {"text": proof, "source_id": docs[0]["identifiant_source"], "quote": docs[0]["extrait"]}
        return httpx.Response(200, json={"choices": [{"message": {"content": "{" if len(calls) == 1 else json.dumps({"claims": [claim]})}}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(transport), **kw))
    result = await provider.analyze_question(
        question="Comment fonctionne le repos dans la fonction publique territoriale ?", employer="NATIONAL",
        facts_date="2026-12-10", sources=sources, facts_period={"groq_public_benchmark": True},
        require_claim_evidence=True, generation_budget_seconds=20,
    )
    assert len(calls) == 2 and calls[0] == calls[1] and len(calls[0]) == 4
    assert result.provider == "groq" and len(result.transmitted_source_ids) == 4
    assert validate_claim_evidence(provider.parse_generated_claims(result.content), sources,
                                   transmitted_excerpts=result.transmitted_excerpts)["claims"]


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed, expected", [(True, ["groq", "gemini"]), (False, ["gemini", "gemini"])])
async def test_invalid_format_relay_preserves_exact_packet_and_usage(groq_config, monkeypatch, allowed, expected):
    import json
    from app.legal_assurance import validate_claim_evidence

    monkeypatch.setattr(provider, "_gemini_quota_cooldowns", {})
    monkeypatch.setattr(settings, "juris_generation_format_recovery_enabled", True)
    monkeypatch.setattr(settings, "ai_public_capacity_failover_enabled", True)
    monkeypatch.setattr(settings, "ai_legal_synthesis_json_schema_models", "openai/gpt-oss-120b,gemini-test")
    proof = "L'agent territorial peut demander un repos dans les conditions définies par le texte."
    sources = [{
        "source_type": "LEGIFRANCE_API", "source_id": f"PUBLIC_{i}",
        "article": "L123-4", "title": f"Disposition publique synthétique {i}", "excerpt": proof,
        "content_kind": "FULL_TEXT", "requested_effective_date": "2026-12-10",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "public_service_scope": "FPT",
        "analysis_eligible": True, "official_source": True, "citation_integrity": {"valid": True},
    } for i in range(6)]
    calls, events = [], []

    def transport(request):
        name = "groq" if str(request.url) == provider._GROQ_URL else "gemini"
        assert request.headers["Authorization"] == f"Bearer {name}-test"
        wire = json.loads(request.content)
        assert wire["response_format"]["type"] == "json_schema"
        docs = json.loads(wire["messages"][1]["content"])["extraits_documentaires_valides"]
        calls.append((name, docs))
        claim = {"text": proof, "source_id": docs[0]["identifiant_source"], "quote": docs[0]["extrait"]}
        return httpx.Response(200, json={
            "model": wire["model"], "choices": [{"message": {"content": "{" if len(calls) == 1 else json.dumps({"claims": [claim]})}}],
            "usage": {"prompt_tokens": 15, "completion_tokens": 5, "total_tokens": 20},
        })

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(transport), **kw))
    result = await provider.analyze_question(
        question="Comment fonctionne le repos dans la fonction publique territoriale ?", employer="NATIONAL",
        facts_date="2026-12-10", sources=sources, facts_period={"groq_public_benchmark": allowed},
        require_claim_evidence=True, generation_budget_seconds=20, usage_events=events,
    )
    assert [name for name, _ in calls] == expected
    assert calls[0][1] == calls[1][1]
    assert len(result.transmitted_source_ids) == (4 if allowed else 6)
    assert result.provider is None
    assert result.total_tokens == (20 if allowed else 40)
    assert len(events) == int(allowed)
    if allowed:
        assert events[0]["provider"] == "groq" and events[0]["total_tokens"] == 20
        assert events[0]["outcome"] == "PROVIDER_ERROR"
        assert result.provider_latency_ms is not None
    assert validate_claim_evidence(provider.parse_generated_claims(result.content), sources,
                                   transmitted_excerpts=result.transmitted_excerpts)["claims"]


def test_continuity_accepts_national_selection_only_for_explicit_territorial_question(monkeypatch):
    from app.orchestrator import _groq_public_local_selection, settings

    monkeypatch.setattr(settings, "juris_corpus_crosscheck_enabled", True)
    monkeypatch.setattr(settings, "juris_evidence_continuity_enabled", True)
    assert _groq_public_local_selection("NATIONAL", "Quels congés existent en FPT ?", "selected")
    assert not _groq_public_local_selection("NATIONAL", "Quel est le règlement intérieur en FPT ?", "selected")
    assert not _groq_public_local_selection("NATIONAL", "Quels sont les congés ?", "selected")
    assert not _groq_public_local_selection("Autre collectivité", "Quels congés existent en FPT ?", "selected")


@pytest.mark.parametrize("founder,enabled,history,changes,accepted", [
    (True, True, [], {}, True),
    (False, True, [], {}, False),
    (True, False, [], {}, False),
    (True, True, [{"role": "user", "content": "ancien dossier"}], {}, False),
    (True, True, [], {"confirm_local_document_ai_transfer": True}, False),
    (True, True, [], {"facts_date": "2026-12-11"}, False),
    (True, True, [], {"question": "[CAS FICTIF PUBLIC] Contact test@example.org"}, False),
    (True, True, [], {"question": "[CAS FICTIF PUBLIC] Règles à Saint-Étienne ?"}, False),
    (True, True, [], {"question": "Je suis fonctionnaire territorial."}, False),
])
def test_explicit_fictional_case_is_national_and_requires_isolation(
    groq_config, monkeypatch, founder, enabled, history, changes, accepted,
):
    from uuid import uuid4
    from app.schemas import AskRequest
    from app.orchestrator import _groq_fictional_case_request

    monkeypatch.setattr(settings, "juris_groq_fictional_case_enabled", enabled)
    request = AskRequest(**{
        "question": "[CAS FICTIF PUBLIC] Je suis fonctionnaire territorial.\nMa collectivité envisage une sanction.",
        "employer": "Ville de Saint-Étienne",
        "collectivity_id": uuid4(),
        **changes,
    })
    result = _groq_fictional_case_request(
        request, founder=founder, history=history,
        allow_local_documents=False, additional_local_sources=[],
    )
    assert (result is not None) is accepted
    if accepted:
        assert result.employer == "NATIONAL"
        assert result.collectivity_id is None
        assert request.collectivity_id is not None
        assert result.question.startswith("Je suis")
        assert "CAS FICTIF PUBLIC" not in result.question
        assert "Saint-Étienne" not in result.question
        for kwargs in ({"allow_local_documents": True}, {"additional_local_sources": [{"source_id": "private"}]}):
            params = {"founder": True, "history": [], "allow_local_documents": False,
                      "additional_local_sources": [], **kwargs}
            assert _groq_fictional_case_request(request, **params) is None


def test_public_standalone_comparison_normalizes_only_whitespace():
    from app.orchestrator import _groq_same_standalone_question

    assert _groq_same_standalone_question("Question ?\n\nAutre point ?", "Question ? Autre point ?")
    assert not _groq_same_standalone_question("Question ?", "Question ? Contexte antérieur")


def test_fictional_compact_synthesis_can_preserve_partial_evidence():
    import json
    proof = "Le texte officiel décrit les conditions de la disposition applicable."
    packet = {
        "qualification_juridique_pre_recherche": {"axes_recherche_documentaire": ["AXE_1", "AXE_2"]},
        "question_actuelle": "Quelles conditions s'appliquent ?",
        "date_de_reference_pour_la_recherche": "2026-12-11",
        "extraits_documentaires_valides": [{
            "identifiant_source": "PUBLIC", "admissible_pour_citation": True,
            "axes_citables": ["AXE_1"], "extrait": proof,
        }],
    }
    assert provider._compact_public_synthesis(packet, {}) is None
    messages = provider._compact_public_synthesis(packet, {}, allow_partial=True)
    wire = json.loads(messages[1]["content"])
    assert wire["qualification_juridique_pre_recherche"]["axes_recherche_documentaire"] == ["AXE_1", "AXE_2"]
    assert wire["extraits_documentaires_valides"][0]["extrait"] == proof


def test_fictional_compact_synthesis_reduces_oversized_packet_without_rewriting_passages():
    import json
    proof = "Texte officiel applicable. " * 35
    axes = ["AXE_1", "AXE_2", "AXE_3", "AXE_4"]
    packet = {
        "qualification_juridique_pre_recherche": {
            "axes_recherche_documentaire": axes,
            "libelles_axes_recherche": {axis: "Question juridique distincte. " * 40 for axis in axes},
        },
        "question_actuelle": "Quelles conditions s'appliquent ?",
        "date_de_reference_pour_la_recherche": "2026-12-11",
        "extraits_documentaires_valides": [{
            "identifiant_source": axis, "admissible_pour_citation": True,
            "axes_citables": [axis], "extrait": proof,
        } for axis in axes],
    }
    assert provider._compact_public_synthesis(packet, {}) is None
    messages = provider._compact_public_synthesis(packet, {}, allow_partial=True)
    assert messages is not None
    wire = json.loads(messages[1]["content"])
    assert len((messages[0]["content"] + messages[1]["content"]).encode("utf-8")) <= 9000
    assert wire["qualification_juridique_pre_recherche"]["axes_recherche_documentaire"] == axes
    assert 0 < len(wire["extraits_documentaires_valides"]) < 4
    assert all(item["extrait"] == proof for item in wire["extraits_documentaires_valides"])


@pytest.mark.asyncio
@pytest.mark.parametrize("public_scope,source_type,expected_groq", [
    (True, "LEGIFRANCE_API", True),
    (False, "LEGIFRANCE_API", False),
    (True, "PERSONAL_DOCUMENT", False),
])
async def test_entailment_all_gemini_models_on_cooldown_is_public_only(
    groq_config, monkeypatch, caplog, public_scope, source_type, expected_groq,
):
    import json

    monkeypatch.setattr(settings, "juris_provider_resilience_enabled", True)
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-lite-test")
    monkeypatch.setattr(provider, "_gemini_quota_cooldowns", {
        "gemini-test": provider.time.monotonic() + 120,
        "gemini-lite-test": provider.time.monotonic() + 120,
    })
    proof = "L'agent dispose d'un droit à communication de son dossier."
    calls, events = [], []

    def transport(request):
        calls.append(request.url.host)
        assert request.url.host == "api.groq.com"
        assert request.headers["Authorization"] == "Bearer groq-test"
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"verdicts": [{
            "claim_index": 0, "source_id": "SRC-TEST", "verdict": "SUPPORTED",
            "support_quote": proof,
        }]})}}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(
        transport=httpx.MockTransport(transport), **kw))
    kwargs = dict(question="Quels sont les droits en FPT ?",
                  claims=[{"source_id": "SRC-TEST", "text": proof, "quote": proof}],
                  sources=[{"source_id": "SRC-TEST", "source_type": source_type, "text": proof}],
                  facts_period={"groq_public_benchmark": public_scope}, usage_events=events)
    if expected_groq:
        result = await provider.verify_claim_entailment(**kwargs)
        assert result["supported_claim_indices"] == [0]
        assert calls == ["api.groq.com"]
        assert "operation=claim_entailment" in caplog.text
        assert "provider=groq model=openai/gpt-oss-120b http_status=200" in caplog.text
        assert events[0]["provider"] == "groq"
    else:
        with pytest.raises(provider.AIProviderQuotaUnavailable):
            await provider.verify_claim_entailment(**kwargs)
        assert calls == []
        assert events[0]["outcome"] == "PROVIDER_ERROR"
    assert proof not in caplog.text and "groq-test" not in caplog.text


@pytest.mark.parametrize("host,model,expected", [
    ("generativelanguage.googleapis.com", "gemini-test", ("gemini", "gemini-test")),
    ("generativelanguage.googleapis.com", "gemini-lite-test", ("gemini", "gemini-lite-test")),
    ("api.groq.com", "openai/gpt-oss-120b", ("groq", "openai/gpt-oss-120b")),
    ("api.groq.com", "PRIVATE_MODEL_SENTINEL", ("groq", "unknown")),
    ("example.com", "gemini-test", ("unknown", "unknown")),
])
def test_provider_result_attribution_is_bound_to_actual_request(
    groq_config, monkeypatch, caplog, host, model, expected,
):
    monkeypatch.setattr(settings, "juris_provider_resilience_enabled", True)
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-lite-test")
    request = httpx.Request("POST", f"https://{host}/chat/completions",
                            json={"model": model, "messages": ["PRIVATE_TEXT_SENTINEL"]})
    response = httpx.Response(200, request=request, json={"model": "UNTRUSTED_OUTPUT_SENTINEL"})
    assert provider._provider_response_identity(response) == expected
    provider._log_provider_result("answer_generation", response, request_id="test-id")
    assert f"provider={expected[0]} model={expected[1]}" in caplog.text
    assert "request_id=test-id" in caplog.text
    assert "PRIVATE_TEXT_SENTINEL" not in caplog.text
    assert "PRIVATE_MODEL_SENTINEL" not in caplog.text
    assert "UNTRUSTED_OUTPUT_SENTINEL" not in caplog.text


@pytest.fixture
def groq_standard(groq_config, monkeypatch):
    monkeypatch.setattr(settings, "juris_groq_standard_enabled", True)
    monkeypatch.setattr(settings, "groq_public_benchmark_enabled", False)


def test_standard_groq_is_independent_of_legacy_public_benchmark(groq_standard, monkeypatch):
    question = "Ma collectivité a modifié mes fonctions. " * 20
    period = {"groq_standard": True, "period_start": "2025-01-01"}
    docs = [{"source_type": "LEGIFRANCE_API"}]
    assert len(question) > 500
    assert provider.groq_standard_allowed(question, docs, period, history=[{"role": "user", "content": "Je suis titulaire."}])
    assert provider.groq_optional_available(question, standard_request=True)
    assert not provider.groq_standard_allowed(question, docs, {})
    assert not provider.groq_standard_allowed(question, docs, period, allow_local_documents=True)
    assert not provider.groq_standard_allowed(question, docs, period, history=[{"content": "PIÈCES JOINTES TRANSMISES"}])
    monkeypatch.setattr(settings, "juris_groq_standard_enabled", False)
    assert not provider.groq_standard_allowed(question, docs, period)


@pytest.mark.parametrize("private", [
    {"source_type": "LOCAL_DOCUMENT"}, {"source_type": "PERSONAL_DOCUMENT"},
    {"source_type": "LOCAL_COLLECTIVITY_DOCUMENT"},
    {"source_type": "LEGIFRANCE_API", "private_test_only": True},
    {"source_type": "LEGIFRANCE_API", "raw_metadata": {"private_test_only": True}},
    {"source_type": "LEGIFRANCE_API", "raw_payload": {"transfer_status": "TRANSMITTED_FOR_THIS_REQUEST"}},
    {"source_type": "INSTITUTIONAL_GUIDANCE", "source_full_text_ingestion_allowed": True},
    {"source_type": "OTHER_OFFICIAL"},
])
def test_standard_groq_blocks_private_or_unapproved_sources(groq_standard, private):
    assert not provider.groq_standard_allowed(
        "Question FPT", [{"source_type": "LEGIFRANCE_API"}, private], {"groq_standard": True},
    )


def test_standard_groq_approved_guidance_is_context_only(groq_standard):
    guidance = {
        "source_type": "INSTITUTIONAL_GUIDANCE", "source_full_text_ingestion_allowed": True,
        "raw_metadata": {"source_registry_status": "REUSE_APPROVED", "reuse_status": "REUSE_APPROVED"},
        "citation_integrity": {"valid": True, "text_hash_verified": True},
    }
    assert provider.groq_standard_allowed("Question FPT", [guidance], {"groq_standard": True})
    assert not provider.groq_standard_allowed("Question FPT", [{**guidance, "raw_metadata": {}}], {"groq_standard": True})


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 413])
@pytest.mark.parametrize("mixed", [False, True, "duplicate"])
async def test_standard_groq_preserves_case_context_and_more_than_four_sources(groq_standard, monkeypatch, status, mixed):
    import json
    proof = "L'agent territorial peut demander un repos dans les conditions définies par le texte."
    sources = [{
        "source_type": "LEGIFRANCE_API", "source_id": f"PUBLIC_{i}",
        "article": "L123-4", "title": f"Disposition publique de test {i}", "excerpt": proof,
        "full_text": proof, "content_kind": "FULL_TEXT", "requested_effective_date": "2026-12-10",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "public_service_scope": "FPT",
        "analysis_eligible": True, "official_source": True, "citation_integrity": {"valid": True},
    } for i in range(6)]
    if mixed:
        sources.append({**sources[0], "source_type": "INSTITUTIONAL_GUIDANCE",
                        "source_id": sources[0]["source_id"] if mixed == "duplicate" else "UNAPPROVED_GUIDANCE", "claim_eligible": False,
                        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY", "title": "UNAPPROVED_SENTINEL"})
    calls = []
    def transport(request):
        data = json.loads(request.content)
        user = json.loads(data["messages"][1]["content"])
        calls.append(request.url.host)
        assert user["employeur"] == "VILLE_TEST"
        assert user["contexte_questions_utilisateur"]
        if request.url.host == "api.groq.com":
            assert len(user["extraits_documentaires_valides"]) == (5 if mixed == "duplicate" else 6)
            assert "UNAPPROVED_SENTINEL" not in str(user)
            assert request.headers["Authorization"] == "Bearer groq-test"
            if status == 413:
                return httpx.Response(413)
        else:
            assert len(user["extraits_documentaires_valides"]) == (7 if mixed else 6)
            assert request.headers["Authorization"] == "Bearer gemini-test"
        source_id = user["extraits_documentaires_valides"][0]["identifiant_source"]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"claims": [
            {"text": proof, "source_id": source_id, "quote": proof},
        ]})}}]})
    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(transport), **kw))
    result = await provider.analyze_question(
        question="Mon employeur a changé mes fonctions, puis-je contester ?",
        employer="VILLE_TEST", facts_date="2026-12-10", sources=sources,
        conversation_history=[{"role": "user", "content": "Je suis titulaire."}],
        facts_period={"groq_standard": True}, require_claim_evidence=True,
    )
    assert calls == (["api.groq.com"] if status == 200 else ["api.groq.com", "generativelanguage.googleapis.com"])
    assert len(result.transmitted_source_ids) == (7 if mixed and status == 413 else 5 if mixed == "duplicate" else 6)


def test_completed_response_distinguishes_requested_and_reported_model(groq_config, monkeypatch, caplog):
    monkeypatch.setattr(settings, "juris_strict_citable_evidence_enabled", True)
    monkeypatch.setattr(settings, "ai_fallback_models", "gemini-lite-test")
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com", json={"model": "gemini-test"})
    for model in ("gemini-lite-test", "SENSITIVE_VALUE"):
        provider._log_provider_result("synthesis", httpx.Response(200, request=request, json={"model": model}))
    assert "model=gemini-test http_status=200 reported_model=gemini-lite-test" in caplog.text
    assert "reported_model=unknown" in caplog.text and "SENSITIVE_VALUE" not in caplog.text
