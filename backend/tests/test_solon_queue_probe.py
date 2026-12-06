import asyncio

import httpx
import pytest
from fastapi import FastAPI

from app.solon_queue_probe import build_queue_probe_router

TOKEN = 'a' * 64
AUTH = {'Authorization': 'Bearer ' + TOKEN}
BASE = '/api/v1/internal/solon-queue-probe'


def client(timeout=.1):
    app = FastAPI()
    app.include_router(build_queue_probe_router(TOKEN, timeout=timeout))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test')


async def claim_job(c):
    for _ in range(50):
        r = await c.get(BASE + '/claim', headers=AUTH)
        if r.json()['job']:
            return r.json()['job']
        await asyncio.sleep(.001)
    raise AssertionError('No job')


@pytest.mark.asyncio
async def test_all_routes_require_auth_and_reject_custom_query():
    async with client() as c:
        for method, path in [('POST', '/run'), ('GET', '/claim'), ('POST', '/complete')]:
            assert (await c.request(method, BASE + path)).status_code == 401
        r = await c.post(BASE + '/run', headers=AUTH, json={'query': 'private'})
        assert r.status_code == 400
        assert (await c.get(BASE + '/claim', headers=AUTH)).json() == {'job': None}


@pytest.mark.asyncio
async def test_synthetic_roundtrip():
    async with client(.5) as c:
        task = asyncio.create_task(c.post(BASE + '/run', headers=AUTH))
        job = await claim_job(c)
        assert job['query'] == 'Comment obtenir la NBI ?'
        assert (await c.get(BASE + '/claim', headers=AUTH)).json() == {'job': None}
        rows = [{'index': 0, 'score': .1}, {'index': 1, 'score': .8}, {'index': 2, 'score': .2}]
        payload = {'id': job['id'], 'ranking': rows}
        assert (await c.post(BASE + '/complete', headers=AUTH, json=payload)).json() == {'accepted': True}
        result = (await task).json()
        assert result['worker_used'] and result['expected_top1'] and not result['fallback']
        assert (await c.post(BASE + '/complete', headers=AUTH, json=payload)).status_code == 409


@pytest.mark.asyncio
async def test_no_worker_returns_fallback():
    async with client(.02) as c:
        result = (await c.post(BASE + '/run', headers=AUTH)).json()
        assert result['fallback'] and not result['worker_used'] and result['expected_top1'] is None


@pytest.mark.asyncio
async def test_invalid_result_and_large_body():
    async with client(.5) as c:
        task = asyncio.create_task(c.post(BASE + '/run', headers=AUTH))
        job = await claim_job(c)
        assert (await c.post(BASE + '/complete', headers=AUTH, content=b'x'*4097)).status_code == 413
        assert (await c.post(BASE + '/complete', headers=AUTH, json={'id': job['id'], 'ranking': []})).status_code == 409
        assert (await task).json()['fallback']


def test_invalid_token():
    with pytest.raises(ValueError):
        build_queue_probe_router('')
