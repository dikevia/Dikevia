"""Bounded founder-only phone planning transport; results are search leads, not evidence."""
import asyncio
import hmac
import json
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response

from .ai_provider import LegalResearchPlan
from .ai_privacy import redact_direct_identifiers
from .legal_search_plan import unique_research_queries

MAX_SECONDS = 24.0


def parse_queries(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 3:
        return None
    if any(not isinstance(q, str) or not 8 <= len(q.strip()) <= 180
           or any(ord(c) < 32 for c in q) for q in value):
        return None
    return unique_research_queries([redact_direct_identifiers(q) for q in value]) or None


class PlannerQueue:
    def __init__(self):
        self.last_poll = float("-inf")
        self.ready = True
        self.job = self.future = None
        self.leased = False

    def availability(self):
        if time.monotonic() - self.last_poll > 2.5:
            return "WORKER_OFFLINE"
        return "READY" if self.ready else "WORKER_NOT_READY"

    def online(self):
        return self.availability() == "READY"

    async def plan(self, question, timeout):
        if (not self.online() or self.job is not None or not 1 <= timeout <= MAX_SECONDS
                or not isinstance(question, str) or not 1 <= len(question.strip()) <= 500):
            return None
        self.job = {"id": secrets.token_hex(16), "question": question}
        self.future = asyncio.get_running_loop().create_future()
        self.leased = False
        try:
            queries = await asyncio.wait_for(self.future, timeout)
            return LegalResearchPlan(queries=queries, legal_issues=[]) if queries else None
        except asyncio.TimeoutError:
            return None
        finally:
            self.job = self.future = None
            self.leased = False

    def claim(self, *, ready=True):
        self.last_poll = time.monotonic()
        self.ready = ready
        if not ready:
            return None
        if self.job is None or self.leased or self.future.done():
            return None
        self.leased = True
        return dict(self.job)

    def complete(self, job_id, queries):
        if self.job is None or not self.leased or self.future.done() or self.job["id"] != job_id:
            return False
        parsed = parse_queries(queries)
        self.future.set_result(parsed)
        return parsed is not None


queue = PlannerQueue()


def build_router(token, *, worker=queue):
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid handset worker token")
    router = APIRouter(prefix="/api/v1/internal/qwen-planner", include_in_schema=False)

    def auth(request):
        headers = request.headers.getlist("authorization")
        if len(headers) != 1 or not hmac.compare_digest(
            headers[0].encode(), ("Bearer " + token).encode()
        ):
            raise HTTPException(401, "Unauthorized")

    @router.get("/claim")
    async def claim(request: Request, response: Response, ready: bool = True):
        auth(request)
        response.headers["Cache-Control"] = "no-store"
        return {"job": worker.claim(ready=ready)}

    @router.post("/complete")
    async def complete(request: Request):
        auth(request)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 4096:
                raise HTTPException(413, "Payload too large")
            raw.extend(part)
        try:
            data = json.loads(raw)
            if (not isinstance(data, dict) or set(data) != {"id", "queries"}
                    or not isinstance(data["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", data["id"])):
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400, "Invalid result") from None
        if not worker.complete(data["id"], data["queries"]):
            raise HTTPException(409, "No active valid plan")
        return {"accepted": True}

    return router
