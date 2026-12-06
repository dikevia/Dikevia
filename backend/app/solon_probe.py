"""One-shot synthetic handset connectivity probe; never a user-data broker."""
import hmac
import json
import math
import re

from fastapi import APIRouter, HTTPException, Request

_FIXTURE = {
    "query": "Comment obtenir la NBI ?",
    "passages": [
        "Conditions d'attribution de la nouvelle bonification indiciaire.",
        "Congés annuels des agents territoriaux.",
        "Procédure disciplinaire des fonctionnaires.",
    ],
}
_MAX_BODY = 4096


def build_solon_probe_router(token: str) -> APIRouter:
    """A distinct token is required; no routes are mounted unless opted in."""
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid Solon probe token")
    router = APIRouter(prefix="/api/v1/internal/solon-probe", include_in_schema=False)

    def authorize(request: Request):
        values = request.headers.getlist("authorization")
        if len(values) != 1 or not hmac.compare_digest(
            values[0].encode("utf-8"), ("Bearer " + token).encode("ascii")
        ):
            raise HTTPException(401, "Unauthorized")

    @router.get("/fixture")
    async def fixture(request: Request):
        authorize(request)
        return _FIXTURE

    @router.post("/result")
    async def result(request: Request):
        authorize(request)
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > _MAX_BODY:
                raise HTTPException(413, "Payload too large")
            body.extend(part)
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict) or set(payload) != {"ranking"}:
                raise ValueError()
            rows = payload["ranking"]
            if not isinstance(rows, list) or len(rows) != len(_FIXTURE["passages"]):
                raise ValueError()
            seen = set()
            previous = math.inf
            for row in rows:
                if not isinstance(row, dict) or set(row) != {"index", "score"}:
                    raise ValueError()
                i, score = row["index"], row["score"]
                if type(i) is not int or not 0 <= i < len(rows) or i in seen:
                    raise ValueError()
                if type(score) not in (int, float) or not -1.00001 <= score <= 1.00001 or score > previous:
                    raise ValueError()
                seen.add(i)
                previous = score
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400, "Invalid ranking") from None
        return {"received": True, "expected_top1": rows[0]["index"] == 0,
                "scope": "SYNTHETIC_PROBE_ONLY"}

    return router
