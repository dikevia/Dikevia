"""Opt-in founder-only Qwen observation transport. Single process, no persistence."""
import asyncio
import hmac
import json
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response

from .qwen_evidence import build_packet, validate_candidate

MAX_SECONDS = 28.0


class QwenQueue:
    def __init__(self):
        self.last_poll = float("-inf")
        self.job = self.future = None
        self.leased = False

    def online(self):
        return time.monotonic() - self.last_poll <= 2.5

    async def submit(self, question, packet, timeout):
        if not self.online() or self.job is not None or not 1 <= timeout <= MAX_SECONDS:
            return None
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
            return None
        self.job = {"id": secrets.token_hex(16), "question": question,
                    "passages": packet.wire()}
        self.future = asyncio.get_running_loop().create_future()
        self.leased = False
        try:
            return await asyncio.wait_for(self.future, timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self.job = self.future = None
            self.leased = False

    def claim(self):
        self.last_poll = time.monotonic()
        if self.job is None or self.leased or self.future.done():
            return None
        self.leased = True
        return dict(self.job)

    def complete(self, job_id, candidate):
        if (self.job is None or not self.leased or self.future.done()
                or self.job["id"] != job_id):
            return False
        if (not isinstance(candidate, dict) or set(candidate) != {"reponse", "preuve", "axe"}
                or any(not isinstance(value, str) for value in candidate.values())
                or len(candidate["reponse"]) > 500 or len(candidate["preuve"]) > 4
                or len(candidate["axe"]) > 4):
            self.future.set_result(None)
            return False
        self.future.set_result(candidate)
        return True


queue = QwenQueue()


async def observe(*, question, sources, axes, facts_period, enabled, authorized,
                  budget_seconds, worker=queue):
    """Observe only; never modify the original sources or answer."""
    if not enabled or not authorized:
        return "DISABLED"
    if budget_seconds < 1:
        return "NO_BUDGET"
    if not worker.online():
        return "WORKER_OFFLINE"
    try:
        packet = build_packet(sources, axes)
        if not packet.evidence:
            return "NO_ELIGIBLE_PUBLIC_EVIDENCE"
        output = await worker.submit(question, packet, min(budget_seconds, MAX_SECONDS))
        if output is None:
            return "UNAVAILABLE_OR_TIMEOUT"
        result = validate_candidate(packet, output, facts_period=facts_period)
        return "CANDIDATE_ADMITTED_NOT_ENTAILED" if result["claims"] else "CANDIDATE_REJECTED"
    except (ValueError, KeyError, TypeError, RuntimeError, OSError):
        return "ADAPTER_ERROR"


def build_router(token, *, worker=queue):
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid Qwen worker token")
    router = APIRouter(prefix="/api/v1/internal/qwen-observation", include_in_schema=False)

    def authorize(request):
        headers = request.headers.getlist("authorization")
        if len(headers) != 1 or not hmac.compare_digest(
            headers[0].encode("utf-8"), ("Bearer " + token).encode("ascii")
        ):
            raise HTTPException(401, "Unauthorized")

    @router.get("/claim")
    async def claim(request: Request, response: Response):
        authorize(request)
        response.headers["Cache-Control"] = "no-store"
        return {"job": worker.claim()}

    @router.post("/complete")
    async def complete(request: Request):
        authorize(request)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 4096:
                raise HTTPException(413, "Payload too large")
            raw.extend(part)
        try:
            data = json.loads(raw)
            if (not isinstance(data, dict) or set(data) != {"id", "candidate"}
                    or not isinstance(data["id"], str)
                    or not re.fullmatch(r"[a-f0-9]{32}", data["id"])):
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400, "Invalid result") from None
        if not worker.complete(data["id"], data["candidate"]):
            raise HTTPException(409, "No active valid job")
        return {"accepted": True}

    return router
