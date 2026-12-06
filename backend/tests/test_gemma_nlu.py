import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.gemma_nlu import GemmaQueue, LABELS, QUESTIONS, advisory_query, build_gemma_router, canonical_question

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from phone_gemma_nlu import CASES, LABELS as PHONE_LABELS, payload, question_for_job


TOKEN = "a" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}
BASE = "/api/v1/internal/gemma-nlu"


def test_contract_and_explicit_scope():
    assert tuple(q for q, _ in CASES) == QUESTIONS
    assert set(PHONE_LABELS) == LABELS
    for question in QUESTIONS:
        assert canonical_question("GEMMA ON: " + question) == question
    with pytest.raises(ValueError):
        canonical_question("GEMMA ON: " + QUESTIONS[0] + " Mon dossier privé")
    with pytest.raises(ValueError):
        canonical_question(QUESTIONS[0])
    assert "comité social territorial (CST)" in payload(QUESTIONS[2])["messages"][1]["content"]


@pytest.mark.parametrize("job", [{"id": "a" * 32, "case": -1}, {"id": "a" * 32, "case": True},
                                 {"id": "a" * 32, "case": 5}, {"id": "a" * 32, "case": 0, "query": "private"}])
def test_worker_rejects_noncanonical_jobs(job):
    with pytest.raises(ValueError):
        question_for_job(job)


@pytest.mark.parametrize("label", LABELS)
def test_deterministic_topics_always_win(label):
    assert advisory_query({"topic": "UNION_RIGHTS", "topics": ["UNION_RIGHTS"]}, label) is None
    assert advisory_query({"topic": "UNCLASSIFIED", "topics": ["DISCIPLINE"]}, label) is None
    assert advisory_query({"topic": "UNCLASSIFIED", "explicit_self_versant_mismatch": "FPH"}, label) is None


def test_only_fixed_advisory_queries():
    context = {"topic": "UNCLASSIFIED", "topics": []}
    snapshot = context.copy()
    assert advisory_query(context, "DISCIPLINE") == "fonction publique territoriale procédure disciplinaire garanties agent public"
    assert advisory_query(context, "UNCLASSIFIED") is None
    assert advisory_query(context, "Article inventé") is None
    assert context == snapshot


@pytest.mark.asyncio
async def test_http_roundtrip_uses_only_case_index():
    q = GemmaQueue()
    app = FastAPI()
    app.include_router(build_gemma_router(TOKEN, queue=q))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get(BASE + "/claim")).status_code == 401
        assert (await c.get(BASE + "/claim", headers=AUTH)).json() == {"job": None}
        task = asyncio.create_task(q.classify(QUESTIONS[1], 0.5))
        await asyncio.sleep(0)
        assert await q.classify(QUESTIONS[0], 0.5) == ("BUSY", None)
        job = (await c.get(BASE + "/claim", headers=AUTH)).json()["job"]
        assert set(job) == {"id", "case"}
        assert question_for_job(job) == QUESTIONS[1]
        assert (await c.post(BASE + "/complete", json={"id": job["id"], "label": "DISCIPLINE"})).status_code == 401
        assert (await c.post(BASE + "/complete", headers=AUTH, json={"id": job["id"], "label": "DISCIPLINE"})).json() == {"accepted": True}
        assert await task == ("CLASSIFIED", "DISCIPLINE")
        assert q.complete(job["id"], "DISCIPLINE") is False


@pytest.mark.asyncio
async def test_timeout_and_invalid_result_fall_back():
    q = GemmaQueue()
    assert await q.classify(QUESTIONS[0], 0.01) == ("WORKER_OFFLINE", None)
    q.claim()
    assert await q.classify("private", 0.01) == ("QUESTION_NOT_ALLOWED", None)
    assert await q.classify(QUESTIONS[0], 0.01) == ("TIMEOUT", None)
    task = asyncio.create_task(q.classify(QUESTIONS[0], 0.5))
    await asyncio.sleep(0)
    job = q.claim()
    assert not q.complete(job["id"], "Invented label")
    assert await task == ("INVALID_RESULT", None)


def test_combined_question_is_shared_and_budget_is_bounded():
    from app.gemma_nlu import COMBINED_QUESTION
    from app.solon_rag_benchmark import QUESTIONS as SOLON_QUESTIONS
    from app.solon_budget import benchmark_request_deadline, benchmark_work_limit, EXPLICIT_SOLON_MAX_SECONDS

    assert COMBINED_QUESTION in SOLON_QUESTIONS
    assert canonical_question("JURIS IA ON: " + COMBINED_QUESTION) == COMBINED_QUESTION
    with pytest.raises(ValueError):
        canonical_question("JURIS IA ON: " + COMBINED_QUESTION + " privé")
    for question in QUESTIONS:
        assert question in SOLON_QUESTIONS
        assert canonical_question("JURIS IA ON: " + question) == question
        with pytest.raises(ValueError):
            canonical_question("JURIS IA ON: " + question + " Mon dossier privé")
    with pytest.raises(ValueError):
        canonical_question("JURIS IA ON: question non autorisée")
    deadline = benchmark_request_deadline(base=65, mode="COMBINED", founder=True, enabled=True)
    assert deadline == 120
    assert benchmark_request_deadline(base=65, mode="COMBINED", founder=False, enabled=True) == 65
    assert benchmark_work_limit(base=56, deadline=deadline, eligible=True, online=True,
                                cap=EXPLICIT_SOLON_MAX_SECONDS) == 76
