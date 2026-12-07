"""Oracle harness contract: tests use synthetic versions, never legal certification."""
import hashlib
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def diagnostic(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("juris_oracle_diagnostic")


@pytest.fixture
def case_record():
    # Synthetic text digest, expressly not a stored decision or a legal ruling.
    case = json.loads((ROOT / "docs/quality/jurisprudence_oracle_pilot_v1.json").read_text(
        encoding="utf-8"
    ))["cases"][0]
    excerpt = "Le tribunal examine le régime indemnitaire et les conditions de maintien de la prime collective."
    full_text = "Motifs de test. " + excerpt + " Fin du texte de test."
    case = {**case, "judicial_reasoning_excerpt": excerpt,
            "text_sha256": hashlib.sha256(full_text.encode()).hexdigest()}
    record = {
        "source_id": case["source_id"], "official_number": case["official_number"],
        "text_sha256": case["text_sha256"], "version_id": case["version_id"],
        "source_key": "JUSTICE_ADMIN_OPEN_DATA", "source_status": "OFFICIAL_XML_IMPORTED",
        "source_registry_status": "VERIFIED", "document_kind": "ADMIN_CASELAW",
        "signature_date": case["signature_date"], "stored_scope": case["scope"],
        "full_text": full_text,
    }
    return case, record


def test_replay_preserves_scope_and_accepts_literal_evidence(diagnostic, case_record):
    case, record = case_record
    source = diagnostic.build_source(case, record)
    replay = diagnostic.fixed_replay(case, source)
    assert replay["citable"] is True
    assert replay["accepted"] == 1
    assert not replay["rejections"]


def test_scope_oracle_does_not_modify_original_metadata(diagnostic, case_record):
    case, record = case_record
    case = {**case, "scope": "GENERAL_PUBLIC_SERVICE"}
    record = {**record, "stored_scope": "GENERAL_PUBLIC_SERVICE"}
    stored = diagnostic.build_source(case, record)
    corrected = diagnostic.build_source(case, record, qualify_oracle=True)
    assert diagnostic.fixed_replay(case, stored)["accepted"] == 0
    assert diagnostic.fixed_replay(case, corrected)["accepted"] == 1
    assert record["stored_scope"] == "GENERAL_PUBLIC_SERVICE"


@pytest.mark.parametrize("change", ["full_text", "version_id", "source_registry_status", "stored_scope"])
def test_changed_provenance_refuses_oracle(diagnostic, case_record, change):
    case, record = case_record
    with pytest.raises(ValueError):
        diagnostic.build_source(case, {**record, change: "changed"})


@pytest.mark.asyncio
async def test_live_synthesis_without_provider_is_not_success(diagnostic, case_record, monkeypatch):
    case, record = case_record

    async def unavailable(**kwargs):
        return None

    monkeypatch.setattr(diagnostic, "analyze_question", unavailable)
    trace = await diagnostic.live_trial(case, diagnostic.build_source(case, record),
                                        stage="SYNTHESIS", trial=1)
    assert trace["status"] == "PROVIDER_NOT_CONFIGURED"
    assert "evidence_validation" not in trace
