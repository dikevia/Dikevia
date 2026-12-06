import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from phone_solon_rag_benchmark import work, transient  # noqa: E402


class Clock:
    now = 0.

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_reconnect_and_rank(capsys):
    clock = Clock()
    job = {'id': 'job', 'query': 'public', 'passages': ['a', 'b']}
    responses = iter([TimeoutError(), {'job': job}, {'ranking': []}, {'accepted': True}])

    def request(url, token, **kwargs):
        clock.sleep(.1)
        value = next(responses, {'job': None})
        if isinstance(value, Exception):
            raise value
        return value

    assert work('remote', 'local', 2, request=request, clock=clock, sleep=clock.sleep) == 1
    output = capsys.readouterr().out
    assert 'CLAIM_RETRY 1' in output and 'WORKER_CONNECTED' in output and 'TASK_COMPLETED 1' in output


def test_bounded_retries():
    clock = Clock()
    count = 0

    def request(*args, **kwargs):
        nonlocal count
        count += 1
        raise TimeoutError()

    with pytest.raises(TimeoutError):
        work('remote', 'local', 60, request=request, clock=clock, sleep=clock.sleep)
    assert count == 5


@pytest.mark.parametrize('status,expected', [(401, False), (403, False), (429, False), (503, True)])
def test_http_retry_classification(status, expected):
    assert transient(HTTPError('url', status, 'error', {}, None)) is expected


def test_long_campaign_duration():
    from argparse import ArgumentTypeError
    from phone_solon_rag_benchmark import duration_seconds

    for value in ("30", "180", "7200", "14400"):
        assert duration_seconds(value) == int(value)
    for value in ("29", "14401", "-1", "abc"):
        with pytest.raises(ArgumentTypeError):
            duration_seconds(value)
