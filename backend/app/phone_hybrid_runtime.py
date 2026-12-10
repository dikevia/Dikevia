"""Transitional loopback API bridge for the standard Android founder beta.

The current cloud API still performs legal orchestration. This bridge gives
the APK a stable local entry point without copying provider/database secrets.
No generic proxy, credential persistence, redirects or automatic retries.
"""
import asyncio
import re
from datetime import date
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .dossier_export import ODT_MIME
from .phone_documentary_gateway import ORIGIN, _header_token

ID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
ROUTES = tuple((method, re.compile(pattern)) for method, pattern in (
    ("GET", r"/api/v1/(?:account/identity|organizations|billing/subscription|chat/conversations)"),
    ("GET", rf"/api/v1/chat/conversations/{ID}/messages"),
    ("GET", rf"/api/v1/chat/conversations/{ID}/dossier(?:/pdf|/odt)?"),
    ("POST", rf"/api/v1/chat/conversations/{ID}/dossier(?:/refresh)?"),
    ("PUT", rf"/api/v1/chat/conversations/{ID}/dossier"),
    ("GET", r"/api/v1/legal/(?:knowledge/search|jurisprudence/administrative/search)"),
    ("DELETE", rf"/api/v1/chat/conversations/{ID}"),
    ("POST", r"/api/v1/chat/ask"),
    ("GET", r"/api/v1/instances/sessions"),
    ("POST", r"/api/v1/instances/sessions"),
    ("PUT", rf"/api/v1/instances/sessions/{ID}"),
    ("POST", r"/api/v1/instances/(?:CST|CAP|CCP|F3SCT|cst|cap|ccp|f3sct|fs|FS)/prepare"),
    ("POST", r"/api/v1/personal-documents(?:/import-zip)?"),
))
MAX_JSON = 256 * 1024
MAX_UPLOAD = 32 * 1024 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
MAX_PDF = 10 * 1024 * 1024
DOSSIER_PATH = re.compile(rf"/api/v1/chat/conversations/{ID}/dossier")
LIBRARY_PATHS = {"/api/v1/legal/knowledge/search", "/api/v1/legal/jurisprudence/administrative/search"}


def allowed(method, path):
    return any(method == m and pattern.fullmatch(path) for m, pattern in ROUTES)


def auth_headers(request):
    headers = {}
    for name in ("authorization", "x-oidc-id-token"):
        values = request.headers.getlist(name)
        if len(values) != 1:
            raise HTTPException(401, "Session Auth0 requise.")
        value = values[0]
        if name == "authorization":
            if not value.startswith("Bearer "):
                raise HTTPException(401, "Session Auth0 requise.")
            token = value[7:]
        else:
            token = value
        try:
            _header_token(token)
        except ValueError:
            raise HTTPException(401, "Session Auth0 invalide.") from None
        headers[name] = value
    org = request.headers.getlist("x-organization-id")
    if len(org) > 1:
        raise HTTPException(400, "Organisation invalide.")
    if org:
        try:
            headers["x-organization-id"] = str(UUID(org[0]))
        except ValueError:
            raise HTTPException(400, "Organisation invalide.") from None
    headers.update({"accept": "application/json", "cache-control": "no-store"})
    return headers


def checked_query(request, path):
    items = list(request.query_params.multi_items())
    if path in LIBRARY_PATHS:
        values = dict(items)
        keys = {"q", "effective_date"}
        if path == "/api/v1/legal/knowledge/search":
            keys.add("limit")
        query = values.get("q", "")
        if (len(items) != len(values) or set(values) - keys
                or not 2 <= len(query.strip()) <= 500 or len(query) > 500):
            raise HTTPException(400, "Paramètres de recherche non autorisés.")
        if "effective_date" in values:
            try:
                value = values["effective_date"]
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                    raise ValueError
                date.fromisoformat(value)
            except ValueError:
                raise HTTPException(400, "Date de recherche invalide.") from None
        if "limit" in values and values["limit"] != "12":
            raise HTTPException(400, "Limite de recherche non autorisée.")
        return items
    if not items:
        return None
    if (path == "/api/v1/instances/sessions" and request.method == "GET"
            and len(items) == 1 and items[0][0] == "limit"
            and items[0][1].isascii() and items[0][1].isdigit()
            and len(items[0][1]) <= 2 and 1 <= int(items[0][1]) <= 50):
        return items
    raise HTTPException(400, "Paramètres non autorisés.")


async def forward(request, path, client):
    if not allowed(request.method, path):
        raise HTTPException(404)
    if request.scope.get("raw_path", b"") != path.encode("ascii"):
        raise HTTPException(400, "Chemin non autorisé.")
    headers = auth_headers(request)
    params = checked_query(request, path)
    upload = path.startswith("/api/v1/personal-documents")
    pdf = request.method == "GET" and path.endswith("/dossier/pdf")
    odt = request.method == "GET" and path.endswith("/dossier/odt")
    if pdf or odt:
        headers["accept"] = "application/pdf" if pdf else ODT_MIME
    empty_creation = request.method == "POST" and DOSSIER_PATH.fullmatch(path) is not None
    limit = MAX_UPLOAD if upload else MAX_JSON
    content = None
    if request.method in ("POST", "PUT"):
        ctype = request.headers.get("content-type", "")
        if upload:
            if not re.fullmatch(r"multipart/form-data; boundary=[A-Za-z0-9_-]{1,100}", ctype):
                raise HTTPException(415, "Format de fichier non pris en charge.")
        elif not (empty_creation and not ctype) and ctype.split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "JSON requis.")
        if ctype:
            headers["content-type"] = ctype
        length = request.headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdigit() or len(length) > 10:
                raise HTTPException(400, "Longueur invalide.")
            if int(length) > limit:
                raise HTTPException(413, "Corps trop volumineux.")
        async def bounded_stream():
            total = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > limit:
                    raise HTTPException(413, "Corps trop volumineux.")
                if chunk:
                    yield chunk
        if upload:
            # Multipart is streamed, not loaded as a complete ZIP in RAM.
            content = bounded_stream()
        else:
            data = bytearray()
            async for chunk in bounded_stream():
                data.extend(chunk)
            if empty_creation and data:
                raise HTTPException(400, "La constitution du dossier ne prend pas de corps.")
            content = bytes(data) if not empty_creation else None
    # No automatic retry: POST may already have reached the upstream service.
    try:
        async with asyncio.timeout(110 if upload else 68):
            async with client.stream(request.method, path, params=params,
                                     headers=headers, content=content) as upstream:
                if 300 <= upstream.status_code < 400:
                    raise HTTPException(502, "Redirection distante refusée.")
                if upstream.status_code == 204:
                    return Response(status_code=204, headers={"Cache-Control": "no-store"})
                content_type = upstream.headers.get("content-type", "").split(";")[0].strip().lower()
                expected_type = headers["accept"] if 200 <= upstream.status_code < 300 else "application/json"
                if content_type != expected_type:
                    raise HTTPException(502, "Format de réponse distante invalide.")
                body = bytearray()
                async for chunk in upstream.aiter_bytes(chunk_size=16384):
                    if len(body) + len(chunk) > (MAX_PDF if expected_type == "application/pdf" else MAX_RESPONSE):
                        raise HTTPException(502, "Réponse distante trop volumineuse.")
                    body.extend(chunk)
                if expected_type == "application/pdf" and not body.startswith(b"%PDF-"):
                    raise HTTPException(502, "PDF distant invalide.")
                if expected_type == ODT_MIME and not body.startswith(b"PK\x03\x04"):
                    raise HTTPException(502, "Document modifiable distant invalide.")
                result_headers = {"Cache-Control": "no-store"}
                retry = upstream.headers.get("retry-after", "")
                if retry.isascii() and retry.isdigit() and len(retry) <= 6:
                    result_headers["Retry-After"] = retry
                return Response(bytes(body), status_code=upstream.status_code,
                                media_type=expected_type, headers=result_headers)
    except (httpx.HTTPError, TimeoutError):
        raise HTTPException(503, "Passerelle documentaire distante indisponible.") from None


def create_app(transport=None):
    app = FastAPI(title="Dikévia — passerelle locale transitoire",
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @app.get("/health")
    @app.get("/ready")
    async def health():
        return {"status": "LOCAL_BRIDGE_READY", "orchestrator": "RENDER",
                "local_models": "NOT_CONNECTED", "remote_readiness": "NOT_CHECKED"}

    @app.api_route("/api/v1/{tail:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def api(tail: str, request: Request):
        # Per-request session prevents sharing upstream cookies or auth state.
        async with httpx.AsyncClient(
            base_url=ORIGIN, timeout=httpx.Timeout(65, connect=8),
            follow_redirects=False, trust_env=False, transport=transport,
        ) as client:
            return await forward(request, "/api/v1/" + tail, client)

    return app


app = create_app()
