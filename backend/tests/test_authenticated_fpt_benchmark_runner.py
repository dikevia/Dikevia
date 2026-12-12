"""Behavioral tests for real 100-question Juris benchmark collection.

All tests use a fake transport: zero calls to Render, Auth0, Gemini or PISTE.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location(
    "run_authenticated_fpt_benchmark",
    SCRIPTS / "run_authenticated_fpt_benchmark.py",
)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)
DATASET = ROOT / "docs" / "quality" / "fpt_chatbot_eval_v1.json"
REVISION = "a" * 40


def _fake_transport(request):
    payload = json.loads(request.data)
    return 200, {
        "request_id": "fake-request-not-a-real-legal-review",
        "answer": "Réponse simulée (test de transport uniquement)",
        "sources": [],
        "verification_status": "NON_VERIFIE",
        "revision": REVISION,
        "deadline_exceeded": False,
        "conversation_id": "must-not-be-persisted",
    }


def _run(output, fake=_fake_transport, max_requests=3, ready_revision=REVISION):
    def transport(request):
        if request.get_method() == "GET":
            assert request.full_url.endswith("/ready")
            assert not request.header_items()
            return 200, {"status": "ready", "revision": ready_revision}
        return fake(request)

    return runner.run(
        dataset_path=str(DATASET), output=output,
        base_url=runner.DEFAULT_URL,
        expected_revision=REVISION,
        access_token="test-access-token",
        id_token="test-id-token",
        organization_id="00000000-0000-0000-0000-000000000001",
        max_requests=max_requests, delay_seconds=0,
        request_func=transport,
    )


def test_auth0_headers_and_real_endpoint_contract():
    request = runner.build_request(
        runner.DEFAULT_URL,
        "Quelle est la NBI ?",
        "secret-access", "secret-identity",
        "00000000-0000-0000-0000-000000000001",
    )
    assert request.full_url.endswith("/api/v1/chat/ask")
    assert request.get_method() == "POST"
    headers = dict(request.header_items())
    assert headers["Authorization"] == "Bearer secret-access"
    assert headers["X-oidc-id-token"] == "secret-identity"
    assert headers["X-organization-id"] == "00000000-0000-0000-0000-000000000001"
    assert json.loads(request.data)["public_service"] == "FPT"


def test_100_case_benchmark_collects_only_genuine_api_records(tmp_path):
    output = tmp_path / "responses.jsonl"
    summary = _run(output, max_requests=100)
    assert summary["real_responses_collected"] == 100
    assert summary["cases_remaining"] == 0
    assert summary["legal_reliability_percentage"] is None
    assert summary["legal_validation"] == "HUMAN_REVIEW_NOT_PERFORMED"
    rows = runner.read_previous(output)
    assert len(rows) == 100
    assert rows["FPT-001"]["question"].startswith("Mon employeur")
    assert all("conversation_id" not in row for row in rows.values())
    text = output.read_text(encoding="utf-8")
    assert "secret-access" not in text
    assert "secret-identity" not in text
    assert "test-access-token" not in text


def test_resume_does_not_repeat_chargeable_requests(tmp_path):
    output = tmp_path / "resume.jsonl"
    first = _run(output, max_requests=2)
    assert first["real_responses_collected"] == 2
    second = _run(output, max_requests=2)
    assert second["real_responses_collected"] == 4
    assert len(runner.read_previous(output)) == 4


@pytest.mark.parametrize("http_status", [401, 402, 403, 429])
def test_stop_on_authentication_or_quota_error(tmp_path, http_status):
    calls = []

    def fail(request):
        calls.append(request)
        return http_status, {"detail": "quota"}

    output = tmp_path / "denied.jsonl"
    summary = _run(output, fake=fail)
    assert len(calls) == 1
    assert summary["real_responses_collected"] == 0
    assert summary["halted_reason"] == "AUTH_OR_QUOTA_HTTP_" + str(http_status)
    assert not output.read_text(encoding="utf-8").strip()


def test_server_error_stops_before_burning_more_calls(tmp_path):
    calls = []

    def fail(request):
        calls.append(request)
        return 503, {"detail": "unavailable"}

    result = _run(tmp_path / "failed.jsonl", fake=fail)
    assert len(calls) == 1
    assert result["halted_reason"] == "SERVER_HTTP_503"


def test_no_credentials_or_non_https_base_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        runner.require_safe_base_url("http://dikevia-vector-beta-staging.onrender.com")
    with pytest.raises(ValueError):
        runner.require_safe_base_url("https://example.com@attacker.test/")
    with pytest.raises(ValueError, match="Session Auth0"):
        runner.run(
            dataset_path=str(DATASET), output=tmp_path / "file.jsonl",
            base_url=runner.DEFAULT_URL, expected_revision=REVISION,
            access_token="", id_token="", organization_id="",
        )


def test_duplicate_benchmark_results_fail_closed(tmp_path):
    output = tmp_path / "duplicate.jsonl"
    row = json.dumps({"id": "FPT-001"})
    output.write_text(row + "\n" + row + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="doublon"):
        runner.read_previous(output)



def test_collected_jsonl_can_be_used_directly_to_prepare_human_review(tmp_path):
    from fpt_benchmark import prepare_review

    responses = tmp_path / "responses.jsonl"
    review = tmp_path / "review.json"
    _run(responses, max_requests=100)

    prepare_review(str(DATASET), str(responses), str(review))

    items = json.loads(review.read_text(encoding="utf-8"))
    assert len(items) == 100
    assert items[0]["id"] == "FPT-001"
    assert items[0]["reponse_dikevia"] == "Réponse simulée (test de transport uniquement)"
    assert all(value is None for value in items[0]["evaluations"].values())


def test_benchmark_latency_summary_uses_recorded_response_times(monkeypatch, tmp_path):
    times = iter((0.0, 0.1, 1.0, 1.4, 2.0, 2.9))
    monkeypatch.setattr(runner, "time", type("Clock", (), {"monotonic": lambda: next(times)}))
    summary = _run(tmp_path / "responses.jsonl")
    assert summary["response_latency"] == {"sample_count": 3, "p50_ms": 400, "p95_ms": 900}



def test_wrong_ready_revision_stops_before_authenticated_turn(tmp_path):
    output = tmp_path / "responses.jsonl"

    def unexpected_turn(request):
        pytest.fail("A turn must not run against another deployment")

    with pytest.raises(ValueError, match="SHA attendu"):
        _run(output, fake=unexpected_turn, ready_revision="b" * 40)
    assert not output.exists()


def test_deployment_change_stops_collection_and_keeps_completed_turn(tmp_path):
    output = tmp_path / "responses.jsonl"
    calls = []

    def changes_revision(request):
        status, response = _fake_transport(request)
        calls.append(request)
        if len(calls) == 1:
            response["deadline_exceeded"] = True
        else:
            response["revision"] = "b" * 40
        return status, response

    summary = _run(output, fake=changes_revision)

    assert len(calls) == 2
    assert summary["halted_reason"] == "RESPONSE_REVISION_MISMATCH"
    assert summary["server_deadlines_exceeded"] == 1
    assert summary["real_responses_collected"] == 1
    assert runner.read_previous(output)["FPT-001"]["revision"] == REVISION


@pytest.mark.parametrize("changes", [{"revision": "b" * 40}, {"question": "Ancienne question"}])
def test_resume_rejects_mixed_revision_or_changed_question(tmp_path, changes):
    output = tmp_path / "responses.jsonl"
    _run(output, max_requests=1)
    row = runner.read_previous(output)["FPT-001"]
    output.write_text(json.dumps({**row, **changes}) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="incompatibles"):
        _run(output)


def test_private_source_never_enters_benchmark_output(tmp_path):
    output = tmp_path / "responses.jsonl"

    def private_document(request):
        status, response = _fake_transport(request)
        response["sources"] = [{"source_type": "PERSONAL_DOCUMENT", "title": "Secret test document"}]
        return status, response

    summary = _run(output, fake=private_document)

    assert summary["halted_reason"] == "REQUEST_FAILURE_ValueError"
    assert output.read_text(encoding="utf-8") == ""


def test_partial_native_export_can_be_reviewed_but_not_scored(tmp_path):
    from fpt_benchmark import prepare_review, score

    responses = tmp_path / "responses.json"
    review = tmp_path / "review.json"
    source = tmp_path / "responses.jsonl"
    _run(source, max_requests=3)
    rows = list(runner.read_previous(source).values())
    responses.write_text(json.dumps({"responses": rows}), encoding="utf-8")

    with pytest.raises(ValueError, match="missing_response_ids"):
        prepare_review(str(DATASET), str(responses), str(review))
    prepare_review(str(DATASET), str(responses), str(review), allow_partial=True)

    items = json.loads(review.read_text(encoding="utf-8"))
    assert [item["id"] for item in items] == [row["id"] for row in rows]
    assert all(value is None for item in items for value in item["evaluations"].values())
    with pytest.raises(ValueError, match="exactement une réponse"):
        score(str(DATASET), str(responses), str(review), str(tmp_path / "score.json"))


def test_partial_review_rejects_unknown_id_and_changed_question(tmp_path):
    from fpt_benchmark import prepare_review

    responses = tmp_path / "responses.json"
    review = tmp_path / "review.json"
    source = tmp_path / "responses.jsonl"
    _run(source, max_requests=1)
    row = next(iter(runner.read_previous(source).values()))
    responses.write_text(json.dumps([dict(row, id="FPT-999")]), encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected_response_ids"):
        prepare_review(str(DATASET), str(responses), str(review), allow_partial=True)
    responses.write_text(json.dumps([dict(row, question="Autre question")]), encoding="utf-8")
    with pytest.raises(ValueError, match="Question différente"):
        prepare_review(str(DATASET), str(responses), str(review), allow_partial=True)
    assert not review.exists()


def test_s24_benchmark_uses_only_exact_loopback_origin_without_proxy(monkeypatch):
    from urllib import request

    local = runner.S24_LOOPBACK_URL
    for target in (local + "/ready", local + "/api/v1/chat/ask"):
        with monkeypatch.context() as patch:
            def assert_direct(*handlers):
                assert isinstance(handlers[0], request.ProxyHandler)
                assert handlers[0].proxies == {}
                assert isinstance(handlers[1], runner.NoRedirect)
                raise InterruptedError("synthetic transport inspected")
            patch.setattr(request, "build_opener", assert_direct)
            with pytest.raises(InterruptedError):
                runner.request_answer(request.Request(target))
    assert runner.require_safe_base_url(local + "/") == local
    assert runner.build_request(local, "Question publique", "access", "identity", "org").full_url == (
        local + "/api/v1/chat/ask")
    for address in ("http://127.0.0.2:18000", "http://localhost:18000", local + "?proxy=1",
                    "http://127.0.0.1:18001", "http://127.0.0.1:18000@external.test", local + "/ready"):
        with pytest.raises(ValueError):
            runner.require_safe_base_url(address)


@pytest.mark.parametrize("source", [{"reference_role": "FOUNDER_PRIVATE_DOCUMENTARY_ONLY"},
                                    {"source_key": "PRIVATE_BIP"}, {"source_type": "PRIVATE_BIP"}])
def test_benchmark_export_rejects_explicit_private_bip_metadata(source):
    assert runner.contains_private_source([source])


def test_gemini_30_collects_questions_only_and_pairs_provisional_reference(tmp_path):
    from fpt_benchmark import prepare_review, validate_dataset

    dataset = ROOT / "docs" / "quality" / "gemini_fpt_30_questions_v1.json"
    reference = ROOT / "docs" / "quality" / "gemini_fpt_30_reference_v1.json"
    questions = validate_dataset(str(dataset))
    expected = validate_dataset(str(reference))
    assert len(questions) == 30
    assert [(q["id"], q["question"]) for q in questions] == [(q["id"], q["question"]) for q in expected]
    assert all(q["gold_answer_status"] != "HUMAN_VALIDATED" for q in expected)
    sent = []

    def transport(request):
        if request.get_method() == "GET":
            return 200, {"status": "ready", "revision": REVISION}
        body = json.loads(request.data)
        sent.append(body)
        assert set(body) == {"question", "public_service", "supports_conditional_status", "employer"}
        assert body["question"] == questions[len(sent)-1]["question"]
        return _fake_transport(request)

    output = tmp_path / "responses.jsonl"
    kwargs = dict(dataset_path=str(dataset), output=output, base_url=runner.S24_LOOPBACK_URL,
                  expected_revision=REVISION, access_token="test", id_token="test",
                  organization_id="org", max_requests=15, delay_seconds=0, request_func=transport)
    first = runner.run(**kwargs)
    assert first["real_responses_collected"] == 15
    review = tmp_path / "review.json"
    prepare_review(str(reference), str(output), str(review), allow_partial=True)
    rows = json.loads(review.read_text())
    assert len(rows) == 15
    assert rows[0]["id"] == "Q01" and "délibératif" in rows[0]["criteres_attendus"][0]
    assert all(value is None for value in rows[0]["evaluations"].values())
    second = runner.run(**kwargs)
    assert second["real_responses_collected"] == 30 and len(sent) == 30
    assert second["legal_reliability_percentage"] is None
    assert output.stat().st_mode & 0o777 == 0o600
