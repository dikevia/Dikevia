"""Connecteur PISTE/Légifrance fondé sur les exemples officiels de la FAQ DILA.

Les secrets restent côté serveur. Les réponses non conformes au contrat attendu
sont refusées : aucune structure supposée n'est transformée en citation juridique.
"""
from __future__ import annotations

import asyncio
import re
import time
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin

import httpx
import json
import logging

from .config import settings

TOKEN_TTL_SAFETY_SECONDS = 60
PISTE_SEARCH_QUOTA_COOLDOWN_SECONDS = 60.0
ARTICLE_ID_RE = re.compile(r"^LEGIARTI\d{12}$")
_REGULATORY_ARTICLE_HEADING = re.compile(r"(?im)^[ \t]*Article[ \t]+\d+(?:-\d+)*[A-Z]*[ \t]*$")
_REGULATORY_NUMBER_REFERENCE = re.compile(
    r"\b(décret|decret|arrêté|arrete|loi|ordonnance)\s*(?:n[°ºo]?\s*)?(\d{2,4}-\d{1,4})\b",
    re.IGNORECASE,
)
_REGULATORY_KIND_TRANSLATION = str.maketrans("éê", "ee")
logger = logging.getLogger("dikevia.legifrance")

PISTE_OAUTH_ERROR_CODES = {
    "invalid_request", "invalid_client", "invalid_grant",
    "unauthorized_client", "unsupported_grant_type", "invalid_scope",
    "access_denied", "temporarily_unavailable",
}


def _safe_piste_oauth_error_code(response: httpx.Response) -> str | None:
    """Extract only documented OAuth error identifiers; never expose provider descriptions."""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    value = payload.get("error")
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized if normalized in PISTE_OAUTH_ERROR_CODES else None



def _loda_document_kind(nature: Any, title: str, number: str | None) -> str:
    """Classify LODA results from the API's nature field; unknown types stay unknown."""
    nature_text = str(nature or "").strip().upper()
    title_text = f"{title or ''} {number or ''}".casefold()
    if "DECRET" in nature_text:
        return "DECREE"
    if "ARRETE" in nature_text:
        return "ORDER"
    if nature_text.startswith("ORDONNANCE"):
        return "ORDONNANCE"
    if nature_text.startswith("LOI"):
        return "LAW"
    if nature_text.startswith("CODE"):
        return "CODE"
    if "CIRCULAIRE" in nature_text:
        return "CIRCULAR"
    if "décret" in title_text or "decret" in title_text:
        return "DECREE"
    if "arrêté" in title_text or "arrete" in title_text:
        return "ORDER"
    if "ordonnance" in title_text:
        return "ORDONNANCE"
    if re.search(r"\bloi\b", title_text):
        return "LAW"
    if re.search(r"\bcode\b", title_text):
        return "CODE"
    return "OTHER"


def _loda_version_status(value: Any) -> str:
    """Map only unambiguous Légifrance legal-state labels to a status."""
    import unicodedata

    raw = unicodedata.normalize("NFKD", str(value or "").upper())
    normalized = "".join(char for char in raw if not unicodedata.combining(char))
    normalized = re.sub(r"[^A-Z0-9]+", " ", normalized).strip()
    if not normalized:
        return "UNKNOWN"
    if "PARTIEL" in normalized:
        return "UNKNOWN"
    if re.search(r"\bABROG", normalized):
        return "REPEALED"
    if re.search(r"\b(?:PERIME|CADUC|ANNULE|ANNULEE)\b", normalized):
        return "NOT_IN_FORCE"
    if re.search(r"\b(?:NON|PLUS)\s+(?:EN\s+)?VIGUEUR\b", normalized):
        return "NOT_IN_FORCE"
    # Qualified or ambiguous labels remain unknown; dated retrieval is tracked separately.
    return "IN_FORCE" if normalized == "VIGUEUR" else "UNKNOWN"


def _search_retry_delay(response: httpx.Response) -> float:
    """Honor Retry-After (seconds or HTTP date); default to a short cooldown."""
    value = response.headers.get("Retry-After", "").strip()
    if value.isascii() and value.isdecimal() and len(value) <= 10:
        return max(1.0, float(value))
    if value:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(1.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return PISTE_SEARCH_QUOTA_COOLDOWN_SECONDS


class LegifranceUnavailable(RuntimeError):
    """PISTE non configuré, inaccessible ou réponse inexploitable."""


@dataclass
class _PublicConsultations:
    request_id: str = ""
    locks: dict[tuple, asyncio.Lock] = field(default_factory=dict)
    responses: dict[tuple, dict] = field(default_factory=dict)
    reused: int = 0
    searches: int = 0
    consultations: int = 0
    # Successful, bounded LODA text extraction cache, never shared across turns.
    loda_texts: dict[tuple, str] = field(default_factory=dict)
    loda_extractions: int = 0
    loda_text_reuses: int = 0
    quota_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    quota_checked_at: float = float('-inf')


class LegifranceConnector:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport
        self._pooled_client: httpx.AsyncClient | None = None
        self._token: str | None = None
        self._token_expires_at = 0.0
        # The orchestrator fans out independent legal research axes. Bound
        # upstream pressure and ensure concurrent requests share one OAuth refresh.
        self._token_refresh_lock = asyncio.Lock()
        self._request_semaphore = asyncio.Semaphore(4)
        # Search quotas may be exhausted while direct article consultations still work.
        self._search_quota_until = 0.0
        self._consultations: ContextVar[_PublicConsultations | None] = ContextVar(
            "piste_public_consultations", default=None,
        )

    @contextmanager
    def public_consultation_scope(self, request_id: str):
        current = self._consultations.get()
        # Nested official search passes in the same turn share successful
        # HTTP payloads. A different request always starts with empty state.
        if current is not None and current.request_id == request_id:
            yield
            return
        state = _PublicConsultations(request_id=request_id)
        token = self._consultations.set(state)
        try:
            yield
        finally:
            self._consultations.reset(token)
            logger.info(
                "JURIS_PISTE_CONSULTATIONS request_id=%s unique=%d reused=%d "
                "http_searches=%d http_consultations=%d loda_extractions=%d loda_text_reuses=%d",
                request_id, len(state.locks), state.reused, state.searches, state.consultations,
                state.loda_extractions, state.loda_text_reuses,
            )

    async def _consult_public_document(self, path: str, **body) -> dict:
        state = self._consultations.get()
        if state is None:
            return await self._request("POST", path, json_body=body)
        # A document, its route and the requested version date define the call.
        # Different searches still validate and select their own excerpts.
        key = (self.environment, path, tuple(sorted(body.items())))
        if key not in state.locks:
            state.locks[key] = asyncio.Lock()
        async with state.locks[key]:
            if key in state.responses:
                state.reused += 1
                return state.responses[key]
            result = await self._request("POST", path, json_body=body)
            state.responses[key] = result
            return result

    def _verified_loda_text(self, detail: dict, identifier: str, stamp: int) -> tuple[bool, str]:
        """Reuse only an ID-bound successful extraction of the same HTTP response.

        Search-specific metadata, dates and passage selection are still checked
        independently by each caller. Never reuse errors or mismatching IDs.
        """
        state = self._consultations.get()
        cache = state is not None and settings.juris_corpus_crosscheck_enabled
        key = (self.environment, identifier, stamp, id(detail))
        if cache and key in state.loda_texts:
            state.loda_text_reuses += 1
            return True, state.loda_texts[key]
        id_matches = any(
            raw_id.split("_", 1)[0] == identifier
            for node in self._walk_dicts(detail)
            if (raw_id := self._first_value(node, ("id", "idTexte", "id_text", "textId")))
        )
        text = self._extract_text(detail)
        if state is not None:
            state.loda_extractions += 1
        # The HTTP cache holds the response alive throughout the turn. Limit
        # additional memory to eight bounded texts; do not truncate evidence.
        if (cache and id_matches and 80 <= len(text) <= 500000
                and len(state.loda_texts) < 8
                and state.responses.get((self.environment, "/consult/legiPart",
                                         (("date", stamp), ("textId", identifier)))) is detail):
            state.loda_texts[key] = text
        return id_matches, text

    @asynccontextmanager
    async def connection_pool(self):
        """Share HTTP connections within the application lifespan."""
        async with httpx.AsyncClient(
            timeout=settings.legifrance_timeout_seconds, transport=self.transport,
        ) as client:
            self._pooled_client = client
            try:
                yield
            finally:
                self._pooled_client = None

    @asynccontextmanager
    async def _http_client(self):
        if self._pooled_client is not None:
            yield self._pooled_client
            return
        # Standalone scripts and tests can use the connector without FastAPI.
        async with httpx.AsyncClient(
            timeout=settings.legifrance_timeout_seconds, transport=self.transport,
        ) as client:
            yield client

    @property
    def configured(self) -> bool:
        return bool(settings.legifrance_client_id and settings.legifrance_client_secret)

    @property
    def environment(self) -> str:
        return settings.legifrance_environment

    @property
    def api_base(self) -> str:
        if self.environment == "production":
            return "https://api.piste.gouv.fr/dila/legifrance/lf-engine-app/"
        return "https://sandbox-api.piste.gouv.fr/dila/legifrance/lf-engine-app/"

    @property
    def token_url(self) -> str:
        if self.environment == "production":
            return "https://oauth.piste.gouv.fr/api/oauth/token"
        return "https://sandbox-oauth.piste.gouv.fr/api/oauth/token"

    async def _get_token(self) -> str:
        if not self.configured:
            raise LegifranceUnavailable("Identifiants PISTE non configurés.")
        if self._token and time.monotonic() < self._token_expires_at - TOKEN_TTL_SAFETY_SECONDS:
            return self._token
        async with self._token_refresh_lock:
            # Re-check after acquiring the lock: another request may have refreshed it.
            if self._token and time.monotonic() < self._token_expires_at - TOKEN_TTL_SAFETY_SECONDS:
                return self._token
            try:
                async with self._http_client() as client:
                    response = await client.post(
                        self.token_url,
                        data={"grant_type": "client_credentials", "client_id": settings.legifrance_client_id,
                              "client_secret": settings.legifrance_client_secret, "scope": settings.legifrance_scope},
                        headers={"Accept": "application/json"},
                    )
                    response.raise_for_status()
                    data = response.json()
                if not isinstance(data, dict):
                    raise LegifranceUnavailable("Réponse OAuth PISTE non conforme : objet JSON attendu.")
                token = data.get("access_token")
                raw_expires = data.get("expires_in", 0)
                if isinstance(raw_expires, bool) or not isinstance(raw_expires, (int, str)):
                    raise LegifranceUnavailable("Durée de validité OAuth PISTE invalide.")
                try:
                    expires = int(raw_expires)
                except (TypeError, ValueError) as exc:
                    raise LegifranceUnavailable("Durée de validité OAuth PISTE invalide.") from exc
                if not isinstance(token, str) or not token or expires < 1:
                    raise LegifranceUnavailable("Réponse OAuth PISTE incomplète.")
                self._token = token
                self._token_expires_at = time.monotonic() + expires
                return token
            except httpx.HTTPStatusError as exc:
                # OAuth descriptions may echo configuration details: retain only an allowlisted code.
                error_code = _safe_piste_oauth_error_code(exc.response)
                logger.warning(
                    "PISTE_OAUTH_TOKEN_REJECTED status=%d error_code=%s",
                    exc.response.status_code, error_code or "unspecified",
                )
                suffix = f", code {error_code}" if error_code else ""
                raise LegifranceUnavailable(
                    f"Refus OAuth PISTE (HTTP {exc.response.status_code}{suffix})."
                ) from exc
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                raise LegifranceUnavailable("Échec réseau ou réponse OAuth PISTE invalide.") from exc

    async def _restore_search_quota(self) -> None:
        """Read shared cooldown before outbound searches; retain memory fallback."""
        from .db import get_pool

        try:
            async with get_pool().acquire() as conn:
                remaining = await conn.fetchval(
                    "SELECT GREATEST(0, EXTRACT(EPOCH FROM (retry_at-clock_timestamp()))) "
                    "FROM piste_search_cooldowns WHERE environment=$1",
                    self.environment,
                )
            if remaining is not None and float(remaining) > 0:
                self._search_quota_until = max(
                    self._search_quota_until, time.monotonic() + float(remaining),
                )
        except Exception as exc:
            logger.debug("PISTE_COOLDOWN_READ_UNAVAILABLE type=%s", type(exc).__name__)

    async def _persist_search_quota(self, delay: float) -> None:
        """Persist only provider cooldown metadata, never credentials or queries."""
        from .db import get_pool

        try:
            async with get_pool().acquire() as conn:
                await conn.execute(
                    "INSERT INTO piste_search_cooldowns (environment, retry_at) "
                    "VALUES ($1, clock_timestamp() + $2::double precision * interval '1 second') "
                    "ON CONFLICT (environment) DO UPDATE SET retry_at="
                    "GREATEST(piste_search_cooldowns.retry_at, EXCLUDED.retry_at)",
                    self.environment, delay,
                )
        except Exception as exc:
            logger.warning("PISTE_COOLDOWN_WRITE_UNAVAILABLE type=%s", type(exc).__name__)

    async def _request(self, method: str, path: str, *, json_body: dict | None = None) -> dict:
        state = self._consultations.get()
        if state is None or path.lstrip("/") != "search":
            return await self._request_once(method, path, json_body=json_body)
        # Search variants can converge on the same endpoint payload. Share
        # successful results only within the turn, including across search axes.
        key = (self.environment, "/search", method, json.dumps(json_body, sort_keys=True))
        lock = state.locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in state.responses:
                state.reused += 1
            else:
                state.responses[key] = await self._request_once(method, path, json_body=json_body)
            return state.responses[key]

    async def _refresh_search_quota_for_turn(self) -> None:
        """Coalesce concurrent quota reads for one second within a public search turn."""
        state = self._consultations.get()
        if state is None:
            await self._restore_search_quota()
            return
        async with state.quota_lock:
            if time.monotonic() < self._search_quota_until:
                return
            if time.monotonic() - state.quota_checked_at >= 1.0:
                await self._restore_search_quota()
                state.quota_checked_at = time.monotonic()

    async def _request_once(self, method: str, path: str, *, json_body: dict | None = None) -> dict:
        # Bound concurrent PISTE traffic across all parallel research axes.
        is_search = path.lstrip("/") == "search"
        async with self._request_semaphore:
            if is_search and time.monotonic() >= self._search_quota_until:
                await self._refresh_search_quota_for_turn()
            # Recheck inside the semaphore so queued calls do not hit an exhausted quota.
            if is_search and time.monotonic() < self._search_quota_until:
                logger.info("PISTE_SEARCH_QUOTA_COOLDOWN")
                raise LegifranceUnavailable("Recherche PISTE temporairement limitée (HTTP 429).")
            token = await self._get_token()
            if is_search and time.monotonic() < self._search_quota_until:
                raise LegifranceUnavailable("Recherche PISTE temporairement limitée (HTTP 429).")
            url = urljoin(self.api_base, path.lstrip("/"))
            try:
                async with self._http_client() as client:
                    state = self._consultations.get()
                    if state is not None:
                        if is_search:
                            state.searches += 1
                        else:
                            state.consultations += 1
                    response = await client.request(method, url, json=json_body,
                        headers={"Authorization": f"Bearer {token}", "Accept": "application/json",
                                 "Content-Type": "application/json"})
                    if path.lstrip("/") == "consult/getArticle":
                        logger.warning(
                            "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_HTTP status=%d content_type=%s",
                            response.status_code, response.headers.get("content-type", "unknown"),
                        )
                    response.raise_for_status()
                    data = response.json()
                    if path.lstrip("/") == "consult/getArticle":
                        logger.warning(
                            "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_RESPONSE top_keys=%s",
                            sorted(data.keys()) if isinstance(data, dict) else type(data).__name__,
                        )
                if not isinstance(data, dict):
                    raise LegifranceUnavailable("Réponse Légifrance non conforme : objet JSON attendu.")
                return data
            except httpx.HTTPStatusError as exc:
                # Keep OAuth/API secrets and response bodies out of logs.
                logger.warning("PISTE_API_HTTP_FAILURE endpoint=%s status=%d", path, exc.response.status_code)
                if is_search and exc.response.status_code == 429:
                    delay = _search_retry_delay(exc.response)
                    self._search_quota_until = max(self._search_quota_until, time.monotonic() + delay)
                    await self._persist_search_quota(delay)
                    logger.warning("PISTE_SEARCH_QUOTA_OPEN retry_after_seconds=%.0f", delay)
                raise LegifranceUnavailable(
                    f"Refus API Légifrance (HTTP {exc.response.status_code}) sur {path}."
                ) from exc
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("PISTE_API_FAILURE endpoint=%s error_type=%s", path, type(exc).__name__)
                raise LegifranceUnavailable("Erreur réseau ou réponse API Légifrance invalide.") from exc

    async def ping_diagnostics(self) -> dict[str, int | str]:
        """Test each documented ping route independently using a fresh OAuth token."""
        token = await self._get_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        results: dict[str, int | str] = {}
        async with self._http_client() as client:
            for path in ("search/ping", "consult/ping", "list/ping"):
                try:
                    response = await client.get(urljoin(self.api_base, path), headers=headers)
                    results[path] = response.status_code
                    if response.status_code >= 500:
                        logger.warning("DIKEVIA_DIAGNOSTIC PISTE_PING_UPSTREAM route=%s status=%d",
                                       path, response.status_code)
                except httpx.HTTPError:
                    results[path] = "NETWORK_ERROR"
        return results

    async def ping(self) -> bool:
        """Check the documented Légifrance ping endpoint, with guide-compatible fallback.

        The DILA FAQ documents /list/ping; the PISTE user guide also exposes
        /consult/ping. Missing routes and upstream 5xx responses trigger the
        independent fallback. Authentication and permission failures remain
        visible as connection failures.
        """
        token = await self._get_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        async with self._http_client() as client:
            for path in ("list/ping", "consult/ping"):
                try:
                    response = await client.get(urljoin(self.api_base, path), headers=headers)
                    response.raise_for_status()
                    return True
                except httpx.HTTPStatusError as exc:
                    # Some production PISTE deployments return 5xx on /list/ping
                    # while the documented /consult/ping route remains healthy.
                    # Try the independent fallback for missing/unsupported routes
                    # and upstream failures, but never hide authentication/permission
                    # failures (401/403).
                    if path == "list/ping" and (
                        exc.response.status_code in {404, 405}
                        or exc.response.status_code >= 500
                    ):
                        logger.warning(
                            "DIKEVIA_DIAGNOSTIC PISTE_PING_FALLBACK primary=%s status=%d",
                            path, exc.response.status_code,
                        )
                        continue
                    raise LegifranceUnavailable(
                        f"Refus du point de contrôle PISTE {path} (HTTP {exc.response.status_code})."
                    ) from exc
                except httpx.HTTPError as exc:
                    raise LegifranceUnavailable(f"Erreur réseau sur le point de contrôle PISTE {path}.") from exc
        raise LegifranceUnavailable("Aucun point de contrôle Légifrance disponible.")

    @staticmethod
    def _date_epoch_ms(value: date) -> int:
        return int(datetime(value.year, value.month, value.day, tzinfo=timezone.utc).timestamp() * 1000)

    @staticmethod
    def _keyword_criterion(query: str, *, precise: bool) -> dict:
        """Build a documented PISTE keyword criterion; precise mode requires all words."""
        return {
            "typeRecherche": "TOUS_LES_MOTS_DANS_UN_CHAMP" if precise else "UN_DES_MOTS",
            "valeur": query[:250],
            "proximite": 5,
            "operateur": "ET",
        }

    @staticmethod
    def _loda_cross_search_field(query: str) -> dict | None:
        """Build the documented nested LODA_DATE cross-word query as a recall fallback."""
        stopwords = {
            "dans", "avec", "pour", "sans", "sous", "entre", "chez", "être", "avoir",
            "quel", "quelle", "quels", "quelles", "comment", "quand", "est", "sont",
            "les", "des", "une", "un", "du", "de", "la", "le", "et", "ou", "sur",
            "aux", "par", "qui", "que", "quoi", "dont", "leur", "leurs", "ses",
            "son", "sa", "ce", "cet", "cette", "ces", "agent", "agents", "fonction",
            "publique", "territoriale", "territoriaux", "territorial",
        }
        terms = []
        for token in re.findall(r"[A-Za-zÀ-ÿ]{4,}", query.casefold()):
            if token not in stopwords and token not in terms:
                terms.append(token)
            if len(terms) == 2:
                break
        if len(terms) < 2:
            return None
        # This nested criterion shape is the one documented by DILA for
        # cross-word searches in the LODA_DATE corpus.
        cross_criterion = {
            "criteres": [{
                "typeRecherche": "UN_DES_MOTS",
                "valeur": terms[0],
                "operateur": "ET",
            }],
            "operateur": "ET",
            "proximite": 2,
            "typeRecherche": "UN_DES_MOTS",
            "valeur": terms[1],
        }
        return {
            "typeChamp": "ALL",
            "criteres": [cross_criterion],
            "operateur": "ET",
        }

    def _search_payload(
        self, query: str, effective_date: date, code_name: str | None = None,
        *, precise: bool = False,
    ) -> dict:
        ref = re.search(r"\b([LDR]\.\s*\d+(?:-\d+)*|[LDR]\s*\d+(?:-\d+)*)\b", query, re.I)
        if ref is None:
            ref = re.search(r"\barticle\s+(\d+(?:-\d+)*)\b", query, re.I)
        if ref:
            field = {"typeChamp": "NUM_ARTICLE", "criteres": [{
                "typeRecherche": "EXACTE", "valeur": re.sub(r"[.\s]+", "", ref.group(1)).upper(), "operateur": "ET"}], "operateur": "ET"}
        else:
            field = {"typeChamp": "ARTICLE", "criteres": [
                self._keyword_criterion(query, precise=precise)
            ], "operateur": "ET"}
        return {"fond": "CODE_DATE", "recherche": {
            "champs": [field],
            "filtres": [
                {"facette": "NOM_CODE", "valeurs": [code_name or settings.legifrance_code_name]},
                {"facette": "DATE_VERSION", "singleDate": self._date_epoch_ms(effective_date)},
            ],
            "pageNumber": 1, "pageSize": 10, "operateur": "ET", "sort": "PERTINENCE",
            # PISTE's official Légifrance FAQ uses ARTICLE pagination for CODE_DATE
            # article searches; DEFAUT is intended for document-level pagination.
            "typePagination": "ARTICLE",
        }}

    @staticmethod
    def _find_article_ids(value: Any) -> list[str]:
        found: list[str] = []
        def walk(node: Any):
            if isinstance(node, dict):
                for key, child in node.items():
                    if key.lower() in {"id", "idarticle", "id_article", "cid"} and isinstance(child, str) and ARTICLE_ID_RE.fullmatch(child):
                        found.append(child)
                    else:
                        walk(child)
            elif isinstance(node, list):
                for child in node:
                    walk(child)
        walk(value)
        return list(dict.fromkeys(found))[:10]

    @staticmethod
    def _relevant_excerpt(text: str, query: str, max_chars: int = 1800) -> str:
        """Select query-relevant sentences from a long official text, preserving order."""
        return LegifranceConnector._relevant_excerpts(text, query, (max_chars,))[0]

    @staticmethod
    def _relevant_excerpts(text: str, query: str, limits: tuple[int, ...], *,
                           preserve_article_scope: bool = False) -> tuple[str, ...]:
        """Rank once, then render each budget independently."""
        stopwords = {
            "dans", "avec", "pour", "sans", "sous", "entre", "chez", "être", "avoir",
            "quel", "quelle", "quels", "quelles", "comment", "quand", "est", "sont",
            "les", "des", "une", "un", "du", "de", "la", "le", "et", "ou", "sur",
            "aux", "par", "qui", "que", "quoi", "dont", "leur", "leurs", "ses",
            "son", "sa", "ce", "cet", "cette", "ces", "agent", "agents",
        }
        terms = {
            token.casefold() for token in re.findall(r"[A-Za-zÀ-ÿ0-9]{3,}", query)
            if token.casefold() not in stopwords
        }
        headings = list(_REGULATORY_ARTICLE_HEADING.finditer(text))
        best_article = None
        if terms and len(headings) > 1:
            passages = [
                text[heading.start():end].strip()
                for heading, end in zip(headings, [*(match.start() for match in headings[1:]), len(text)])
            ]
            # Use word matches to rank whole articles; keep their conditions
            # and alinéas together when the best article fits the excerpt.
            score, best = max(
                ((len(terms.intersection(re.findall(r"[A-Za-zÀ-ÿ0-9]+", passage.casefold()))), passage)
                 for passage in passages),
                key=lambda item: item[0],
            )
            if score:
                best_article = best

        if preserve_article_scope and best_article is not None:
            # When a compact budget cannot fit the article, search inside
            # that article, not across unrelated provisions of the decree.
            # The larger analysis budget can retain the entire article.
            return LegifranceConnector._relevant_excerpts(best_article, query, limits)

        # A complete matching article or an untruncated text needs no sentence ranking.
        # Only perform the shared split/ranking when at least one budget requires it.
        needs_ranking = bool(terms) and any(
            len(text) > limit and (best_article is None or len(best_article) > limit)
            for limit in limits
        )
        parts = re.split(r"((?<=[.!?;])\s+|\n+)", text) if needs_ranking else []
        sentences = parts[::2]
        ranked = []
        for index, sentence in enumerate(sentences):
            folded = sentence.casefold()
            score = sum(1 for term in terms if term in folded)
            if score:
                ranked.append((score, index, sentence))
        ranked.sort(key=lambda item: (-item[0], item[1]))

        def render(max_chars: int) -> str:
            if best_article is not None and len(best_article) <= max_chars:
                return best_article
            if len(text) <= max_chars or not terms or not ranked:
                return text[:max_chars]
            chosen: set[int] = set()
            used = 0
            for _, index, sentence in ranked:
                if index in chosen:
                    continue
                separator_budget = max(3, len(parts[index * 2 - 1])) if index else 3
                cost = len(sentence) + separator_budget
                if used + cost > max_chars:
                    continue
                chosen.add(index)
                used += cost
                following = index + 1
                if following < len(sentences) and following not in chosen:
                    next_sentence = sentences[following]
                    next_cost = max(3, len(parts[index * 2 + 1])) + len(next_sentence)
                    # Exceptions and conditions can refer back to the rule without
                    # sharing any of its search terms.
                    if re.match(
                        r"\s*(?:toutefois|cependant|néanmoins|sauf|par dérogation|sous réserve|à condition)\b",
                        next_sentence, re.IGNORECASE,
                    ) and used + next_cost <= max_chars:
                        chosen.add(following)
                        used += next_cost
            if not chosen:
                return text[:max_chars]
            passages: list[str] = []
            previous = -2
            for index in sorted(chosen):
                if index == previous + 1:
                    passages[-1] += parts[index * 2 - 1] + sentences[index]
                else:
                    passages.append(sentences[index])
                previous = index
            return " … ".join(passages).strip()

        return tuple(render(limit) for limit in limits)

    @staticmethod
    def _expanded_regulatory_passage(text: str, compact: str, expanded: str) -> str:
        """Keep a literal expanded span even if the display uses omitted passages.

        The expanded span must occur continuously in the stored official text.
        Each display fragment must occur in that span in the original order.
        Never join fragments to construct a new evidence passage.
        """
        if not compact or not expanded or len(expanded) <= len(compact) or expanded not in text[:500000]:
            return ""
        if compact in expanded:
            return expanded
        fragments = compact.split(" … ")
        if len(fragments) < 2:
            return ""
        cursor = 0
        for fragment in fragments:
            fragment = fragment.strip()
            if not fragment:
                return ""
            start = expanded.find(fragment, cursor)
            if start < 0:
                return ""
            cursor = start + len(fragment)
        return expanded

    @staticmethod
    def _requested_regulatory_refs(query: str) -> list[str]:
        """Read only article lists, not numbers elsewhere in a search lead."""
        reference = r"\d{1,3}(?:-\d{1,3})*[A-Za-z]?(?![\w-])"
        separator = r"(?:\s*[,;]\s*|\s+(?:et|ou)\s+|\s+)"
        groups = re.findall(
            rf"\barticles?\s+({reference}(?:{separator}{reference})*)", query, re.I,
        )
        return list(dict.fromkeys(
            token.upper() for group in groups for token in re.findall(reference, group)
        ))

    @staticmethod
    def _requested_article_excerpt(text: str, query: str, max_chars: int = 10000, *,
                                   strict_references: bool = False) -> str:
        """Prefer exact requested articles or amendment clauses over a truncated whole decree."""
        article_clause = re.search(r"\barticles?\b(.*)", query, re.IGNORECASE)
        if not article_clause:
            return ""
        requested_refs = (
            LegifranceConnector._requested_regulatory_refs(query) if strict_references else
            list(dict.fromkeys(re.findall(r"\b\d{1,2}(?:-\d{1,2})?\b", article_clause.group(1))))
        )
        if not requested_refs:
            return ""

        headings = list(re.finditer(
            r"(?im)^[ \t]*(?:«\s*)?Article\s*(\d{1,2}(?:-\d{1,2})?)\b",
            text,
        ))
        modified_refs = [ref for ref in requested_refs if "-" in ref]

        if strict_references:
            # Treat a consolidated instrument as such only when every requested
            # reference has one unambiguous standalone heading. In particular,
            # a mix of simple and compound numbers must not lose simple ones.
            exact_headings = list(_REGULATORY_ARTICLE_HEADING.finditer(text))
            heading_numbers = [
                re.sub(r"(?i)^article\s+", "", heading.group().strip()).upper()
                for heading in exact_headings
            ]
            if all(heading_numbers.count(ref) == 1 for ref in requested_refs):
                sections = [
                    text[heading.start():(
                        exact_headings[index + 1].start() if index + 1 < len(exact_headings) else len(text)
                    )].strip()
                    for index, heading in enumerate(exact_headings)
                    if heading_numbers[index] in requested_refs
                ]
                combined = "\n\n".join(sections)
                # A budget overrun is not authorization to cut a provision.
                # Let the existing scoped thematic selection handle it.
                return combined if len(combined) <= max_chars else ""

        # If the retrieved document is the consolidated decree itself, use its
        # complete requested article sections rather than amendment references.
        if modified_refs:
            heading_sections = []
            for index, heading in enumerate(headings):
                if heading.group(1) not in modified_refs:
                    continue
                section_end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
                section = text[heading.start():section_end].strip()
                if section:
                    heading_sections.append(section)
            if heading_sections:
                return "\n\n".join(heading_sections)[:max_chars].strip()

            # If the retrieved document is an amending decree, extract only
            # the numbered clauses that amend the requested articles.
            amendment_sections = []
            for ref in modified_refs:
                mention = re.compile(
                    rf"\b(?:articles?|art\.)\s*{re.escape(ref)}\b",
                    re.IGNORECASE,
                )
                match = mention.search(text)
                if not match:
                    continue
                prefix_items = list(re.finditer(r"(?m)^[ \t]*\d+\s*°", text[:match.start()]))
                section_start = prefix_items[-1].start() if prefix_items else max(0, text.rfind("\n", 0, match.start()))
                next_item = re.search(r"(?m)^[ \t]*\d+\s*°", text[match.end():])
                section_end = match.end() + next_item.start() if next_item else min(len(text), match.end() + 2200)
                section = text[section_start:section_end].strip()
                if section and section not in amendment_sections:
                    amendment_sections.append(section)
            if amendment_sections:
                return "\n\n".join(amendment_sections)[:max_chars].strip()

        selected = []
        for index, heading in enumerate(headings):
            if heading.group(1) not in requested_refs:
                continue
            section_end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
            section = text[heading.start():section_end].strip()
            if section:
                selected.append(section)
        return "\n\n".join(selected)[:max_chars].strip()



    @staticmethod
    def _extract_text(value: Any) -> str:
        """Extract every distinct text segment without duplicating nested payload fields."""
        candidates: list[tuple[int, str]] = []
        keys = {"texte", "text", "contenu", "content", "textehtml", "contenuhtml"}

        def clean(raw: str) -> str:
            raw = re.sub(r"<br\s*/?>", "\n", raw, flags=re.I)
            raw = re.sub(r"<li\b[^>]*>", "\n- ", raw, flags=re.I)
            raw = re.sub(r"</li\s*>", "\n", raw, flags=re.I)
            raw = re.sub(r"</(?:p|div|h[1-6]|ul|ol)\s*>", "\n", raw, flags=re.I)
            raw = re.sub(r"<(?:p|div|ul|ol)\b[^>]*>", "\n", raw, flags=re.I)
            raw = re.sub(r"<[^>]+>", " ", raw)
            raw = re.sub(r"&nbsp;", " ", raw, flags=re.I)
            raw = re.sub(r"&amp;", "&", raw, flags=re.I)
            raw = re.sub(r"&lt;", "<", raw, flags=re.I)
            raw = re.sub(r"&gt;", ">", raw, flags=re.I)
            raw = re.sub(r"&quot;", '"', raw, flags=re.I)
            lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
            return "\n".join(line for line in lines if line).strip()

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                for key, child in node.items():
                    if key.lower() in keys and isinstance(child, str) and child.strip():
                        text = clean(child)
                        if text:
                            candidates.append((len(candidates), text))
                    else:
                        walk(child)
            elif isinstance(node, list):
                for child in node:
                    walk(child)

        walk(value)
        if not candidates:
            return ""

        # Parent fields can contain the complete nested text. Discard only
        # segments already contained in a longer representation.
        selected: list[tuple[int, str]] = []
        for position, candidate in sorted(candidates, key=lambda item: len(item[1]), reverse=True):
            folded = re.sub(r"\s+", " ", candidate).casefold()
            if any(folded in re.sub(r"\s+", " ", existing).casefold() for _, existing in selected):
                continue
            selected.append((position, candidate))
        selected.sort(key=lambda item: item[0])
        return "\n\n".join(text for _, text in selected)

    @staticmethod
    def _walk_dicts(value: Any):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from LegifranceConnector._walk_dicts(child)
        elif isinstance(value, list):
            for child in value:
                yield from LegifranceConnector._walk_dicts(child)

    @staticmethod
    def _first_value(record: dict, keys: tuple[str, ...]):
        for key in keys:
            value = record.get(key)
            if isinstance(value, (str, int, float)) and str(value).strip():
                return str(value).strip()
        return None

    @staticmethod
    def _iso_date(value: str | None):
        if not value:
            return None
        from datetime import date, datetime, timezone
        try:
            if value.isdigit() and len(value) >= 10:
                stamp = int(value)
                if stamp > 10_000_000_000:
                    stamp //= 1000
                return datetime.fromtimestamp(stamp, tz=timezone.utc).date()
            return date.fromisoformat(value[:10])
        except (ValueError, OverflowError, OSError):
            return None

    async def search_regulatory_texts(self, query: str, effective_date: date, limit: int = 10) -> list[dict]:
        """Search official consolidated laws/regulations (LODA_DATE) and consult each text.

        The API's /search -> /consult/legiPart workflow follows the DILA FAQ.
        Only LEGITEXT identifiers with a returned matching identifier and substantial
        text are stored as full text; otherwise no content is fabricated.
        """
        if not isinstance(query, str) or len(query.strip()) < 2 or len(query) > 500:
            raise ValueError("La recherche réglementaire doit contenir entre 2 et 500 caractères.")
        if not 1 <= limit <= 20:
            raise ValueError("La limite réglementaire doit être comprise entre 1 et 20.")
        stamp = self._date_epoch_ms(effective_date)
        number_match = _REGULATORY_NUMBER_REFERENCE.search(query)
        requested_number = number_match.group(2) if number_match else None
        requested_kind = number_match.group(1).casefold().translate(_REGULATORY_KIND_TRANSLATION) if number_match else None
        if number_match:
            search_field = {
                "typeChamp": "NUM",
                "criteres": [{
                    "typeRecherche": "EXACTE",
                    "valeur": requested_number,
                    "operateur": "ET",
                }],
                "operateur": "ET",
            }
        else:
            search_field = {
                "typeChamp": "ALL",
                "criteres": [self._keyword_criterion(query.strip(), precise=True)],
                "operateur": "ET",
            }
        payload = {"fond": "LODA_DATE", "recherche": {
            "champs": [search_field],
            "filtres": [{"facette": "DATE_VERSION", "singleDate": stamp}],
            "fromAdvancedRecherche": False, "pageSize": limit, "pageNumber": 1,
            "operateur": "ET", "sort": "PERTINENCE", "secondSort": "SIGNATURE_DATE_DESC",
            "typePagination": "DEFAUT"}}
        found = await self._request("POST", "/search", json_body=payload)
        has_legal_text_id = any(
            isinstance(node.get(key), (str, int))
            and re.fullmatch(r"LEGITEXT\d{12}", str(node[key]).split("_", 1)[0])
            for node in self._walk_dicts(found)
            for key in ("id", "idTexte", "id_text", "textId")
        )
        number_fallback = number_match is not None and not has_legal_text_id
        if number_fallback:
            # Some exact NUM responses carry no consolidated result. Try the
            # same number in the text index, with the original DATE_VERSION.
            number_field = {
                "typeChamp": "ALL",
                "criteres": [self._keyword_criterion(requested_number, precise=True)],
                "operateur": "ET",
            }
            found = await self._request("POST", "/search", json_body={
                **payload,
                "recherche": {**payload["recherche"], "champs": [number_field]},
            })
        if not has_legal_text_id and not number_match:
            # Precision-first retrieval protects relevance; broad OR is the
            # first recall fallback when the exact all-words pass finds nothing.
            broad_field = {
                "typeChamp": "ALL",
                "criteres": [self._keyword_criterion(query.strip(), precise=False)],
                "operateur": "ET",
            }
            broad_payload = {**payload, "recherche": {**payload["recherche"], "champs": [broad_field]}}
            found = await self._request("POST", "/search", json_body=broad_payload)
            has_legal_text_id = any(
                isinstance(node.get(key), (str, int))
                and re.fullmatch(r"LEGITEXT\d{12}", str(node[key]).split("_", 1)[0])
                for node in self._walk_dicts(found)
                for key in ("id", "idTexte", "id_text", "textId")
            )
            if not has_legal_text_id:
                # DILA also documents a nested cross-word query for LODA_DATE.
                # It is attempted only after both normal strategies return no ID.
                cross_field = self._loda_cross_search_field(query.strip())
                if cross_field is not None:
                    cross_payload = {
                        **payload,
                        "recherche": {**payload["recherche"], "champs": [cross_field]},
                    }
                    found = await self._request("POST", "/search", json_body=cross_payload)
        nodes = list(self._walk_dicts(found))
        records: list[dict] = []
        seen: set[str] = set()
        search_results = (
            found.get("results")
            if isinstance(found, dict) and isinstance(found.get("results"), list)
            else []
        )

        def nested_value(value: Any, keys: tuple[str, ...]):
            for node in self._walk_dicts(value):
                found_value = self._first_value(node, keys)
                if found_value:
                    return found_value
            return None

        for search_result in search_results:
            candidate_nodes = self._walk_dicts(search_result)
            matched_titles = {}
            if number_fallback:
                # Bind the title and ID within the same result node. A record
                # can also contain links to other instruments or JORF versions.
                matched_nodes = []
                for node in candidate_nodes:
                    title = self._first_value(node, ("titre", "titreTexte", "title", "intitule")) or ""
                    title_ref = _REGULATORY_NUMBER_REFERENCE.match(title)
                    if (
                        title_ref and title_ref.group(2) == requested_number
                        and title_ref.group(1).casefold().translate(_REGULATORY_KIND_TRANSLATION) == requested_kind
                    ):
                        matched_nodes.append(node)
                        identifier = self._first_value(node, ("id", "idTexte", "id_text", "textId"))
                        if identifier:
                            matched_titles[identifier.split("_", 1)[0]] = title
                candidate_nodes = matched_nodes
            raw_ids = [
                self._first_value(node, ("id", "idTexte", "id_text", "textId"))
                for node in candidate_nodes
            ]
            identifier = next(
                (
                    raw_id.split("_", 1)[0]
                    for raw_id in raw_ids
                    if raw_id and re.fullmatch(r"LEGITEXT\d{12}", raw_id.split("_", 1)[0])
                ),
                None,
            )
            if identifier and identifier not in seen:
                record = {**search_result, "_resolved_text_id": identifier}
                if number_fallback:
                    record["_matched_instrument_title"] = matched_titles[identifier]
                records.append(record)
                seen.add(identifier)
            if len(records) >= limit:
                break

        top_keys = list(found.keys())[:20] if isinstance(found, dict) else []
        result_count = len(search_results)
        sample_keys = (
            list(search_results[0].keys())[:20]
            if result_count > 0 and isinstance(search_results[0], dict)
            else []
        )
        identifier_samples = []
        for node in nodes:
            identifier_fields = {
                key: str(value)[:80]
                for key, value in node.items()
                if ("id" in key.lower() or key.lower() in {"num", "nor", "nature", "type"})
                and isinstance(value, (str, int, float))
            }
            if identifier_fields:
                identifier_samples.append(identifier_fields)
            if len(identifier_samples) >= 5:
                break
        logger.warning(
            "DIKEVIA_DIAGNOSTIC PISTE_LODA_SEARCH response_keys=%s result_count=%d sample_keys=%s identifier_samples=%s candidate_count=%d number_fallback=%s",
            top_keys, result_count, sample_keys, identifier_samples, len(records), number_fallback,
        )

        async def consult_one_text(record: dict) -> dict | LegifranceUnavailable | None:
            identifier = record["_resolved_text_id"]
            try:
                detail = await self._consult_public_document("/consult/legiPart", date=stamp, textId=identifier)
            except LegifranceUnavailable as exc:
                logger.warning("PISTE_LODA_CONSULT_FAILED id=%s error_type=%s", identifier, type(exc).__name__)
                return exc
            id_matches, text = self._verified_loda_text(detail, identifier, stamp)
            text_valid = len(text) >= 80
            logger.warning(
                "DIKEVIA_DIAGNOSTIC PISTE_LODA_CONSULT id=%s id_matches=%s text_length=%d accepted=%s",
                identifier, id_matches, len(text), id_matches and text_valid,
            )
            if not id_matches or not text_valid:
                return None
            title = (
                record.get("_matched_instrument_title")
                or nested_value(record, ("titre", "titreTexte", "title", "intitule"))
                or identifier
            )
            title_number = re.search(r"\b(?:n[°ºo]?\s*)?(\d{2,4}-\d{1,4})\b", title, re.I)
            number = (
                title_number.group(1) if title_number
                else nested_value(record, ("numero", "num"))
            )
            nor = nested_value(record, ("nor", "NOR"))
            status_raw = nested_value(record, ("etat", "etatJuridique", "status", "etatTexte"))
            status = _loda_version_status(status_raw)
            signature = self._iso_date(nested_value(record, ("dateTexte", "dateSignature", "date")))
            publication = self._iso_date(nested_value(record, ("datePublication", "datePubli")))
            valid_from = self._iso_date(nested_value(record, ("dateDebut", "dateDebutVersion", "dateEffet")))
            valid_to = self._iso_date(nested_value(record, ("dateFin", "dateFinVersion")))
            if (
                (valid_from is not None and valid_from > effective_date)
                or (valid_to is not None and valid_to < effective_date)
            ):
                logger.warning(
                    "DIKEVIA_DIAGNOSTIC PISTE_LODA_REJECTED_DATE id=%s requested_date=%s valid_from=%s valid_to=%s",
                    identifier, effective_date.isoformat(),
                    valid_from.isoformat() if valid_from else None,
                    valid_to.isoformat() if valid_to else None,
                )
                return None
            nature = nested_value(record, ("nature", "natureTexte", "typeTexte"))
            kind = _loda_document_kind(nature, title, number)
            requested_excerpt = self._requested_article_excerpt(
                text, query.strip(), strict_references=settings.juris_explicit_coverage_enabled,
            )
            analysis_fields = {}
            if requested_excerpt:
                # Preserve the existing exact-article/amendment retrieval path.
                excerpt = requested_excerpt
            elif settings.juris_explicit_coverage_enabled:
                excerpt, expanded = self._relevant_excerpts(
                    text, query.strip(), (1800, 3500), preserve_article_scope=True,
                )
                # Only expose an expanded continuous span from the same
                # consulted version. Do not present joined fragments as one.
                expanded = self._expanded_regulatory_passage(text, excerpt, expanded)
                if expanded:
                    analysis_fields["analysis_excerpt"] = expanded
            else:
                excerpt = self._relevant_excerpt(text, query.strip())
            return {"source_type": "LEGIFRANCE_LODA", "source_id": identifier,
                "title": title, "document_kind": kind, "nature": nature, "official_number": number, "nor": nor,
                "publisher": nested_value(record, ("emetteur", "ministere", "autorite")),
                "official_url": f"https://www.legifrance.gouv.fr/loda/id/{identifier}",
                "signature_date": signature, "publication_date": publication,
                "status": status, "source_status": "OFFICIAL_TEXT_ID_VERIFIED",
                "excerpt": excerpt, **analysis_fields,
                "valid_from": valid_from, "valid_to": valid_to,
                # Keep the legal status unknown when Légifrance metadata omits it.
                # The verified DATE_VERSION search + matching dated consultation
                # is recorded separately as temporal retrieval evidence below.
                "version_status": status,
                "version_key": f"{identifier}:{effective_date.isoformat()}",
                "source_version_id": identifier, "full_text": text[:500000],
                "raw_metadata": record, "raw_version_payload": {
                    "requested_date": effective_date.isoformat(),
                    "date_filter": "DATE_VERSION",
                    "matching_consulted_id": identifier,
                    "api_method": "/consult/legiPart"}}

        # _request bounds concurrency across all PISTE searches. Gather keeps
        # search order and propagates cancellation to running and queued consultations.
        consulted = await asyncio.gather(*(consult_one_text(record) for record in records))
        if consulted and all(isinstance(item, LegifranceUnavailable) for item in consulted):
            raise LegifranceUnavailable("Toutes les consultations LODA ont échoué.") from consulted[0]
        return [item for item in consulted if isinstance(item, dict)]

    async def search_code_articles(
        self, query: str, effective_date: date, *, code_name: str | None = None,
        _expected_article_id: str | None = None,
    ) -> list[dict]:
        if not query or len(query.strip()) < 2 or len(query) > 500:
            raise ValueError("La recherche Légifrance doit contenir entre 2 et 500 caractères.")
        # An exact ID is a discovery lead, not a proof of applicability.
        exact_id = query.strip().upper()
        if ARTICLE_ID_RE.fullmatch(exact_id):
            detail = await self._consult_public_document("/consult/getArticle", id=exact_id)
            for node in self._walk_dicts(detail):
                if self._first_value(node, ("id", "idarticle", "id_article")) != exact_id:
                    continue
                number = self._first_value(node, ("num", "numero", "numArticle"))
                official_code = self._first_value(node, ("nomCode", "titreCode", "codeName", "nameCode"))
                if not number or not official_code or len(official_code) > 200:
                    continue
                normalized = re.sub(r"[.\s]+", "", number.upper())
                if not re.fullmatch(r"[LDR]?\d+(?:-\d+)*", normalized):
                    continue
                return await self.search_code_articles(
                    "article " + normalized, effective_date,
                    code_name=official_code, _expected_article_id=exact_id,
                )
            return []
        payload = self._search_payload(query.strip(), effective_date, code_name, precise=True)
        result = await self._request("POST", "/search", json_body=payload)
        article_ids = self._find_article_ids(result)
        requested_ref_hint = re.search(
            r"\b(?:article\s+)?(?:[LDR]\.\s*\d+(?:-\d+)*|[LDR]\s*\d+(?:-\d+)*)\b",
            query, re.I,
        )
        if requested_ref_hint is None:
            requested_ref_hint = re.search(r"\barticle\s+\d+(?:-\d+)*\b", query, re.I)
        if not article_ids and not requested_ref_hint:
            # Preserve recall without letting an OR-style query dominate the
            # normal path: broad PISTE search is a fallback only on zero hits.
            broad_payload = self._search_payload(query.strip(), effective_date, code_name, precise=False)
            result = await self._request("POST", "/search", json_body=broad_payload)
            article_ids = self._find_article_ids(result)
        logger.warning(
            "DIKEVIA_DIAGNOSTIC PISTE_CODE_SEARCH_SUMMARY result_count=%d",
            len(article_ids),
        )
        if not article_ids:
            # No result IDs means getArticle is deliberately never called.
            logger.warning(
                "DIKEVIA_DIAGNOSTIC PISTE_CODE_SEARCH_COMPLETE result_count=0 get_article_calls=0"
            )
            return []
        requested_ref_match = re.search(
            r"\b(?:article\s+)?([LDR]\.\s*\d+(?:-\d+)*|[LDR]\s*\d+(?:-\d+)*)\b",
            query, re.I,
        )
        if requested_ref_match is None:
            requested_ref_match = re.search(r"\barticle\s+(\d+(?:-\d+)*)\b", query, re.I)
        requested_ref = (
            re.sub(r"[^A-Z0-9-]", "", requested_ref_match.group(1).upper())
            if requested_ref_match else None
        )
        async def consult_one_article(article_id: str) -> dict | LegifranceUnavailable | None:
            # The shared request semaphore already caps all PISTE traffic to
            # four requests; consultation can safely fan out without bypassing
            # any identifier, date or legal-reference checks.
            try:
                detail = await self._consult_public_document("/consult/getArticle", id=article_id)
            except LegifranceUnavailable as exc:
                logger.warning(
                    "PISTE_GET_ARTICLE_FAILED id=%s error_type=%s",
                    article_id, type(exc).__name__,
                )
                return exc
            returned_ids = self._find_article_ids(detail)
            text = self._extract_text(detail)
            # Temporary shape-only diagnostics: never log article text or credentials.
            text_fields = []
            for node in self._walk_dicts(detail):
                for key, value in node.items():
                    if isinstance(value, str) and key.lower() in {
                        "texte", "text", "contenu", "content", "textehtml", "contenuhtml"
                    }:
                        text_fields.append({"key": key, "length": len(value)})
            logger.warning(
                "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE id=%s top_keys=%s returned_ids=%s extracted_text_length=%d text_fields=%s",
                article_id, sorted(detail.keys()), returned_ids, len(text),
                json.dumps(text_fields[:20], ensure_ascii=False),
            )
            if article_id not in returned_ids or not text:
                logger.warning(
                    "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_REJECTED id=%s id_match=%s text_present=%s",
                    article_id, article_id in returned_ids, bool(text),
                )
                return None
            matching_article_nodes = [
                node for node in self._walk_dicts(detail)
                if self._first_value(node, ("id", "idarticle", "id_article")) == article_id
            ]
            # Prefer the matching article object that actually carries its metadata.
            article_metadata = next(
                (node for node in matching_article_nodes
                 if self._first_value(node, ("num", "numero", "numArticle"))),
                matching_article_nodes[0] if matching_article_nodes else {},
            )
            raw_num = self._first_value(article_metadata, ("num", "numero", "numArticle"))
            article_ref = re.sub(r"[^A-Z0-9-]", "", raw_num.upper()) if raw_num else None
            article_label = re.sub(r"[.\s]+", "", raw_num.upper()) if raw_num else None
            returned_code_name = self._first_value(
                article_metadata, ("nomCode", "titreCode", "codeName", "nameCode")
            )
            logger.warning(
                "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_METADATA id=%s num=%s normalized_num=%s code_name=%s",
                article_id, raw_num, article_ref, returned_code_name,
            )
            # The search result already supplied this exact LEGIARTI id.
            # If getArticle omits num, retain the id-bound result but mark its
            # article number as unverified; an explicit conflicting num is rejected.
            if requested_ref and article_ref and article_ref != requested_ref:
                logger.warning(
                    "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_REJECTED_REFERENCE id=%s requested_num=%s returned_num=%s",
                    article_id, requested_ref, article_ref,
                )
                return None
            if requested_ref and not article_ref:
                logger.warning(
                    "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_ID_FALLBACK id=%s requested_num=%s",
                    article_id, requested_ref,
                )
            valid_from = self._iso_date(self._first_value(
                article_metadata, ("dateDebut", "dateDebutVersion", "dateEffet", "dateDebutApplication")
            ))
            valid_to = self._iso_date(self._first_value(
                article_metadata, ("dateFin", "dateFinVersion", "dateFinApplication")
            ))
            # DATE_VERSION is the primary temporal selector. If the consulted
            # article also exposes explicit validity bounds, they must not
            # contradict the requested date; reject rather than label a
            # contradictory snapshot as applicable.
            if (
                (valid_from is not None and valid_from > effective_date)
                or (valid_to is not None and valid_to < effective_date)
            ):
                logger.warning(
                    "DIKEVIA_DIAGNOSTIC PISTE_GET_ARTICLE_REJECTED_DATE id=%s requested_date=%s valid_from=%s valid_to=%s",
                    article_id, effective_date.isoformat(),
                    valid_from.isoformat() if valid_from else None,
                    valid_to.isoformat() if valid_to else None,
                )
                return None
            excerpt, analysis_excerpt = self._relevant_excerpts(text, query.strip(), (1800, 8000))
            return {
                "source_type": "LEGIFRANCE_API", "source_id": article_id, "article": article_label,
                "article_id": article_id, "source_version_id": article_id,
                "title": f"{returned_code_name or code_name or settings.legifrance_code_name} — {article_label or article_id}",
                "text": text[:20000],
                "excerpt": excerpt,
                "analysis_excerpt": analysis_excerpt,
                "effective_date_requested": effective_date.isoformat(),
                "requested_effective_date": effective_date.isoformat(),
                "valid_from": valid_from.isoformat() if valid_from else None,
                "valid_to": valid_to.isoformat() if valid_to else None,
                "version_status": "IN_FORCE_ON_REQUESTED_DATE",
                # Exact DATE_VERSION and ID verify the response identity. Legal
                # effect requires an independently returned official status.
                "applicability_verified_for_date": _loda_version_status(
                    self._first_value(article_metadata, ("etat", "etatJuridique", "status", "etatArticle"))
                ) == "IN_FORCE",
                "version_key": f"{article_id}:{effective_date.isoformat()}",
                "raw_version_payload": {
                    "requested_date": effective_date.isoformat(),
                    "date_filter": "CODE_DATE/DATE_VERSION",
                    "matching_consulted_id": article_id,
                    "api_method": "/consult/getArticle",
                },
                "official_source": True,
                "source_url": "https://www.legifrance.gouv.fr/",
            }

        if _expected_article_id is not None:
            article_ids = [item for item in article_ids if item == _expected_article_id]
        get_article_calls = len(article_ids)
        consulted = await asyncio.gather(
            *(consult_one_article(article_id) for article_id in article_ids),
        )
        if consulted and all(isinstance(item, LegifranceUnavailable) for item in consulted):
            raise LegifranceUnavailable("Toutes les consultations du code ont échoué.") from consulted[0]
        articles = [article for article in consulted if isinstance(article, dict)]
        logger.warning(
            "DIKEVIA_DIAGNOSTIC PISTE_CODE_SEARCH_COMPLETE result_count=%d get_article_calls=%d",
            len(articles), get_article_calls,
        )
        return articles


connector = LegifranceConnector()
