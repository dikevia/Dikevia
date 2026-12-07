"""Read-only hybrid documentary client for the founder handset.

Not yet wired into /chat/ask. Reuses authenticated Render routes, keeping
PISTE and database credentials off the handset. Remote results are discovery
candidates only; they are not admitted legal evidence by this client.
"""
import json
import re
from datetime import date
from uuid import UUID

import httpx

ORIGIN = "https://dikevia-vector-beta-staging.onrender.com"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
ROUTES = {
    "corpus": "/api/v1/legal/knowledge/search",
    "piste": "/api/v1/legal/legifrance/search",
    "jurisprudence": "/api/v1/legal/jurisprudence/administrative/search",
}


class GatewayUnavailable(RuntimeError):
    """Fixed error codes; no upstream bodies, request URLs or tokens."""


def _header_token(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 16384
            or not re.fullmatch(r"[A-Za-z0-9._~-]+", value)):
        raise ValueError("Invalid authentication token")
    return value


class DocumentaryGateway:
    """Request-scoped client; accepts only the caller's existing OIDC credentials."""

    def __init__(self, *, access_token, id_token, organization_id, transport=None):
        self._headers = {
            "Authorization": "Bearer " + _header_token(access_token),
            "X-OIDC-ID-Token": _header_token(id_token),
            "X-Organization-ID": str(UUID(organization_id)),
            "Accept": "application/json",
            "Cache-Control": "no-store",
        }
        self._transport = transport

    async def _read(self, path, params=None, *, candidate=None):
        try:
            async with httpx.AsyncClient(
                base_url=ORIGIN, headers=self._headers, timeout=httpx.Timeout(15.0),
                follow_redirects=False, trust_env=False, transport=self._transport,
            ) as client:
                method = "POST" if candidate is not None else "GET"
                if candidate is not None and path != "/api/v1/internal/phone-hybrid/verify":
                    raise ValueError("Invalid verification route")
                options = {"json": candidate} if candidate is not None else {}
                async with client.stream(method, path, params=params, **options) as response:
                    if response.status_code in (401, 403):
                        raise GatewayUnavailable("AUTHORIZATION_REQUIRED")
                    if response.status_code == 429:
                        raise GatewayUnavailable("RATE_LIMITED")
                    if response.status_code != 200:
                        raise GatewayUnavailable("UPSTREAM_UNAVAILABLE")
                    body = bytearray()
                    async for chunk in response.aiter_bytes(chunk_size=16384):
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise GatewayUnavailable("RESPONSE_TOO_LARGE")
                        body.extend(chunk)
            result = json.loads(body)
        except (httpx.HTTPError, ValueError, UnicodeError):
            raise GatewayUnavailable("TRANSPORT_OR_FORMAT_ERROR") from None
        if not isinstance(result, dict):
            raise GatewayUnavailable("INVALID_RESPONSE")
        return result

    async def search(self, collection, *, public_query, effective_date, limit=12):
        """Pass only a public documentary query, never raw personal case history.

        The caller is responsible for projecting/redacting personal information
        before invocation. A length check is not an anonymization guarantee.
        """
        if collection not in ROUTES:
            raise ValueError("Unknown documentary collection")
        if not isinstance(public_query, str) or not 2 <= len(public_query.strip()) <= 500:
            raise ValueError("Invalid public query")
        if type(effective_date) is not date or type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("Invalid search date or limit")
        params = {"q": public_query.strip(), "effective_date": effective_date.isoformat()}
        if collection == "corpus":
            params["limit"] = limit
        result = await self._read(ROUTES[collection], params)
        if (result.get("requested_date") != effective_date.isoformat()
                or not isinstance(result.get("results"), list)
                or any(not isinstance(item, dict) for item in result["results"])):
            raise GatewayUnavailable("INVALID_SEARCH_RESPONSE")
        return {"collection": collection, "status": "DISCOVERY_ONLY",
                "requested_date": result["requested_date"],
                "results": result["results"][:limit]}

    async def consult_decision(self, decision_id):
        if not isinstance(decision_id, str) or not re.fullmatch(r"CETATEXT\d{12}", decision_id):
            raise ValueError("Invalid decision identifier")
        result = await self._read(
            "/api/v1/legal/jurisprudence/administrative/" + decision_id
        )
        if (result.get("verification_status") != "TEXTE_INTEGRAL_OFFICIEL_ID_VERIFIE"
                or not isinstance(result.get("decision"), dict)):
            raise GatewayUnavailable("INVALID_DECISION_RESPONSE")
        return {"status": "DISCOVERY_ONLY", "requested_id": decision_id,
                "decision": result["decision"]}

    async def verify_public_pilot(self, *, number, version_id, claim):
        """One public frozen-case verification; never a general Gemini proxy."""
        if number != "2105121" or version_id != "d07a8323-d71f-4277-99ea-4b032ff6f334":
            raise ValueError("Unknown frozen case")
        if (not isinstance(claim, str) or not 12 <= len(claim.strip()) <= 500
                or "\n" in claim or "\r" in claim):
            raise ValueError("Invalid public candidate")
        result = await self._read("/api/v1/internal/phone-hybrid/verify", candidate={
            "number": number, "version_id": version_id, "claim": claim.strip(),
        })
        if (result.get("status") not in {"EVIDENCE_REJECTED", "VERIFIER_UNAVAILABLE",
                "MODEL_SUPPORT_REVIEW_REQUIRED", "ENTAILMENT_NOT_VALIDATED"}
                or result.get("legal_review") != "PENDING"):
            raise GatewayUnavailable("INVALID_VERIFICATION_RESPONSE")
        return {"status": result["status"], "legal_review": "PENDING"}
