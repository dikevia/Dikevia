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


@pytest.mark.asyncio
async def test_dynamic_worker_protocol_projects_unknown_questions_without_raw_text():
    from app.public_model_query import PUBLIC_TERMS, project_query, project_terms
    from phone_gemma_nlu import PUBLIC_TERMS as PHONE_TERMS

    assert PUBLIC_TERMS == PHONE_TERMS
    question = "Mme Alice Exemple, dossier 998877, demande une NBI QPV et un recours."
    projected = project_query(question)
    assert "nbi" in projected and "qpv" in projected and "recours" in projected
    assert "Alice" not in projected and "998877" not in projected
    assert all(term in PUBLIC_TERMS for term in project_terms(question))
    q = GemmaQueue()
    q.claim()  # legacy worker cannot receive a dynamic job
    assert await q.classify_public_query(question, 0.1) == ("WORKER_OFFLINE", None)
    q.claim(protocol=2)
    task = asyncio.create_task(q.classify_public_query(question, 0.5))
    await asyncio.sleep(0)
    assert q.claim() is None
    job = q.claim(protocol=2)
    assert set(job) == {"id", "terms"}
    assert question_for_job(job) == projected
    assert payload(projected)["messages"][1]["content"] == projected
    assert q.complete(job["id"], "REMUNERATION")
    assert await task == ("CLASSIFIED", "REMUNERATION")


def test_dynamic_worker_rejects_raw_or_noncanonical_terms():
    with pytest.raises(ValueError):
        question_for_job({"id": "a" * 32, "terms": ["Alice Exemple"]})
    with pytest.raises(ValueError):
        payload("fonction publique territoriale ; texte privé")


def test_public_projection_handles_spoken_french_and_dotted_acronyms():
    from app.public_model_query import project_terms

    terms = project_terms("Alice Exemple : accident du travail, mi-temps thérapeutique, N.B.I., rapport de mon chef")
    assert {"accident de service", "temps partiel therapeutique", "nbi", "rapport hierarchique"} <= set(terms)
    assert all("alice" not in term and "exemple" not in term for term in terms)


@pytest.mark.asyncio
async def test_public_label_cache_reuses_only_validated_projection_and_expires():
    q = GemmaQueue()
    q.claim(protocol=2)
    task = asyncio.create_task(q.classify_public_query("Alice demande une NBI", 0.5))
    await asyncio.sleep(0)
    job = q.claim(protocol=2)
    assert q.complete(job["id"], "REMUNERATION")
    assert await task == ("CLASSIFIED", "REMUNERATION")
    q.last_v2_poll = float("-inf")
    assert await q.classify_public_query("Bob demande une NBI", 0.5) == ("CACHE_HIT", "REMUNERATION")
    assert await q.classify_public_query("Bob demande des congés annuels", 0.5) == ("WORKER_OFFLINE", None)
    for key, (_, label) in list(q._public_cache.items()):
        q._public_cache[key] = (float("-inf"), label)
    assert await q.classify_public_query("Bob demande une NBI", 0.5) == ("WORKER_OFFLINE", None)


@pytest.mark.parametrize("question,label,topic,expected,excluded", [
    ("Comment demander un temps partiel ?", "WORKING_TIME", "WORKING_TIME", "temps partiel", "heures supplementaires"),
    ("Je veux une promotion interne", "CAREER", "CAREER_AND_PROMOTION", "promotion interne", "mutation"),
    ("Mon accident du travail n'est pas reconnu", "HEALTH_AND_SAFETY", "SICK_LEAVE_AND_SERVICE_INJURY", "accident de service", "conge maladie"),
    ("Comment contester un refus de NBI QPV ?", "REMUNERATION", "REMUNERATION", "nbi", "ifse"),
    ("Quel recours contre une sanction ?", "RECOURSE", "DISCIPLINE", "recours", "prescription"),
])
def test_automatic_advice_is_specific_to_question(question, label, topic, expected, excluded):
    from app.gemma_nlu import automatic_advisory_query

    hint = automatic_advisory_query({"topic": topic, "topics": [topic]}, label, question)
    assert hint is not None
    assert expected in hint and excluded not in hint


def test_automatic_advice_never_invents_or_overrides_legal_topic():
    from app.gemma_nlu import automatic_advisory_query

    assert automatic_advisory_query({"topic": "LEAVE"}, "WORKING_TIME", "conges annuels") is None
    assert automatic_advisory_query({"topic": "UNCLASSIFIED"}, "REMUNERATION", "Alice Exemple") is None
    assert automatic_advisory_query({"topic": "REMUNERATION", "explicit_self_versant_mismatch": "FPH"},
                                    "REMUNERATION", "NBI") is None
    hint = automatic_advisory_query({"topic": "UNCLASSIFIED"}, "DISCIPLINE", "Alice Exemple dossier 123456 : sanction")
    assert hint and "sanction" in hint and "Alice" not in hint and "123456" not in hint


@pytest.mark.asyncio
async def test_multi_theme_planning_roundtrip_and_legacy_worker_isolation():
    from app.gemma_nlu import automatic_advisory_queries
    from phone_gemma_nlu import parse_plan

    queue = GemmaQueue()
    app = FastAPI()
    app.include_router(build_gemma_router(TOKEN, queue=queue))
    question = "Alice Exemple dossier 123456 : accident du travail, refus de protection fonctionnelle, recours"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(BASE + "/claim?protocol=2&plan=true", headers=AUTH)).json() == {"job": None}
        task = asyncio.create_task(queue.plan_public_query(question, 0.5))
        await asyncio.sleep(0)
        assert queue.claim(protocol=2) is None
        job = (await client.get(BASE + "/claim?protocol=2&plan=true", headers=AUTH)).json()["job"]
        assert set(job) == {"id", "terms", "plan"}
        projected = question_for_job(job)
        assert "Alice" not in projected and "123456" not in projected
        assert payload(projected, plan=True)["max_tokens"] == 64
        labels = parse_plan({"choices": [{"finish_reason": "stop", "message": {
            "content": "HEALTH_AND_SAFETY|HARASSMENT_AND_PROTECTION|RECOURSE"}}]})
        assert (await client.post(BASE + "/complete", headers=AUTH,
                                  json={"id": job["id"], "labels": labels})).status_code == 200
        assert await task == ("PLANNED", tuple(labels))
        assert await queue.plan_public_query(question, 0.5) == ("PLAN_CACHE_HIT", tuple(labels))
    hints = automatic_advisory_queries({"topic": "UNCLASSIFIED"}, labels, question)
    assert len(hints) == 3
    assert "accident de service" in hints[0]
    assert "protection fonctionnelle" in hints[1]
    assert "recours" in hints[2]


@pytest.mark.asyncio
async def test_plan_falls_back_to_protocol_two_worker():
    queue = GemmaQueue()
    queue.claim(protocol=2)
    task = asyncio.create_task(queue.plan_public_query("NBI", 0.5))
    await asyncio.sleep(0)
    job = queue.claim(protocol=2)
    assert set(job) == {"id", "terms"}
    assert queue.complete(job["id"], "REMUNERATION")
    assert await task == ("CLASSIFIED", ("REMUNERATION",))


@pytest.mark.parametrize("labels", [
    [], ["DISCIPLINE", "DISCIPLINE"], ["UNCLASSIFIED", "DISCIPLINE"],
    ["DISCIPLINE", "CAREER", "LEAVE", "RECOURSE"], ["UNKNOWN"], ["LEAVE", 123],
])
def test_invalid_multi_theme_plan_is_rejected(labels):
    from app.gemma_nlu import automatic_advisory_queries, valid_plan_labels

    assert not valid_plan_labels(labels)
    assert automatic_advisory_queries({}, labels, "congés annuels") == ()


@pytest.mark.parametrize("raw", ["DISCIPLINE|DISCIPLINE", "UNCLASSIFIED|LEAVE", "UNKNOWN", "LEAVE|CAREER|DISCIPLINE|RECOURSE"])
def test_worker_rejects_invalid_plan_output(raw):
    from phone_gemma_nlu import parse_plan

    with pytest.raises(ValueError):
        parse_plan({"choices": [{"finish_reason": "stop", "message": {"content": raw}}]})


@pytest.mark.asyncio
async def test_personal_question_requires_protocol_three_and_is_not_cached():
    queue = GemmaQueue()
    question = "Une collègue est absente et je demande une prime pour ses missions."
    queue.claim(protocol=2, plan=True)
    assert await queue.plan_personal_query(question, 0.1) == ("WORKER_OFFLINE", ())
    queue.claim(protocol=3, plan=True)
    task = asyncio.create_task(queue.plan_personal_query(question, 0.5))
    await asyncio.sleep(0)
    assert queue.claim(protocol=2, plan=True) is None
    job = queue.claim(protocol=3, plan=True)
    assert set(job) == {"id", "question", "plan"}
    assert question_for_job(job) == question
    assert payload(question, personal=True, plan=True)["messages"][1]["content"] == question
    assert queue.complete(job["id"], ["REMUNERATION"])
    assert await task == ("PLANNED", ("REMUNERATION",))
    assert not queue._public_cache
    assert queue.job is None
    with pytest.raises(ValueError):
        payload(question, plan=True)
    assert await queue.plan_personal_query("x" * 501, 0.1) == ("QUESTION_NOT_ALLOWED", ())
