"""Offline checks for the phone supervisor: no network or real handset."""
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import phone_backend_supervisor as supervisor  # noqa: E402

OLD = "a" * 40
NEW = "b" * 40


def approved_status(state="success"):
    return {
        "id": 42, "context": supervisor.CONTEXT, "state": state,
        "target_url": "https://github.com/dikevia/Dikevia/actions/runs/123",
    }


@pytest.mark.parametrize(("sha", "statuses", "detail_patch", "expected"), [
    (NEW, [approved_status()], {}, True),
    (NEW, [approved_status("pending")], {}, False),
    (NEW, [approved_status("failure")], {}, False),
    (OLD, [approved_status()], {}, False),
    (NEW, [approved_status()], {"creator": {"login": "unknown"}}, False),
    (NEW, [approved_status()], {"creator": None}, False),
    (NEW, [approved_status()], {"id": 43}, False),
    (NEW, [approved_status()], {"state": "failure"}, False),
    (NEW, [approved_status()], {"target_url": "https://github.com/dikevia/Dikevia/actions/runs/999"}, False),
    (NEW, [], {}, False),
])
def test_exact_ci_gate(monkeypatch, sha, statuses, detail_patch, expected):
    def get_json(url):
        base = f"{supervisor.API}/commits/{NEW}"
        if url == f"{base}/status":
            return {"sha": sha, "statuses": statuses}
        assert url == f"{base}/statuses?per_page=100"
        return [{**approved_status(), "creator": {"login": "github-actions[bot]"}, **detail_patch}]

    monkeypatch.setattr(supervisor, "get_json", get_json)
    assert supervisor.ci_approved(NEW) is expected


@pytest.mark.parametrize("path", [
    "database/migrations/999.sql", "backend/requirements.txt",
    "backend/requirements-dev.txt", "backend/pyproject.toml",
    "deploy/docker-compose.yml", "scripts/phone_local_backend.py",
])
def test_automatic_update_rejects_operator_changes(path):
    assert not supervisor.safe_changes([path])


def test_automatic_update_allows_legal_code():
    assert supervisor.safe_changes(["backend/app/legal_qualification.py",
                                    "backend/tests/test_legal_qualification.py"])


def test_failed_new_backend_rolls_back_to_previous_commit(monkeypatch, tmp_path):
    old_process, new_process, recovered = Mock(), Mock(), Mock()
    for process in (old_process, new_process, recovered):
        process.poll.return_value = None
    head = OLD
    actions = []

    def git(root, *args):
        nonlocal head
        actions.append(args)
        if args == ("rev-parse", "HEAD"):
            return head
        if args == ("merge", "--ff-only", NEW):
            head = NEW
        if args == ("reset", "--keep", OLD):
            head = OLD
        return ""

    starts = Mock(side_effect=[old_process, new_process, recovered])
    readiness = Mock(side_effect=[True, False, True])
    monkeypatch.setattr(supervisor, "git", git)
    monkeypatch.setattr(supervisor, "clean_main", lambda root: None)
    monkeypatch.setattr(supervisor.backend, "port_free", lambda: True)
    monkeypatch.setattr(supervisor, "candidate", lambda root, current: NEW)
    monkeypatch.setattr(supervisor, "start", starts)
    monkeypatch.setattr(supervisor, "ready", readiness)
    monkeypatch.setattr(supervisor.time, "sleep", Mock(side_effect=[None, KeyboardInterrupt]))
    with pytest.raises(KeyboardInterrupt):
        supervisor.supervise(tmp_path, "full", True, None, 300)
    assert ("merge", "--ff-only", NEW) in actions
    assert ("reset", "--keep", OLD) in actions
    assert head == OLD
    assert starts.call_count == 3
    assert starts.call_args_list[-1].args[-1] == OLD
    old_process.terminate.assert_called_once()
    new_process.terminate.assert_called_once()
