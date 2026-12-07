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
