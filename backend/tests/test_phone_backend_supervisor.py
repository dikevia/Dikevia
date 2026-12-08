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


def approved_status(sha=NEW, state="success", creator="github-actions[bot]"):
    return {"sha": sha, "statuses": [{
        "context": supervisor.CONTEXT, "state": state,
        "creator": {"login": creator},
        "target_url": "https://github.com/dikevia/Dikevia/actions/runs/123",
    }]}


@pytest.mark.parametrize(("payload", "expected"), [
    (approved_status(), True),
    (approved_status(state="pending"), False),
    (approved_status(state="failure"), False),
    (approved_status(sha=OLD), False),
    (approved_status(creator="unknown"), False),
    ({"sha": NEW, "statuses": []}, False),
])
def test_exact_ci_gate(monkeypatch, payload, expected):
    monkeypatch.setattr(supervisor, "get_json", lambda url: payload)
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
