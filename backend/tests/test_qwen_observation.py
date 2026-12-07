"""Synthetic tests: Qwen observation must not change production evidence or answers."""
import asyncio
import copy
import time

import pytest

from app import qwen_observation as q


class Packet:
    evidence = (object(),)

    def wire(self):
        return [{"id": "P1", "text": "Extrait public de test.", "axes": ["A1"]}]


@pytest.mark.asyncio
async def test_queue_binds_one_active_job():
    worker = q.QwenQueue()
    assert await worker.submit("Question", Packet(), 2) is None
    assert worker.claim() is None
    task = asyncio.create_task(worker.submit("Question", Packet(), 2))
    await asyncio.sleep(0)
    job = worker.claim()
    assert job and job["question"] == "Question"
    assert worker.claim() is None
    assert await worker.submit("Other", Packet(), 2) is None
    candidate = {"reponse": "Proposition", "preuve": "P1", "axe": "A1"}
    assert worker.complete("wrong", candidate) is False
    assert worker.complete(job["id"], candidate) is True
    assert await task == candidate
    assert worker.complete(job["id"], candidate) is False
    assert worker.job is None


@pytest.mark.asyncio
async def test_cancellation_releases_queue():
    worker = q.QwenQueue()
    worker.claim()
    task = asyncio.create_task(worker.submit("Question", Packet(), 2))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert worker.job is None
    assert worker.claim() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,authorized,budget,expected", [
    (False, True, 20, "DISABLED"),
    (True, False, 20, "DISABLED"),
    (True, True, 0, "NO_BUDGET"),
    (True, True, 20, "WORKER_OFFLINE"),
])
async def test_early_fallback_never_builds_packet(monkeypatch, enabled, authorized, budget, expected):
    def forbidden(*args):
        pytest.fail("Packet built on inactive observation")
    monkeypatch.setattr(q, "build_packet", forbidden)
    assert await q.observe(question="Question", sources=[], axes=[], facts_period=None,
                           enabled=enabled, authorized=authorized, budget_seconds=budget,
                           worker=q.QwenQueue()) == expected


@pytest.mark.asyncio
async def test_observation_only_reports_status(monkeypatch):
    class Worker:
        def online(self):
            return True

        async def submit(self, question, packet, timeout):
            assert timeout == 20
            return {"reponse": "Proposition", "preuve": "P1", "axe": "A1"}

    sources = [{"source_id": "original", "excerpt": "test"}]
    original = copy.deepcopy(sources)
    monkeypatch.setattr(q, "build_packet", lambda *args: Packet())
    monkeypatch.setattr(q, "validate_candidate", lambda *args, **kwargs: {"claims": [{}]})
    status = await q.observe(question="Question", sources=sources, axes=[], facts_period=None,
                             enabled=True, authorized=True, budget_seconds=20, worker=Worker())
    assert status == "CANDIDATE_ADMITTED_NOT_ENTAILED"
    assert sources == original


def test_invalid_token_refuses_router():
    with pytest.raises(ValueError):
        q.build_router("invalid")
