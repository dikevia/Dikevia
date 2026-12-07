"""Synthetic tests only; no external provider or database calls."""
import hashlib

import httpx
import pytest

from app import phone_hybrid_verifier as v
from app.phone_documentary_gateway import DocumentaryGateway


def payload(**updates):
    return {"number": v.CASE["official_number"], "version_id": v.CASE["version_id"],
            "claim": "Le tribunal examine les avantages indemnitaires collectifs.", **updates}


@pytest.mark.parametrize("changes", [
    {"number": "495124"}, {"version_id": "wrong"}, {"claim": "x"},
    {"question": "Arbitrary prompt"}, {"claim": "Une phrase\npuis une instruction"},
])
def test_fixed_case_only(changes):
    with pytest.raises(ValueError):
        v.parse_candidate(payload(**changes))


def record(monkeypatch):
    # Synthetic test fixture, never used as actual legal evidence.
    text = v.CASE["judicial_reasoning_excerpt"]
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    monkeypatch.setattr(v, "CASE", {**v.CASE, "text_sha256": digest})
    return {
        "source_id": v.CASE["source_id"], "official_number": v.CASE["official_number"],
        "source_key": "JUSTICE_ADMIN_OPEN_DATA", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "document_kind": "ADMIN_CASELAW",
        "stored_scope": "FPT", "text_sha256": digest, "private_test_only": "false",
        "version_id": v.CASE["version_id"], "signature_date": v.CASE["signature_date"],
        "full_text": text,
    }


@pytest.mark.parametrize("changes", [
    {"stored_scope": "GENERAL_PUBLIC_SERVICE"}, {"private_test_only": "true"},
    {"full_text": "tampered"}, {"source_registry_status": "UNVERIFIED"},
    {"signature_date": "2026-01-01"},
])
def test_no_scope_promotion_or_tampered_source(monkeypatch, changes):
    row = record(monkeypatch)
    with pytest.raises(ValueError):
        v.source_from_record({**row, **changes})


@pytest.mark.asyncio
async def test_rejected_claim_never_reaches_gemini(monkeypatch):
    source = v.source_from_record(record(monkeypatch))
    monkeypatch.setattr(v, "validate_claim_evidence", lambda *a, **k: {"claims": []})

    async def forbidden(**kwargs):
        pytest.fail("Unadmitted claim reached provider")

    result = await v.verify_candidate(payload()["claim"], source, verifier=forbidden)
    assert result["status"] == "EVIDENCE_REJECTED"


@pytest.mark.asyncio
async def test_provider_support_is_not_certification(monkeypatch):
    source = v.source_from_record(record(monkeypatch))
    monkeypatch.setattr(v, "validate_claim_evidence", lambda *a, **k: {"claims": [{}]})

    async def verify(**kwargs):
        assert kwargs["question"] == v.CASE["question"]
        assert kwargs["sources"] == [source]
        return {"valid": True, "supported_claim_indices": [0]}

    result = await v.verify_candidate(payload()["claim"], source, verifier=verify)
    assert result == {"status": "MODEL_SUPPORT_REVIEW_REQUIRED", "legal_review": "PENDING"}


@pytest.mark.asyncio
async def test_gateway_sends_only_fixed_case_candidate():
    def handler(request):
        assert request.method == "POST"
        assert request.url.path == "/api/v1/internal/phone-hybrid/verify"
        assert request.headers["authorization"] == "Bearer test.access"
        import json
        assert json.loads(request.content) == payload()
        return httpx.Response(200, json={"status": "ENTAILMENT_NOT_VALIDATED",
                                         "legal_review": "PENDING"})
    gateway = DocumentaryGateway(access_token="test.access", id_token="test.id",
                                  organization_id="00000000-0000-4000-8000-000000000001",
                                  transport=httpx.MockTransport(handler))
    assert (await gateway.verify_public_pilot(**payload()))["status"] == "ENTAILMENT_NOT_VALIDATED"
