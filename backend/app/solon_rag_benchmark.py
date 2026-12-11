"""Public evidence ranking; full question only on explicit personal founder path."""
import hmac
import hashlib
from collections import OrderedDict
import json
import re
import time

from fastapi import APIRouter, HTTPException, Request, Response

from .solon_queue import SolonQueue, preserve_evidence_order
from .solon_diagnostics import Reason, emit, gate
from .solon_fpt100 import FPT100_QUESTIONS
from .gemma_nlu import QUESTIONS as GEMMA_QUESTIONS
from .solon_budget import EXPLICIT_SOLON_MAX_SECONDS
from .legal_corpus import is_verified_stored_normative_version
from .solon_public_evidence import stored_public_passage
from .public_model_query import project_query

QUESTIONS = (
    "Quels sont les droits en matière de congés annuels ?",
    "Quelles sont les règles du temps partiel dans la fonction publique territoriale ?",
    "Qu'est-ce que la protection fonctionnelle ?",
    "Quelles sont les garanties en matière disciplinaire ?",
) + FPT100_QUESTIONS
# Keep the existing FPT100 order and add only exact, already-public Gemma fixtures.
QUESTIONS = tuple(dict.fromkeys((*QUESTIONS, *GEMMA_QUESTIONS)))
_PUBLIC_TYPES = {"CGFP_SNAPSHOT", "LEGIFRANCE_API", "LEGIFRANCE_LEGI"}
RANK_CACHE_MAX_ENTRIES = 128
RANK_CACHE_TTL_SECONDS = 900.0


class BenchmarkQueue(SolonQueue):
    max_timeout = EXPLICIT_SOLON_MAX_SECONDS

    def __init__(self):
        super().__init__()
        self.last_poll = float("-inf")
        self._public_rank_cache = OrderedDict()

    def cached_rank(self, query, passages):
        key = hashlib.sha256(json.dumps((query, passages), ensure_ascii=False).encode("utf-8")).digest()
        cached = self._public_rank_cache.get(key)
        if cached is not None:
            expires, ranking = cached
            if expires > time.monotonic():
                self._public_rank_cache.move_to_end(key)
                return key, ranking
            del self._public_rank_cache[key]
        return key, None

    def remember_rank(self, key, ranking):
        self._public_rank_cache[key] = (time.monotonic() + RANK_CACHE_TTL_SECONDS, ranking)
        self._public_rank_cache.move_to_end(key)
        while len(self._public_rank_cache) > RANK_CACHE_MAX_ENTRIES:
            self._public_rank_cache.popitem(last=False)

    def claim(self):
        self.last_poll = time.monotonic()
        return super().claim()

    def online(self):
        return time.monotonic() - self.last_poll <= 2.5


benchmark_queue = BenchmarkQueue()


def _canonical_passage(source, lookup):
    stored = stored_public_passage(source, is_verified_stored_normative_version)
    if stored is not None:
        return stored
    if not isinstance(source, dict) or source.get("source_type") not in _PUBLIC_TYPES:
        return None
    integrity = source.get("citation_integrity")
    if not isinstance(integrity, dict) or integrity.get("valid") is not True:
        return None
    ref = source.get("article")
    if not isinstance(ref, str):
        return None
    ref = re.sub(r"^Article\s+", "", ref.strip(), flags=re.I)
    ref = re.sub(r"[.\s]", "", ref).upper()
    if not re.fullmatch(r"[LDR]\d+(?:-\d+)*", ref):
        return None
    canonical = lookup(ref)
    if not isinstance(canonical, dict) or canonical.get("source_id") != "FR-CGFP-2026-10-31":
        return None
    text = canonical.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    public = " ".join(text.split())
    # Match the selected evidence against an independently loaded public snapshot.
    # Only the matching substring from the snapshot itself may leave Render.
    for key in ("analysis_excerpt", "excerpt", "text"):
        raw = source.get(key)
        if not isinstance(raw, str):
            continue
        candidate = " ".join(raw.strip().strip("…").split())
        if not candidate or (len(candidate) < 80 and candidate != public):
            continue
        index = public.find(candidate)
        if index >= 0:
            return public[index:index + min(len(candidate), 1200)]
    return None


async def rerank_public_benchmark(sources, *, question, enabled, founder, isolated, lookup,
                                  budget_seconds, queue=benchmark_queue, diagnostics=None, automatic=False,
                                  personal_question=False):
    started = time.monotonic()
    def report(reason, candidates=0):
        elapsed_ms = round((time.monotonic() - started) * 1000)
        emit(reason, candidates=candidates, elapsed_ms=elapsed_ms)
        if diagnostics is not None:
            diagnostics.update(status=reason.value, candidates=candidates, elapsed_ms=elapsed_ms)
    reason = gate(enabled=enabled, founder=founder, isolated=isolated,
                  budget_seconds=budget_seconds, allowed_question=True, online=True,
                  max_timeout=queue.max_timeout)
    if reason is not None:
        report(reason)
        return sources
    # Only the explicitly authorized personal path uses the raw current turn.
    # Public automatic requests retain their vocabulary projection.
    if personal_question and automatic and founder and isinstance(question, str) and 1 <= len(question.strip()) <= 500:
        canonical_question = question
    elif personal_question:
        canonical_question = None
    else:
        canonical_question = project_query(question) if automatic else next((q for q in QUESTIONS if question == q), None)
    if canonical_question is None:
        report(Reason.QUESTION_NOT_ALLOWED)
        return sources
    if not automatic and not queue.online():
        report(Reason.WORKER_OFFLINE)
        return sources
    try:
        indices, passages = [], []
        for i, source in enumerate(sources):
            passage = _canonical_passage(source, lookup)
            if passage is not None:
                indices.append(i)
                passages.append(passage)
            if len(indices) == 8:
                break
        if len(indices) < 2:
            report(Reason.INSUFFICIENT_CANDIDATES, len(indices))
            return sources
        public_passages = tuple(passages)
        key, ranking = queue.cached_rank(canonical_question, public_passages) if automatic and not personal_question else (None, None)
        cache_hit = ranking is not None
        if not cache_hit:
            if not queue.online():
                report(Reason.WORKER_OFFLINE, len(indices))
                return sources
            ranking = await queue.rank(canonical_question, public_passages, budget_seconds)
        result = preserve_evidence_order(sources, tuple(indices), ranking)
        if automatic and not personal_question and not cache_hit and result is not sources:
            queue.remember_rank(key, ranking)
        report(Reason.RANKING_UNAVAILABLE if result is sources else Reason.RANKING_ACCEPTED, len(indices))
        if diagnostics is not None:
            diagnostics["cache_hit"] = cache_hit
            diagnostics["order_changed"] = any(a is not b for a, b in zip(sources, result))
        return result
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        report(Reason.ADAPTER_ERROR)
        return sources


def build_benchmark_router(token, *, queue=benchmark_queue):
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid benchmark token")
    router = APIRouter(prefix="/api/v1/internal/solon-rag-benchmark", include_in_schema=False)

    def authorize(request):
        values = request.headers.getlist("authorization")
        if len(values) != 1 or not hmac.compare_digest(
            values[0].encode("utf-8"), ("Bearer " + token).encode("ascii")
        ):
            raise HTTPException(401, "Unauthorized")

    @router.get("/claim")
    async def claim(request: Request, response: Response):
        authorize(request)
        response.headers["Cache-Control"] = "no-store"
        job = queue.claim()
        return {"job": None if job is None else {
            "id": job.id, "query": job.query, "passages": job.passages,
        }}

    @router.post("/complete")
    async def complete(request: Request):
        authorize(request)
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 4096:
                raise HTTPException(413, "Payload too large")
            body.extend(part)
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or set(data) != {"id", "ranking"}:
                raise ValueError()
            if not isinstance(data["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", data["id"]):
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400, "Invalid result") from None
        if not queue.complete(data["id"], data["ranking"]):
            raise HTTPException(409, "No valid active job")
        return {"accepted": True}

    return router


async def apply_experimental_ranking(
    candidate_sources, *, enabled, solon_benchmark_mode, founder_cross_encoder_access,
    request, history, current_period_provided, contextual_question, current_question,
    additional_local_sources, personal_sources, private_bip_cards, personal_phone_models,
    is_followup, lookup, pipeline_started_at, pipeline_work_limit, generation_timeout,
    entailment_timeout, solon_metrics, request_id, logger,
):
    """Apply the legacy benchmark only; legal admission remains the caller's responsibility."""
    if not (enabled
        and (founder_cross_encoder_access or solon_benchmark_mode == "AUTO")
        and solon_benchmark_mode in ("ON", "COMBINED", "AUTO")):
        return candidate_sources
    from .solon_budget import benchmark_budget
    from .solon_public_evidence import isolation_failures
    failures = isolation_failures(
        national=request.employer == "NATIONAL",
        fpt=request.public_service == "FPT",
        no_history=not history,
        no_facts_period=not current_period_provided,
        same_question=contextual_question == current_question,
        no_collectivity=not request.collectivity_id,
        no_document_ids=not request.local_document_ids,
        no_transfer=not request.confirm_local_document_ai_transfer,
        no_additional_sources=not additional_local_sources,
        no_personal_sources=not personal_sources and not private_bip_cards,
    )
    # Personal mode exports only the authorized current question.
    # All passages are still independently validated public evidence.
    isolated = request.public_service == "FPT" if solon_benchmark_mode == "AUTO" else not failures
    if failures and solon_benchmark_mode != "AUTO":
        logger.warning(
            "JURIS_SOLON_ISOLATION request_id=%s blocked=%s",
            request_id, ",".join(failures),
        )
    # Experimental ranking has its own cap; preserve generation,
    # entailment and finalization reserves under the extended deadline.
    cap = EXPLICIT_SOLON_MAX_SECONDS
    original_ai_sources = candidate_sources
    ranked_sources = await rerank_public_benchmark(
        candidate_sources,
        question=request.question if personal_phone_models and not is_followup else (
            contextual_question if solon_benchmark_mode == "AUTO" else current_question),
        enabled=True,
        founder=founder_cross_encoder_access or solon_benchmark_mode == "AUTO",
        isolated=isolated,
        lookup=lookup,
        automatic=solon_benchmark_mode == "AUTO",
        **({"personal_question": True} if personal_phone_models and not is_followup else {}),
        budget_seconds=benchmark_budget(
            elapsed=time.perf_counter() - pipeline_started_at,
            work_limit=pipeline_work_limit,
            generation=generation_timeout,
            entailment=entailment_timeout,
            cap=cap,
        ),
        diagnostics=solon_metrics,
    )
    logger.warning("JURIS_SOLON_RESULT request_id=%s applied=%s status=%s",
                   request_id, ranked_sources is not original_ai_sources,
                   (solon_metrics or {}).get("status", "UNKNOWN"))
    return ranked_sources
