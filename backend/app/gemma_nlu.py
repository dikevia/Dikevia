"""Bounded public-only Gemma routing experiment; never carries personal text."""
import asyncio
import hmac
import json
import re
import secrets
import time
from collections import OrderedDict

from .public_model_query import project_terms, public_query_from_terms

from fastapi import APIRouter, HTTPException, Request

QUESTIONS = (
    "Mon employeur refuse de payer mes heures supplémentaires.",
    "On envisage de me sanctionner sans me laisser consulter mon dossier.",
    "Les élus du CST peuvent-ils recevoir les documents avant la réunion ?",
    "Un agent demande la protection fonctionnelle après des menaces.",
    "Quelles sont les règles du temps partiel dans la fonction publique territoriale ?",
)
PREFIX = "GEMMA ON: "
COMBINED_PREFIX = "JURIS IA ON: "
COMBINED_QUESTION = QUESTIONS[-1]
HINTS = {
    "WORKING_TIME": "fonction publique territoriale durée du travail heures supplémentaires",
    "DISCIPLINE": "fonction publique territoriale procédure disciplinaire garanties agent public",
    "UNION_RIGHTS": "fonction publique territoriale droit syndical comité social territorial formation spécialisée",
    "HARASSMENT_AND_PROTECTION": "fonction publique territoriale protection fonctionnelle harcèlement agent public",
    "REMUNERATION": "fonction publique territoriale rémunération régime indemnitaire traitement NBI IFSE",
    "LEAVE": "fonction publique territoriale congés absences compte épargne temps",
    "CAREER": "fonction publique territoriale carrière avancement mobilité promotion mutation",
    "EMPLOYMENT": "fonction publique territoriale recrutement contrat licenciement titularisation",
    "HEALTH_AND_SAFETY": "fonction publique territoriale santé sécurité accident maladie reclassement",
    "RETIREMENT": "fonction publique territoriale retraite pension",
    "TRAINING": "fonction publique territoriale formation professionnelle CPF",
    "TELEWORK": "fonction publique territoriale télétravail",
    "ETHICS": "fonction publique territoriale déontologie obligations cumul activités",
    "RECOURSE": "fonction publique territoriale recours administratif contentieux délais",
}
LABELS = frozenset(HINTS) | {"UNCLASSIFIED"}
MAX_SECONDS = 15.0
CACHE_MAX_ENTRIES = 128
CACHE_TTL_SECONDS = 900.0


def canonical_question(text):
    if text.startswith(COMBINED_PREFIX):
        question = text[len(COMBINED_PREFIX):]
        if question not in QUESTIONS:
            raise ValueError("Question hors benchmark conjoint")
        return question
    if not text.startswith(PREFIX):
        raise ValueError("Explicit benchmark required")
    return QUESTIONS[QUESTIONS.index(text[len(PREFIX):])]


def advisory_query(context, label):
    # Never displace deterministic topics, change facts or establish legal rights.
    if context.get("topic") != "UNCLASSIFIED" or context.get("topics"):
        return None
    if context.get("explicit_self_versant_mismatch"):
        return None
    return HINTS.get(label)


class GemmaQueue:
    def __init__(self):
        self.job = None
        self.future = None
        self.leased = False
        self.last_poll = float("-inf")
        self.last_v2_poll = float("-inf")
        self._public_cache = OrderedDict()

    async def classify(self, question, timeout):
        if question not in QUESTIONS:
            return "QUESTION_NOT_ALLOWED", None
        return await self._classify({"case": QUESTIONS.index(question)}, timeout)

    async def classify_public_query(self, question, timeout):
        terms = project_terms(question)
        public_query_from_terms(terms)
        # Cache only public vocabulary and validated labels, not raw questions.
        cached = self._public_cache.get(terms)
        if cached is not None:
            expires, label = cached
            if expires > time.monotonic():
                self._public_cache.move_to_end(terms)
                return "CACHE_HIT", label
            del self._public_cache[terms]
        status, label = await self._classify({"terms": list(terms)}, timeout)
        if status == "CLASSIFIED" and label in LABELS:
            self._public_cache[terms] = (time.monotonic() + CACHE_TTL_SECONDS, label)
            self._public_cache.move_to_end(terms)
            while len(self._public_cache) > CACHE_MAX_ENTRIES:
                self._public_cache.popitem(last=False)
        return status, label

    async def _classify(self, payload, timeout):
        if not 0 < timeout <= MAX_SECONDS:
            return "NO_BUDGET", None
        last_poll = self.last_v2_poll if "terms" in payload else self.last_poll
        if time.monotonic() - last_poll > 2.5:
            return "WORKER_OFFLINE", None
        if self.job is not None:
            return "BUSY", None
        self.job = {"id": secrets.token_hex(16), **payload}
        self.future = asyncio.get_running_loop().create_future()
        self.leased = False
        try:
            label = await asyncio.wait_for(self.future, timeout)
            return ("CLASSIFIED", label) if label else ("INVALID_RESULT", None)
        except asyncio.TimeoutError:
            return "TIMEOUT", None
        finally:
            self.job, self.future, self.leased = None, None, False

    def claim(self, protocol=1):
        self.last_poll = time.monotonic()
        if protocol == 2:
            self.last_v2_poll = self.last_poll
        if self.job is None or self.leased or self.future.done():
            return None
        if "terms" in self.job and protocol != 2:
            return None
        self.leased = True
        return dict(self.job)

    def complete(self, job_id, label):
        if self.job is None or not self.leased or self.future.done() or self.job["id"] != job_id:
            return False
        if not isinstance(label, str) or label not in LABELS:
            self.future.set_result(None)
            return False
        self.future.set_result(label)
        return True


gemma_queue = GemmaQueue()


def build_gemma_router(token, *, queue=gemma_queue):
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid benchmark token")
    router = APIRouter(prefix="/api/v1/internal/gemma-nlu", include_in_schema=False)

    def authorize(request):
        values = request.headers.getlist("authorization")
        if len(values) != 1 or not hmac.compare_digest(values[0].encode(), ("Bearer " + token).encode()):
            raise HTTPException(401, "Unauthorized")

    @router.get("/claim")
    async def claim(request: Request, protocol: int = 1):
        authorize(request)
        return {"job": queue.claim(protocol)}

    @router.post("/complete")
    async def complete(request: Request):
        authorize(request)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 1024:
                raise HTTPException(413, "Payload too large")
            raw.extend(part)
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or set(data) != {"id", "label"}:
                raise ValueError()
            if not isinstance(data["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", data["id"]):
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400, "Invalid result") from None
        if not queue.complete(data["id"], data["label"]):
            raise HTTPException(409, "No valid active job")
        return {"accepted": True}

    return router
