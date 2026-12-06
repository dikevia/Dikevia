"""Offline catalogue contract; no models, network or database."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("phone_intent_catalog", ROOT / "scripts" / "phone_intent_catalog.py")
catalog_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(catalog_module)


def test_catalogue_and_evaluation_are_separate():
    catalog = catalog_module.load_catalog(ROOT / "docs/quality/fpt_intent_catalog_v1.json")
    cases = catalog_module.load_cases(ROOT / "docs/quality/fpt_chatbot_eval_v1.json")
    assert len(catalog) == 64
    assert len(cases) == 100
    pilot = catalog_module.select_cases(cases, 10)
    assert len(pilot) == 10
    assert len({case["category"] for case in pilot}) == 10
    assert not {c["question"] for c in cases} & {r["hypothesis"] for r in catalog}


def test_ranker_does_not_receive_expected_intent(tmp_path):
    catalog = catalog_module.load_catalog(ROOT / "docs/quality/fpt_intent_catalog_v1.json")
    cases = catalog_module.load_cases(ROOT / "docs/quality/fpt_chatbot_eval_v1.json")
    case = cases[0]
    calls = []
    def score(premise, hypothesis):
        calls.append((premise, hypothesis))
        assert premise in {case["question"], "projection"}
        return {"entailment": 0.3, "neutral": 0.6, "contradiction": 0.1}
    output = tmp_path / "report.json"
    report = catalog_module.evaluate_catalog([case], catalog, score, project=lambda _: "projection", output=output)
    assert report["completed"] == 1
    assert len(calls) == 128
    assert len(report["cases"][0]["full_ranking"]) == 64
    assert report["cases"][0]["review"]["relevant_ids"] is None
    assert json.loads(output.read_text()) == report


def test_invalid_scores_are_rejected():
    with pytest.raises(ValueError):
        catalog_module.rank_catalog("test", [{"id": "X", "topic": "Y", "hypothesis": "Z"}],
                                    lambda *_: {"entailment": float("nan"), "neutral": 0.0, "contradiction": 0.0})
