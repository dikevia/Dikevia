import importlib.util
from pathlib import Path
import threading

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("phone_solon_queue_probe", ROOT / "scripts/phone_solon_queue_probe.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def test_finite_worker(monkeypatch):
    done = threading.Event()
    calls = []
    def fake(url, token, **kw):
        calls.append((url, token, kw))
        if url.endswith('/run'):
            assert done.wait(2)
            return {'worker_used': True, 'expected_top1': True, 'fallback': False}
        if url.endswith('/claim'):
            return {'job': {'id': 'job', 'query': 'NBI', 'passages': ['a', 'b']}}
        if url == probe.LOCAL:
            assert token == 'local'
            return {'ranking': [{'index': 0, 'score': .9}, {'index': 1, 'score': .1}]}
        if url.endswith('/complete'):
            assert token == 'remote'
            assert kw['data']['id'] == 'job'
            done.set()
            return {'accepted': True}
        raise AssertionError(url)
    monkeypatch.setattr(probe, 'call', fake)
    assert probe.run('remote', 'local')['worker_used'] is True
    assert len(calls) == 4


def test_fallback_does_not_contact_local(monkeypatch):
    calls = []
    def fake(url, token, **kw):
        calls.append(url)
        return {'fallback': True}
    monkeypatch.setattr(probe, 'call', fake)
    assert probe.run('remote', 'local', fallback=True) == {'fallback': True}
    assert calls == [probe.REMOTE + '/run']
