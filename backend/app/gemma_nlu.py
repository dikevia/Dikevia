"""Bounded Gemma routing; personal text only on explicitly authorized founder path."""
import asyncio
import hmac
import json
import re
import secrets
import time
from collections import OrderedDict

from .public_model_query import project_terms, public_query_from_terms

from fastapi import APIRouter, HTTPException, Request, Response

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
MAX_PLAN_LABELS = 3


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


# Map the worker's broad labels to the server's more granular legal topics.
# An automatic hint must be supported by words actually present in the
# question's public projection; generic labels are not legal conclusions.
_AUTOMATIC_TERMS = {
    "WORKING_TIME": "temps de travail|temps partiel|temps partiel therapeutique|temps non complet|heures supplementaires|heures sup|ihts|astreinte|annualisation|repos compensateur|travail de nuit|travail le dimanche",
    "DISCIPLINE": "sanction|discipline|conseil de discipline|avertissement|blame|revocation|exclusion temporaire|dossier individuel|rapport hierarchique",
    "UNION_RIGHTS": "syndicat|droit syndical|cst|cap|ccp|formation specialisee|credit d heures|decharge syndicale|autorisation speciale d absence|asa|greve",
    "HARASSMENT_AND_PROTECTION": "harcelement|agression|protection fonctionnelle|discrimination",
    "REMUNERATION": "remuneration|traitement indiciaire|regime indemnitaire|rifseep|ifse|nbi|qpv|prime|indemnite",
    "LEAVE": "conges annuels|conge annuel|conge parental|conge maternite|conge paternite|compte epargne temps|cet|autorisation speciale d absence",
    "CAREER": "avancement|promotion interne|entretien professionnel|mobilite|mutation|detachement|disponibilite",
    "EMPLOYMENT": "recrutement|fin de contrat|renouvellement|non renouvellement|periode d essai|titularisation|licenciement|insuffisance professionnelle|radiation des cadres|demission|cdd|cdi",
    "HEALTH_AND_SAFETY": "accident de service|maladie professionnelle|citis|conge maladie|clm|cld|cmo|inaptitude|reclassement|handicap|rqth|amenagement du poste|medecine preventive|droit de retrait|charge de travail|sous effectif|risques professionnels|risques psychosociaux|sante et securite|temps partiel therapeutique",
    "RETIREMENT": "retraite|pension",
    "TRAINING": "formation professionnelle|cpf|droit a la formation",
    "TELEWORK": "teletravail",
    "ETHICS": "deontologie|cumul d activites|obligation de reserve|secret professionnel|lanceur d alerte",
    "RECOURSE": "recours|contestation|delai|prescription|preuve|motivation|procedure|jurisprudence",
}
_AUTOMATIC_TOPICS = {
    "DISCIPLINE": {"DISCIPLINE", "REPORT_HIERARCHICAL_CONTESTATION"},
    "CAREER": {"CAREER_AND_PROMOTION", "AVAILABILITY"},
    "EMPLOYMENT": {"CONTRACTUAL_EMPLOYMENT", "TERMINATION_OF_TITULAR"},
    "HEALTH_AND_SAFETY": {"SICK_LEAVE_AND_SERVICE_INJURY", "STAFFING_AND_WORK_CONDITIONS", "WORKPLACE_INCIDENT_AND_AGENT_PROTECTION", "DISABILITY_WORKPLACE_ADJUSTMENT"},
    "HARASSMENT_AND_PROTECTION": {"HARASSMENT_AND_PROTECTION", "WORKPLACE_INCIDENT_AND_AGENT_PROTECTION"},
    "TRAINING": {"PROFESSIONAL_TRAINING"},
}
_AUTOMATIC_FACETS = frozenset({"recours", "contestation", "delai", "prescription", "preuve", "motivation", "procedure", "eligibilite", "conditions", "refus", "calcul"})
_AUTOMATIC_STATUS = frozenset({"fonctionnaire", "stagiaire", "contractuel", "cdd", "cdi"})


def automatic_advisory_query(context, label, question):
    """Build a narrow optional search axis, not a generic label expansion."""
    if context.get("explicit_self_versant_mismatch") or label not in _AUTOMATIC_TERMS:
        return None
    topics = set(context.get("topics") or ())
    primary = context.get("topic")
    if primary and primary != "UNCLASSIFIED":
        topics.add(primary)
    compatible = _AUTOMATIC_TOPICS.get(label, {label})
    # A procedural facet may complement an established substantive topic.
    if topics and not (topics & compatible) and label != "RECOURSE":
        return None
    terms = project_terms(question)
    anchors = frozenset(_AUTOMATIC_TERMS[label].split("|"))
    if not any(term in anchors for term in terms):
        return None
    selected = tuple(term for term in terms if term in anchors or term in _AUTOMATIC_FACETS or term in _AUTOMATIC_STATUS)
    # Keep the more specific vocabulary and never introduce an unrelated legal
    # mechanism (e.g. IHTS into an ordinary part-time question).
    return public_query_from_terms(selected)


def valid_plan_labels(labels):
    return (
        isinstance(labels, (list, tuple))
        and 1 <= len(labels) <= MAX_PLAN_LABELS
        and all(isinstance(label, str) and label in LABELS for label in labels)
        and len(set(labels)) == len(labels)
        and ("UNCLASSIFIED" not in labels or len(labels) == 1)
    )


def automatic_advisory_queries(context, labels, question):
    """Treat model-selected themes as optional, independently grounded queries."""
    if not valid_plan_labels(labels):
        return ()
    result = []
    for label in labels:
        hint = automatic_advisory_query(context, label, question)
        if hint and hint not in result:
            result.append(hint)
    return tuple(result)


class GemmaQueue:
    def __init__(self):
        self.job = None
        self.future = None
        self.leased = False
        self.last_poll = float("-inf")
        self.last_v2_poll = float("-inf")
        self.last_plan_poll = float("-inf")
        self.last_personal_poll = float("-inf")
        self._public_cache = OrderedDict()
        self.ready = True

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

    async def plan_public_query(self, question, timeout):
        terms = project_terms(question)
        public_query_from_terms(terms)
        # Keep the older dynamic classifier usable until the handset is updated.
        if time.monotonic() - self.last_plan_poll > 2.5:
            status, label = await self.classify_public_query(question, timeout)
            return status, (label,) if label is not None else ()
        key = ("__plan__", *terms)
        cached = self._public_cache.get(key)
        if cached is not None:
            expires, labels = cached
            if expires > time.monotonic():
                self._public_cache.move_to_end(key)
                return "PLAN_CACHE_HIT", labels
            del self._public_cache[key]
        status, labels = await self._classify({"terms": list(terms), "plan": True}, timeout)
        if status == "PLANNED" and valid_plan_labels(labels):
            self._public_cache[key] = (time.monotonic() + CACHE_TTL_SECONDS, labels)
            self._public_cache.move_to_end(key)
            while len(self._public_cache) > CACHE_MAX_ENTRIES:
                self._public_cache.popitem(last=False)
        return status, labels or ()

    async def plan_personal_query(self, question, timeout):
        """Full current-turn question, no cache; only the authenticated personal path calls this."""
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
            return "QUESTION_NOT_ALLOWED", ()
        status, labels = await self._classify({"question": question, "plan": True}, timeout)
        return status, labels or ()

    async def _classify(self, payload, timeout):
        if not 0 < timeout <= MAX_SECONDS:
            return "NO_BUDGET", None
        last_poll = (
            self.last_personal_poll if "question" in payload else
            self.last_plan_poll if payload.get("plan") else
            self.last_v2_poll if "terms" in payload else self.last_poll
        )
        if time.monotonic() - last_poll > 2.5:
            return "WORKER_OFFLINE", None
        if not self.ready:
            return "WORKER_NOT_READY", None
        if self.job is not None:
            return "BUSY", None
        self.job = {"id": secrets.token_hex(16), **payload}
        self.future = asyncio.get_running_loop().create_future()
        self.leased = False
        try:
            label = await asyncio.wait_for(self.future, timeout)
            success = "PLANNED" if payload.get("plan") else "CLASSIFIED"
            return (success, label) if label else ("INVALID_RESULT", None)
        except asyncio.TimeoutError:
            return "TIMEOUT", None
        finally:
            self.job, self.future, self.leased = None, None, False

    def claim(self, protocol=1, plan=False, *, ready=True):
        self.last_poll = time.monotonic()
        self.ready = ready
        if protocol in (2, 3):
            self.last_v2_poll = self.last_poll
            if plan:
                self.last_plan_poll = self.last_poll
            if protocol == 3 and plan:
                self.last_personal_poll = self.last_poll
        if not ready or self.job is None or self.leased or self.future.done():
            return None
        if "question" in self.job and protocol != 3:
            return None
        if "terms" in self.job and protocol not in (2, 3):
            return None
        if self.job.get("plan") and not plan:
            return None
        self.leased = True
        return dict(self.job)

    def complete(self, job_id, label):
        if self.job is None or not self.leased or self.future.done() or self.job["id"] != job_id:
            return False
        if self.job.get("plan"):
            if not valid_plan_labels(label):
                self.future.set_result(None)
                return False
            label = tuple(label)
        elif not isinstance(label, str) or label not in LABELS:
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
    async def claim(request: Request, response: Response, protocol: int = 1, plan: bool = False, ready: bool = True):
        authorize(request)
        response.headers["Cache-Control"] = "no-store"
        return {"job": queue.claim(protocol, plan=plan, ready=ready)}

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
            if not isinstance(data, dict) or set(data) not in ({"id", "label"}, {"id", "labels"}):
                raise ValueError()
            if not isinstance(data["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", data["id"]):
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400, "Invalid result") from None
        if not queue.complete(data["id"], data.get("labels", data.get("label"))):
            raise HTTPException(409, "No valid active job")
        return {"accepted": True}

    return router


async def request_research_advice(
    *, request, solon_benchmark_mode, enabled, founder_cross_encoder_access,
    history, allow_local_documents, additional_local_sources, personal_user_id,
    contextual_question, current_question, personal_phone_models, is_followup,
    legal_context, optional_ai_budget, solon_metrics, request_id, logger, short_budget,
):
    """Experimental hint only; never a source or a mandatory research axis."""
    gemma_hint = None
    # Public automatic requests retain vocabulary projection. The personal
    # path uses the raw current turn only; hints are not legal evidence.
    if (solon_benchmark_mode in ("GEMMA", "COMBINED", "AUTO") and enabled
            and (founder_cross_encoder_access or solon_benchmark_mode == "AUTO")):
        from .solon_explicit import public_scope_allowed
        started = time.perf_counter()
        status, label = "NOT_ISOLATED", None
        if (solon_benchmark_mode == "AUTO" or
                (public_scope_allowed(request) and request.employer == "NATIONAL"
                 and not history and not allow_local_documents and not additional_local_sources
                 and personal_user_id is None and contextual_question == current_question)):
            try:
                if solon_benchmark_mode == "AUTO":
                    if personal_phone_models and not is_followup:
                        status, labels = await gemma_queue.plan_personal_query(
                            request.question, optional_ai_budget(MAX_SECONDS))
                        if status == "WORKER_OFFLINE":
                            # Compatible with the previous phone worker.
                            status, labels = await gemma_queue.plan_public_query(
                                contextual_question, optional_ai_budget(MAX_SECONDS))
                            gemma_hint = automatic_advisory_queries(
                                legal_context, labels, contextual_question)
                        else:
                            gemma_hint = tuple(HINTS[x] for x in labels if x in HINTS)
                            if solon_metrics is not None:
                                solon_metrics["gemma_input"] = "PERSONAL_CURRENT_TURN"
                    else:
                        status, labels = await gemma_queue.plan_public_query(
                            contextual_question, optional_ai_budget(
                                min(MAX_SECONDS, 3.0) if short_budget() else MAX_SECONDS))
                        gemma_hint = automatic_advisory_queries(
                            legal_context, labels, contextual_question)
                    label = "|".join(labels) if labels else None
                else:
                    status, label = await gemma_queue.classify(current_question, optional_ai_budget(MAX_SECONDS))
                    if label is not None:
                        gemma_hint = advisory_query(legal_context, label)
            except (OSError, ValueError, TypeError, RuntimeError):
                status, label, gemma_hint = "ADAPTER_ERROR", None, None
        if solon_metrics is not None:
            solon_metrics["gemma_status"] = status
        logger.warning(
            "JURIS_GEMMA_NLU request_id=%s status=%s baseline=%s model=%s hint_available=%s elapsed_ms=%d",
            request_id, status, legal_context.get("topic"), label or "NONE", bool(gemma_hint),
            round((time.perf_counter() - started) * 1000),
        )
    return gemma_hint

