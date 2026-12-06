import asyncio

from fastapi import FastAPI
import httpx
import pytest

from app.solon_fpt100 import FPT100_QUESTIONS
from app.solon_rag_benchmark import BenchmarkQueue, QUESTIONS, build_benchmark_router, rerank_public_benchmark

TOKEN = 'a' * 64
AUTH = {'Authorization': 'Bearer ' + TOKEN}
BASE = '/api/v1/internal/solon-rag-benchmark'
PUBLIC = {'L1': 'Texte public A ' * 10, 'L2': 'Texte public B ' * 10}


def lookup(ref):
    return {'source_id': 'FR-CGFP-2026-10-31', 'text': PUBLIC[ref]} if ref in PUBLIC else None


def sources():
    return [dict(source_type='LEGIFRANCE_API', article=ref, excerpt=body,
                 citation_integrity={'valid': True}) for ref, body in PUBLIC.items()]


def params(queue, **overrides):
    return dict(dict(question=QUESTIONS[0], enabled=True, founder=True, isolated=True,
                     lookup=lookup, budget_seconds=.3, queue=queue), **overrides)


@pytest.mark.asyncio
@pytest.mark.parametrize('override', [{'enabled': False}, {'founder': False}, {'isolated': False},
                                      {'question': 'Question personnelle'}, {'budget_seconds': 0}])
async def test_gate(override):
    q = BenchmarkQueue()
    q.claim()
    s = sources()
    assert await rerank_public_benchmark(s, **params(q, **override)) is s
    assert q.claim() is None


@pytest.mark.asyncio
async def test_offline_and_unverified():
    q = BenchmarkQueue()
    s = sources()
    assert await rerank_public_benchmark(s, **params(q)) is s
    q.claim()
    s[0]['excerpt'] += 'information privée'
    assert await rerank_public_benchmark(s, **params(q)) is s
    assert q.claim() is None


@pytest.mark.asyncio
async def test_http_roundtrip_preserves_every_source_and_only_sends_public_text():
    q = BenchmarkQueue()
    app = FastAPI()
    app.include_router(build_benchmark_router(TOKEN, queue=q))
    s = sources()
    private = dict(s[0], source_type='LOCAL_DOCUMENT', excerpt='secret')
    s.insert(1, private)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as c:
        assert (await c.get(BASE + '/claim')).status_code == 401
        assert not q.online()
        assert (await c.get(BASE + '/claim', headers=AUTH)).json() == {'job': None}
        task = asyncio.create_task(rerank_public_benchmark(s, **params(q)))
        await asyncio.sleep(0)
        job = (await c.get(BASE + '/claim', headers=AUTH)).json()['job']
        assert job['query'] == QUESTIONS[0]
        assert job['passages'] == [x.strip() for x in PUBLIC.values()]
        assert (await c.post(BASE + '/complete', json={}, headers={})).status_code == 401
        result = await c.post(BASE + '/complete', headers=AUTH, json={'id': job['id'], 'ranking': [
            {'index': 0, 'score': .1}, {'index': 1, 'score': .8}]})
        assert result.status_code == 200
        assert await task == [s[2], private, s[0]]
        assert s[1] is private
        assert (await c.post(BASE + '/run', headers=AUTH)).status_code == 404


@pytest.mark.asyncio
async def test_timeout_keeps_exact_list():
    q = BenchmarkQueue()
    q.claim()
    s = sources()
    assert await rerank_public_benchmark(s, **params(q, budget_seconds=.01)) is s


def test_scope():
    from app.gemma_nlu import QUESTIONS as GEMMA_QUESTIONS

    assert len(QUESTIONS) == len(set(QUESTIONS))
    assert len(FPT100_QUESTIONS) == 100
    assert QUESTIONS[4:104] == FPT100_QUESTIONS
    assert set(GEMMA_QUESTIONS) <= set(QUESTIONS)
    assert set(QUESTIONS[104:]) == set(GEMMA_QUESTIONS) - set(QUESTIONS[:104])


@pytest.mark.asyncio
@pytest.mark.parametrize('question', FPT100_QUESTIONS)
async def test_exact_public_question_roundtrip(question):
    queue = BenchmarkQueue()
    queue.claim()
    original = sources()
    task = asyncio.create_task(rerank_public_benchmark(original, **params(queue, question=question)))
    await asyncio.sleep(0)
    job = queue.claim()
    assert job is not None
    assert job.query == question
    assert queue.complete(job.id, [{'index': 0, 'score': .1}, {'index': 1, 'score': .8}])
    assert await task == original[::-1]


@pytest.mark.asyncio
@pytest.mark.parametrize('question', FPT100_QUESTIONS)
async def test_private_suffix_rejected(question):
    queue = BenchmarkQueue()
    queue.claim()
    original = sources()
    assert await rerank_public_benchmark(original, **params(queue, question=question + ' Mon dossier privé')) is original
    assert queue.claim() is None


@pytest.mark.asyncio
async def test_explicit_long_budget_roundtrip():
    q = BenchmarkQueue()
    q.claim()
    original = sources()
    task = asyncio.create_task(rerank_public_benchmark(original, **params(q, budget_seconds=8)))
    await asyncio.sleep(0)
    job = q.claim()
    assert job is not None
    assert q.complete(job.id, [{'index': 0, 'score': .1}, {'index': 1, 'score': .8}])
    assert await task == original[::-1]


def test_fpt100_matches_native_fixture():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    fixture = json.loads((root / "android/app/src/main/assets/fpt_questions_100.json").read_text(encoding="utf-8"))
    assert FPT100_QUESTIONS == tuple(item["question"] for item in fixture["cases"])


@pytest.mark.asyncio
async def test_reports_actual_ranking_outcome():
    q = BenchmarkQueue()
    q.claim()
    diagnostics = {"mode": "ON"}
    original = sources()
    task = asyncio.create_task(rerank_public_benchmark(original, **params(q, diagnostics=diagnostics)))
    await asyncio.sleep(0)
    job = q.claim()
    assert job is not None
    assert q.complete(job.id, [{'index': 0, 'score': .1}, {'index': 1, 'score': .8}])
    assert await task == original[::-1]
    assert diagnostics["mode"] == "ON"
    assert diagnostics["status"] == "RANKING_ACCEPTED"
    assert diagnostics["candidates"] == 2
    assert diagnostics["elapsed_ms"] >= 0


@pytest.mark.asyncio
async def test_automatic_ranking_accepts_novel_question_and_exports_only_public_evidence():
    q = BenchmarkQueue()
    q.claim()
    original = sources()
    private = dict(source_type="LOCAL_DOCUMENT", article="L1", excerpt="Alice Exemple, dossier 998877")
    original.insert(1, private)
    question = "Alice Exemple dossier 998877 : recours contre refus de NBI QPV"
    task = asyncio.create_task(rerank_public_benchmark(
        original, **params(q, question=question, automatic=True)))
    await asyncio.sleep(0)
    job = q.claim()
    assert job is not None
    assert "nbi" in job.query and "qpv" in job.query and "recours" in job.query
    assert "Alice" not in job.query and "998877" not in job.query
    assert job.passages == tuple(x.strip() for x in PUBLIC.values())
    assert q.complete(job.id, [{"index": 0, "score": .1}, {"index": 1, "score": .8}])
    assert await task == [original[2], private, original[0]]


@pytest.mark.asyncio
async def test_automatic_ranking_cache_reuses_validated_public_passage_hashes():
    q = BenchmarkQueue()
    q.claim()
    original = sources()
    diagnostics = {}
    task = asyncio.create_task(rerank_public_benchmark(
        original, **params(q, question="Alice demande une NBI", automatic=True, diagnostics=diagnostics)))
    await asyncio.sleep(0)
    job = q.claim()
    assert job is not None
    assert q.complete(job.id, [{"index": 0, "score": .1}, {"index": 1, "score": .8}])
    assert await task == original[::-1]
    assert diagnostics["cache_hit"] is False
    assert diagnostics["order_changed"] is True
    q.last_poll = float("-inf")
    assert await rerank_public_benchmark(
        original, **params(q, question="Bob demande une NBI", automatic=True, diagnostics=diagnostics)
    ) == original[::-1]
    assert diagnostics["cache_hit"] is True
    assert await rerank_public_benchmark(
        original, **params(q, question="Bob demande des congés annuels", automatic=True)
    ) is original
    for key, (_, ranking) in list(q._public_rank_cache.items()):
        q._public_rank_cache[key] = (float("-inf"), ranking)
    assert await rerank_public_benchmark(
        original, **params(q, question="Bob demande une NBI", automatic=True)
    ) is original


@pytest.mark.asyncio
async def test_personal_ranking_uses_full_question_but_never_caches_or_exports_private_passages():
    q = BenchmarkQueue()
    q.claim()
    original = sources()
    private = dict(source_type="LOCAL_DOCUMENT", article="L1", excerpt="Extrait privé fictif")
    original.insert(1, private)
    question = "Une collègue est absente et je demande une prime pour ses missions."
    task = asyncio.create_task(rerank_public_benchmark(
        original, **params(q, question=question, automatic=True, personal_question=True)))
    await asyncio.sleep(0)
    job = q.claim()
    assert job is not None
    assert job.query == question
    assert job.passages == tuple(x.strip() for x in PUBLIC.values())
    assert q.complete(job.id, [{"index": 0, "score": .1}, {"index": 1, "score": .8}])
    assert await task == [original[2], private, original[0]]
    assert not q._public_rank_cache
    assert await rerank_public_benchmark(
        original, **params(q, question=question, automatic=True, personal_question=True, founder=False)
    ) is original
    assert q.claim() is None
