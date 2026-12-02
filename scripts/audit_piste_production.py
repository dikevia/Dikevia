#!/usr/bin/env python3
"""Read-only production PISTE check. Reports public identifiers and transport status."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import date

import httpx

from app.jurisprudence import AdministrativeCaseLawConnector
from app.legifrance import LegifranceConnector


async def _probe(name, operation) -> dict:
    try:
        identifiers = await asyncio.wait_for(operation(), timeout=20)
    except TimeoutError:
        return {"probe": name, "status": "TIMEOUT"}
    except Exception as exc:
        # Never echo exception messages, request URLs, headers or returned content.
        cause = exc
        http_status = None
        while cause is not None:
            if isinstance(cause, httpx.HTTPStatusError):
                http_status = cause.response.status_code
                break
            cause = cause.__cause__
        return {
            "probe": name, "status": "ERROR", "http_status": http_status,
            "error_type": type(exc).__name__,
        }
    return {"probe": name, "status": "PASS" if identifiers else "NO_VERIFIED_RESULT", "identifiers": identifiers}


async def audit(connector: LegifranceConnector, requested_date: date) -> dict:
    if connector.environment != "production":
        return {"status": "BLOCKED_WRONG_ENVIRONMENT", "probes": []}
    if not connector.configured:
        return {"status": "BLOCKED_NO_PRODUCTION_CREDENTIALS", "probes": []}

    async def oauth():
        await connector._get_token()
        return ["oauth_token_received"]

    async def code(reference, code_name=None):
        rows = await connector.search_code_articles(f"article {reference}", requested_date, code_name=code_name)
        def normalize(value):
            return re.sub(r"[^A-Z0-9-]", "", str(value or "").upper())

        return [
            row["source_id"] for row in rows
            if re.fullmatch(r"LEGIARTI\d{12}", str(row.get("source_id") or ""))
            and normalize(row.get("article")) == normalize(reference)
            and row.get("version_status") == "IN_FORCE_ON_REQUESTED_DATE" and row.get("text")
        ]

    async def loda(kind, number):
        rows = await connector.search_regulatory_texts(f"{kind} n° {number}", requested_date, limit=3)
        return [
            row["source_id"] for row in rows
            if re.fullmatch(r"LEGITEXT\d{12}", str(row.get("source_id") or ""))
            and row.get("official_number") == number
            and row.get("source_status") == "OFFICIAL_TEXT_ID_VERIFIED"
            and len(row.get("full_text") or "") >= 80
        ]

    cetat = AdministrativeCaseLawConnector(connector)

    async def case_law():
        hits = await cetat.search("fonction publique territoriale agent public", requested_date)
        if not hits:
            return []
        identifier = hits[0]["source_id"]
        result = await cetat.consult(identifier)
        if result.get("source_id") == identifier and result.get("full_text_retrieved") and len(result.get("text") or "") >= 80:
            return [identifier]
        return []

    token_probe = await _probe("OAUTH", oauth)
    report = [token_probe]
    if token_probe["status"] == "PASS":
        for name, operation in (
            ("CGFP", lambda: code("L822-22")),
            ("CODE_CIVIL", lambda: code("1217", "Code civil")),
            ("LODA_LOI", lambda: loda("loi", "2019-828")),
            ("LODA_DECRET", lambda: loda("décret", "2002-60")),
            ("CETAT_SEARCH_AND_CONSULT", case_law),
        ):
            report.append(await _probe(name, operation))
    return {
        "status": "PASS" if all(item["status"] == "PASS" for item in report) else "FAIL",
        "environment": "production", "as_of": requested_date.isoformat(), "probes": report,
    }


if __name__ == "__main__":
    report = asyncio.run(audit(LegifranceConnector(), date.today()))
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(1 if report["status"] == "FAIL" else 0)
