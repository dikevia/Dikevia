import importlib
import json
from pathlib import Path

import pytest

@pytest.fixture(scope="module")
def replay():
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
        return importlib.import_module("replay_juris_fpt10")


def controlled_fixture():
    text = "L'autorité territoriale accorde le repos compensateur dans les conditions fixées."
    source_id = "LEGIARTI000012345678"
    source = {
        "source_id": source_id, "source_type": "LEGIFRANCE_API", "article": "L123-4",
        "text": text, "excerpt": text, "content_kind": "FULL_TEXT",
        "temporal_status": "IN_FORCE_ON_REQUESTED_DATE", "public_service_scope": "FPT",
        "analysis_eligible": True, "official_source": True, "citation_integrity": {"valid": True},
    }
    claim = {"text": "L'autorité territoriale peut accorder un repos compensateur.", "source_id": source_id, "quote": text}
    verdict = {"claim_index": 0, "source_id": source_id, "verdict": "SUPPORTED", "support_quote": text}
    return source, claim, verdict


@pytest.mark.parametrize(("generation", "outcome"), [
    ('{"claims": []}', "EMPTY_CLAIMS"),
    ('{"claims":', "INVALID_FORMAT"),
])
def test_replay_distinguishes_empty_claims_from_bad_transport(replay, generation, outcome):
    source, _, _ = controlled_fixture()
    result = replay.controlled_replay({
        "sources": [source], "transmitted_excerpts": {source["source_id"]: source["text"]},
        "generation": generation,
    })
    assert result["generation"] == outcome
    assert result["accepted"] == 0


@pytest.mark.parametrize(("override", "rejection", "supported"), [
    ({}, {}, 1),
    ({"verdict": "CONTRADICTED", "support_quote": ""}, {"not_supported": 1}, 0),
    ({"source_id": "LEGIARTI000099999999"}, {"source_id_mismatch": 1}, 0),
    ({"support_quote": "L'autorité permet un repos de nature compensatrice."}, {"support_quote_not_in_source": 1}, 0),
])
def test_replay_separates_verifier_decision_from_invalid_verifier_payload(replay, override, rejection, supported):
    source, claim, verdict = controlled_fixture()
    result = replay.controlled_replay({
        "sources": [source], "transmitted_excerpts": {source["source_id"]: source["text"]},
        "generation": json.dumps({"claims": [claim]}),
        "entailment": json.dumps({"verdicts": [{**verdict, **override}]}),
    })
    assert result["accepted"] == 1
    assert result["supported"] == supported
    assert result["verifier_rejections"] == rejection
    assert claim["text"] not in json.dumps(result)


def test_quote_present_in_full_text_but_absent_from_transmitted_excerpt_is_rejected(replay):
    source, claim, _ = controlled_fixture()
    result = replay.controlled_replay({
        "sources": [source], "transmitted_excerpts": {source["source_id"]: "Autre passage public du même document."},
        "generation": json.dumps({"claims": [claim]}),
    })
    assert result["accepted"] == 0
    assert result["claim_rejections"] == {"quote_not_in_transmitted_excerpt": 1}


def test_only_correlated_public_source_traces_are_rendered(replay):
    request = "11111111-2222-4333-8444-555555555555"
    other_request = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    logs = [
        {"message": f"JURIS_TURN_DURATION request_id={other_request} reason=UNRELATED"},
        f"JURIS_DOCUMENTARY_STAGE request_id={request} phase=transmitted total=2 public_refs=LEGIFRANCE_API:official,PERSONAL_DOCUMENT:private",
        f"JURIS_CLAIM_VALIDATION request_id={request} proposed=2 accepted=2 rejected={{}} coverage={{}}",
        f"JURIS_CLAIM_FINAL_CITATION request_id={request} checked=2 rejected=1",
    ]
    assert replay.stage_records(logs, request) == {
        "documentary": {"transmitted": [{"total": 2, "public_refs": ["LEGIFRANCE_API:official"]}]},
        "claim_validation": {"proposed": "2", "accepted": "2", "rejected": {}, "coverage": {}},
        "final_citation": {"checked": 2, "rejected": 1},
    }


def test_replay_rejects_modified_benchmark_wording(replay):
    questions = json.loads(replay.DATASET.read_text(encoding="utf-8"))["cases"][:10]
    assert len(replay.report(questions)["cases"]) == 10
    questions[0]["question"] += " modifiée"
    with pytest.raises(ValueError, match="FPT-001"):
        replay.report(questions)


def test_replay_preserves_bounded_embedding_diagnostics(replay):
    questions = json.loads(replay.DATASET.read_text(encoding="utf-8"))["cases"][:10]
    questions[0]["embedding_diagnostics"] = {
        "status": "ENCODED", "encoding_ms": 180, "readiness_ms": 5120, "page_attempts": 2,
        "embedding": [0.5], "error": "private string", "failure_code": "CSP_BLOCKED", "webview_major": 129,
    }
    assert replay.report(questions)["cases"][0]["embedding_diagnostics"] == {
        "status": "ENCODED", "encoding_ms": 180, "readiness_ms": 5120, "page_attempts": 2,
        "failure_code": "CSP_BLOCKED", "webview_major": 129,
    }


def test_extended_replay_counts_fallback_reason_and_stage_timing(replay):
    questions = json.loads(replay.DATASET.read_text(encoding="utf-8"))["cases"][:12]
    request = "11111111-2222-4333-8444-555555555555"
    questions[11]["request_id"] = request
    logs = [
        f"JURIS_RETRIEVAL_TIMING request_id={request} branch=neon_index elapsed_ms=120",
        f"JURIS_STAGE_TIMING request_id={request} phase=answer_generation elapsed_ms=410 cumulative_ms=800",
        f"JURIS_LITERAL_DOCUMENTARY_ANSWER request_id={request} original_reason=ANSWER_GENERATION_QUOTA articles=1",
    ]
    assert replay.report(questions, logs, limit=12)["cases"][-1]["trace"] == {
        "timing_ms": {"neon_index": [120], "answer_generation": [410]},
        "documentary_fallback_reason": "ANSWER_GENERATION_QUOTA",
    }


def test_evidence_history_tracks_distinct_versions_without_inventing_missing_stages(replay):
    request = "11111111-2222-4333-8444-555555555555"
    first = "LEGIFRANCE_LEGI:CORPUS_VERSION_one"
    second = "LEGIFRANCE_LEGI:CORPUS_VERSION_two"
    official = "LEGIARTI000000000001"
    logs = [
        f"JURIS_DOCUMENTARY_STAGE request_id={request} phase=neon_retrieved total=2 public_refs={first},{second} public_official_ids={first}:{official},{second}:{official}",
        f"JURIS_DOCUMENTARY_STAGE request_id={request} phase=neon_interleaved total=2 public_refs={first},{second}",
        f"JURIS_DOCUMENTARY_STAGE request_id={request} phase=generation_selected total=1 public_refs={second}",
        f"DIKEVIA_SOURCE_EXCLUSION request_id={request} phase=pre_display_filter source_type=LEGIFRANCE_LEGI source_ref=CORPUS_VERSION_one reason=temporal_applicability_unproven",
        f"JURIS_DOCUMENTARY_STAGE request_id={request} phase=cited total=1 public_refs={second}",
        f"JURIS_DOCUMENTARY_STAGE request_id={request} phase=cited total=1 public_refs={second}",
        f"DIKEVIA_SOURCE_EXCLUSION request_id={request} phase=test source_type=PERSONAL_DOCUMENT source_ref=private-id reason=irrelevant",
    ]
    history = replay.evidence_history(replay.stage_records(logs, request))
    assert history[first] == {
        "observed_stages": ["neon_retrieved", "neon_interleaved"],
        "exclusions": [{"phase": "pre_display_filter", "reason": "temporal_applicability_unproven"}],
        "official_ids": [official],
    }
    assert history[second] == {
        "observed_stages": ["neon_retrieved", "neon_interleaved", "generation_selected", "cited"],
        "exclusions": [], "official_ids": [official],
    }
    assert len(history) == 2
    assert "private-id" not in json.dumps(history)
    assert "transmitted" not in history[second]["observed_stages"]
