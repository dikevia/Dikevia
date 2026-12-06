import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("fpt_contrastive", ROOT / "scripts/evaluate_fpt_contrastive.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture():
    items = [{"id": i, "text": i} for i in ("q", "p", "n")]
    dataset = {"items": items, "cases": [{"id": "test", "query": "q", "positive": "p", "negative": "n"}]}
    export = {"model": "synthetic", "dimensions": 2, "items": [
        dict(item, embedding=vector) for item, vector in zip(items, [[1, 0], [2, 0], [0, 1]])
    ]}
    return dataset, export


def test_contrastive_positive_and_tie():
    dataset, export = fixture()
    assert module.evaluate(dataset, export)["accuracy"] == 1
    export["items"][2]["embedding"] = [1, 0]
    assert module.evaluate(dataset, export)["accuracy"] == 0


@pytest.mark.parametrize("bad", [[0, 0], [1], [float("nan"), 1], [True, 1]])
def test_invalid_vectors(bad):
    dataset, export = fixture()
    export["items"][1]["embedding"] = bad
    with pytest.raises(ValueError):
        module.evaluate(dataset, export)


def test_incomplete_or_mismatched_exports():
    dataset, export = fixture()
    export["items"][1]["text"] = "different"
    with pytest.raises(ValueError):
        module.evaluate(dataset, export)
    dataset, export = fixture()
    export["items"].pop()
    with pytest.raises(ValueError):
        module.evaluate(dataset, export)
