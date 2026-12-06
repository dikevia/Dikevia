import asyncio

import pytest

from app.solon_queue import SolonQueue, preserve_evidence_order


@pytest.mark.asyncio
async def test_worker_roundtrip_and_single_slot():
    queue = SolonQueue()
    task = asyncio.create_task(queue.rank('NBI', ('texte A', 'texte B'), 1))
    await asyncio.sleep(0)
    job = queue.claim()
    assert job.query == 'NBI'
    assert queue.claim() is None
    assert await queue.rank('autre', ('a', 'b'), 1) is None
    assert not queue.complete('wrong', [])
    assert queue.complete(job.id, [{'index': 0, 'score': .1}, {'index': 1, 'score': .8}])
    assert not queue.complete(job.id, [])
    assert await task == (1, 0)
    assert queue.claim() is None


@pytest.mark.asyncio
async def test_unavailable_worker_and_late_result():
    queue = SolonQueue()
    task = asyncio.create_task(queue.rank('NBI', ('a', 'b'), .02))
    await asyncio.sleep(0)
    job = queue.claim()
    assert await task is None
    assert not queue.complete(job.id, [])
    assert queue.claim() is None


@pytest.mark.asyncio
@pytest.mark.parametrize('rows', [[], [{'index': 0, 'score': .1}]*2,
    [{'index': 0, 'score': float('nan')}, {'index': 1, 'score': .1}],
    [{'index': 0, 'score': True}, {'index': 1, 'score': .1}],
    [{'index': 0, 'score': 2}, {'index': 1, 'score': .1}]])
async def test_invalid_result_falls_back(rows):
    queue = SolonQueue()
    task = asyncio.create_task(queue.rank('NBI', ('a', 'b'), 1))
    await asyncio.sleep(0)
    job = queue.claim()
    assert not queue.complete(job.id, rows)
    assert await task is None


@pytest.mark.asyncio
async def test_cancellation_releases_slot():
    queue = SolonQueue()
    task = asyncio.create_task(queue.rank('NBI', ('a', 'b'), 1))
    await asyncio.sleep(0)
    job = queue.claim()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert queue.claim() is None
    assert not queue.complete(job.id, [])
    assert await queue.rank('NBI', ('a', 'b'), .01) is None


@pytest.mark.asyncio
async def test_limits():
    queue = SolonQueue()
    assert await queue.rank('x'*501, ('a', 'b'), 1) is None
    assert await queue.rank('x', ('a',)*9, 1) is None
    assert await queue.rank('x', ('a', 'b'*1201), 1) is None
    assert await queue.rank('x', ('a', 'b'), 4) is None
    assert queue.claim() is None


def test_preserve_sources_and_non_candidate_positions():
    sources = [{'id': 'a'}, {'id': 'protected'}, {'id': 'b'}]
    result = preserve_evidence_order(sources, (0, 2), (1, 0))
    assert result == [sources[2], sources[1], sources[0]]
    assert result[1] is sources[1]
    assert sources[0]['id'] == 'a'
    for bad in (None, (0, 0), (0, 2), (True, 0)):
        assert preserve_evidence_order(sources, (0, 2), bad) is sources
