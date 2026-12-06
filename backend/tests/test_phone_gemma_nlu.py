import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from phone_gemma_nlu import CASES, LABELS, parse, payload


@pytest.mark.parametrize('label', LABELS)
def test_only_known_labels(label):
    assert parse({'choices': [{'finish_reason': 'stop', 'message': {'content': label}}]}) == label


@pytest.mark.parametrize('content,reason', [('WORKING_TIME', 'length'), ('WORKING_TIME: explanation', 'stop'), ('UNKNOWN', 'stop'), (None, 'stop')])
def test_invalid(content, reason):
    with pytest.raises(ValueError):
        parse({'choices': [{'finish_reason': reason, 'message': {'content': content}}]})


def test_public_only():
    with pytest.raises(ValueError):
        payload('Question privée')
    for question, label in CASES:
        assert label in LABELS
        assert payload(question)['max_tokens'] == 24
        assert payload(question)['chat_template_kwargs'] == {'enable_thinking': False}


def test_worker_duration_matches_solon_benchmark_limit():
    import argparse
    from phone_gemma_nlu import duration_seconds

    assert duration_seconds("30") == 30
    assert duration_seconds("3600") == 3600
    assert duration_seconds("14400") == 14400
    for value in ("29", "14401", "invalid"):
        with pytest.raises(argparse.ArgumentTypeError):
            duration_seconds(value)
