"""Synthetic transport only. No chat, corpus or tenant access."""
import hmac
import json
import re
import time

from fastapi import APIRouter, HTTPException, Request

from .solon_queue import SolonQueue

_QUERY = "Comment obtenir la NBI ?"
_PASSAGES = (
    "Congés annuels des agents territoriaux.",
    "Conditions d'attribution de la nouvelle bonification indiciaire.",
    "Procédure disciplinaire des fonctionnaires.",
)


def build_queue_probe_router(token: str, *, timeout: float = 3.0) -> APIRouter:
    if not re.fullmatch(r"[a-f0-9]{64}", token) or not 0 < timeout <= 3:
        raise ValueError("Invalid queue probe configuration")
    queue = SolonQueue()
    router = APIRouter(prefix="/api/v1/internal/solon-queue-probe", include_in_schema=False)

    def authorize(request: Request):
        values = request.headers.getlist("authorization")
        if len(values) != 1 or not hmac.compare_digest(
            values[0].encode("utf-8"), ("Bearer " + token).encode("ascii")
        ):
            raise HTTPException(401, "Unauthorized")

    @router.post("/run")
    async def run(request: Request):
        authorize(request)
        # Never accept a caller-supplied query or passages.
        async for part in request.stream():
            if part:
                raise HTTPException(400, "No request body accepted")
        started = time.monotonic()
        ranking = await queue.rank(_QUERY, _PASSAGES, timeout)
        return {"scope": "SYNTHETIC_QUEUE_ONLY", "worker_used": ranking is not None,
                "expected_top1": ranking[0] == 1 if ranking else None,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "fallback": ranking is None}

    @router.get("/claim")
    async def claim(request: Request):
        authorize(request)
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
