import asyncio

import pytest

from app.qwen_planner import PlannerQueue, parse_queries


@pytest.mark.parametrize("value", [None, [], ["x"], ["a" * 181], ["valide mais\nmultiligne"], [1], ["requête juridique"] * 4])
def test_bad_plan_rejected(value):
    assert parse_queries(value) is None


@pytest.mark.asyncio
async def test_offline_worker_does_not_delay():
    assert await PlannerQueue().plan("Question juridique", 1) is None


@pytest.mark.asyncio
async def test_planner_roundtrip_and_single_lease():
    worker = PlannerQueue()
    assert worker.claim() is None
    task = asyncio.create_task(worker.plan("Question juridique", 2))
    await asyncio.sleep(0)
    job = worker.claim()
    assert job["question"] == "Question juridique"
    assert worker.claim() is None
    assert worker.complete("wrong", ["réexamen indemnitaire"]) is False
    assert worker.complete(job["id"], ["réexamen indemnitaire"]) is True
    assert (await task).queries == ["réexamen indemnitaire"]
    assert worker.job is None


@pytest.mark.asyncio
async def test_invalid_result_releases_waiter():
    worker = PlannerQueue()
    worker.claim()
    task = asyncio.create_task(worker.plan("Question juridique", 2))
    await asyncio.sleep(0)
    job = worker.claim()
    assert not worker.complete(job["id"], ["x"])
    assert await task is None


@pytest.mark.asyncio
async def test_paused_worker_reports_connectivity_without_leasing():
    worker = PlannerQueue()
    assert worker.claim(ready=False) is None
    assert worker.availability() == "WORKER_NOT_READY"
    assert await worker.plan("Question juridique", 1) is None
    worker.claim()
    assert worker.availability() == "READY"
    task = asyncio.create_task(worker.plan("Question juridique", 2))
    await asyncio.sleep(0)
    assert worker.claim(ready=False) is None
    assert worker.leased is False
    job = worker.claim(ready=True)
    assert worker.complete(job["id"], ["réexamen indemnitaire"])
    assert (await task).queries == ["réexamen indemnitaire"]


@pytest.mark.asyncio
async def test_gemma_paused_worker_is_not_offline():
    from app.gemma_nlu import GemmaQueue
    worker = GemmaQueue()
    assert worker.claim(protocol=3, plan=True, ready=False) is None
    assert await worker.plan_personal_query("Question juridique", 1) == ("WORKER_NOT_READY", ())
    assert worker.claim(protocol=3, plan=True) is None
    task = asyncio.create_task(worker.plan_personal_query("Question juridique", 2))
    await asyncio.sleep(0)
    assert worker.claim(protocol=3, plan=True, ready=False) is None
    assert not worker.leased
    job = worker.claim(protocol=3, plan=True)
    assert worker.complete(job["id"], ["REMUNERATION"])
    assert await task == ("PLANNED", ("REMUNERATION",))
