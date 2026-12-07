"""Synthetic tests for the public pilot replay, not legal certification."""
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    module = importlib.import_module("juris_qwen_collaboration_verify")
    cases = json.loads(module.PILOT.read_text(encoding="utf-8"))["cases"]
    rows = []
    for i, case in enumerate(cases, 1):
        rows.append({"number": case["official_number"], "arm": "BASELINE",
                     "status": "OK", "value": {
                         "status": "EXPECTED_SOURCE_SELECTED", "proof": f"P{i}",
                         "version_id": case["version_id"],
                         "document_sha256": case["text_sha256"],
                         "answer": "Proposition juridique synthétique pour le test."}})
    return module, cases, {"scope": "FROZEN_PUBLIC_EVIDENCE", "complete": True, "rows": rows}


@pytest.mark.parametrize("field,value", [
    ("proof", "P9"), ("version_id", "wrong"), ("document_sha256", "wrong"),
    ("answer", "x"), ("status", "WRONG_SOURCE_SELECTED"),
])
def test_untrusted_candidate_is_not_admitted(pilot, field, value):
    module, cases, report = pilot
    report["rows"][0]["value"][field] = value
    assert module.candidates(report, cases)[0]["status"] == "NOT_ADMITTED"


def test_duplicate_is_rejected(pilot):
    module, cases, report = pilot
    report["rows"].append(report["rows"][0])
    with pytest.raises(ValueError, match="Duplicate"):
        module.candidates(report, cases)


@pytest.mark.asyncio
async def test_default_replay_never_calls_verifier(pilot, monkeypatch):
    module, cases, report = pilot
    sources = {c["official_number"]: {"public_service_scope": c["scope"]} for c in cases}
    monkeypatch.setattr(module, "admit", lambda *args: {"claims": [{}], "invalid_claims": []})

    async def forbidden(**kwargs):
        pytest.fail("Unexpected provider call")

    rows = await module.replay(report, cases, sources, verifier=forbidden)
    assert all(r["status"] == "EVIDENCE_ADMITTED_NOT_ENTAILED" for r in rows)


@pytest.mark.asyncio
async def test_rejected_evidence_never_reaches_provider(pilot, monkeypatch):
    module, cases, report = pilot
    sources = {c["official_number"]: {"public_service_scope": c["scope"]} for c in cases}
    monkeypatch.setattr(module, "admit", lambda *args: {"claims": [], "invalid_claims": ["scope"]})

    async def forbidden(**kwargs):
        pytest.fail("Ineligible evidence sent to provider")

    rows = await module.replay(report, cases, sources, live=True, verifier=forbidden)
    assert all(r["status"] == "EVIDENCE_REJECTED" for r in rows)


@pytest.mark.asyncio
async def test_verifier_outage_stops_remaining_calls(pilot, monkeypatch):
    module, cases, report = pilot
    sources = {c["official_number"]: {"public_service_scope": c["scope"]} for c in cases}
    monkeypatch.setattr(module, "admit", lambda *args: {"claims": [{}], "invalid_claims": []})

    async def unavailable(**kwargs):
        raise module.AIProviderUnavailable("test")

    rows = await module.replay(report, cases, sources, live=True, verifier=unavailable)
    assert rows[0]["status"] == "VERIFIER_UNAVAILABLE"
    assert rows[1]["status"] == "EVIDENCE_ADMITTED_NOT_ENTAILED"


@pytest.mark.asyncio
async def test_supported_verdict_still_requires_review(pilot, monkeypatch):
    module, cases, report = pilot
    sources = {c["official_number"]: {"public_service_scope": c["scope"]} for c in cases}
    monkeypatch.setattr(module, "admit", lambda *args: {"claims": [{}], "invalid_claims": []})

    async def support(**kwargs):
        return {"valid": True, "supported_claim_indices": [0]}

    rows = await module.replay(report, cases, sources, live=True, verifier=support)
    assert all(r["status"] == "MODEL_SUPPORT_REVIEW_REQUIRED" and r["legal_review"] == "PENDING" for r in rows)
