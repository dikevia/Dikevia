#!/usr/bin/env python3
"""Collect genuine Juris answers for the 100 FPT benchmark cases.

This runner cannot impersonate a user. Requires an explicitly authorized,
existing Auth0 session (access token, ID token and tenant organization).
No credentials are stored in the output or logged. Stop on quota/rate limits.
A response is NOT a legal validation. Scoring remains human-reviewed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fpt_benchmark import prepare_review, validate_dataset

S24_LOOPBACK_URL = "http://127.0.0.1:18000"
DEFAULT_URL = "https://dikevia-vector-beta-staging.onrender.com"
DEFAULT_DATASET = (
    Path(__file__).resolve().parents[1]
    / "docs" / "quality" / "fpt_chatbot_eval_v1.json"
)
HALT_HTTP_CODES = frozenset({401, 402, 403, 429})
MAX_RESPONSE_BYTES = 2_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def require_safe_base_url(url: str) -> str:
    # The Termux backend is a fixed loopback listener. Use direct transport
    # here, including when a proxy is configured for other HTTP requests.
    if url in {S24_LOOPBACK_URL, S24_LOOPBACK_URL + "/"}:
        return S24_LOOPBACK_URL
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username or parsed.password
        or parsed.query or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Utilisez une origine HTTPS sans identifiants ou l’adresse loopback exacte du backend S24.")
    return url.rstrip("/")


def build_request(
    base_url: str,
    question: str,
    access_token: str,
    id_token: str,
    organization_id: str,
) -> urllib.request.Request:
    body = {
        "question": question,
        "public_service": "FPT",
        "supports_conditional_status": True,
        "employer": "NATIONAL",
    }
    return urllib.request.Request(
        require_safe_base_url(base_url) + "/api/v1/chat/ask",
        method="POST",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": "Bearer " + access_token,
            "X-OIDC-ID-Token": id_token,
            "X-Organization-ID": organization_id,
        },
    )


def request_answer(
    request: urllib.request.Request, *, timeout: float = 75.0,
) -> tuple[int, dict]:
    local = urlparse(request.full_url).netloc == "127.0.0.1:18000"
    proxy = [urllib.request.ProxyHandler({})] if local else []
    opener = urllib.request.build_opener(*proxy, NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read(MAX_RESPONSE_BYTES + 1)
            if len(payload) > MAX_RESPONSE_BYTES:
                raise ValueError("Réponse serveur trop volumineuse.")
            result = json.loads(payload)
            if not isinstance(result, dict):
                raise ValueError("Réponse Juris non structurée.")
            return response.status, result
    except urllib.error.HTTPError as error:
        # Never log headers, tokens or server error bodies that might
        # include confidential data.
        return error.code, {"detail": "HTTP " + str(error.code)}


def read_previous(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    stored: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("Lignes de résultats invalides.")
        identifier = row.get("id")
        if not isinstance(identifier, str) or not identifier:
            raise ValueError("Identifiant de résultat invalide.")
        if identifier in stored:
            raise ValueError("Résultats déjà enregistrés avec identifiant en doublon : " + str(identifier))
        stored[identifier] = row
    return stored


def contains_private_source(sources: list) -> bool:
    return any(
        not isinstance(source, dict)
        or source.get("source_type") in ("LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT", "PERSONAL_DOCUMENT")
        or source.get("transfer_status") == "TRANSMITTED_FOR_THIS_REQUEST"
        or source.get("private_test_only")
        or source.get("reference_role") == "FOUNDER_PRIVATE_DOCUMENTARY_ONLY"
        or source.get("source_key") == "PRIVATE_BIP"
        or source.get("source_type") == "PRIVATE_BIP"
        or (isinstance(source.get("raw_metadata"), dict) and source["raw_metadata"].get("private_test_only"))
        for source in sources
    )


def record_answer(case_id: str, question: str, payload: dict, elapsed_ms: int) -> dict:
    status = payload.get("verification_status")
    if not isinstance(status, str) or status not in {
        "VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE",
    }:
        raise ValueError("Statut de vérification inattendu.")
    answer = payload.get("answer")
    sources = payload.get("sources")
    if not isinstance(answer, str) or not isinstance(sources, list):
        raise ValueError("Réponse ou références manquantes.")
    if contains_private_source(sources):
        raise ValueError("Une source privée empêche l’export de cette réponse.")
    deadline_exceeded = payload.get("deadline_exceeded")
    if type(deadline_exceeded) is not bool:
        raise ValueError("Indicateur de délai absent ou invalide.")
    return {
        "id": case_id,
        "question": question,
        "answer": answer,
        "sources": sources,
        "verification_status": status,
        "revision": payload["revision"],
        "deadline_exceeded": deadline_exceeded,
        "retrieval_mode": payload.get("retrieval_mode"),
        "answer_model": payload.get("answer_model"),
        "request_id": str(payload.get("request_id") or ""),
        "elapsed_ms": elapsed_ms,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        # Deliberately omit conversation_id, authentication and private identity.
        # The sample questions are public and have no uploaded document.
    }


def run(
    *, dataset_path: str, output: Path, base_url: str, expected_revision: str,
    access_token: str, id_token: str, organization_id: str,
    max_requests: int = 100, delay_seconds: float = 2.0,
    request_func=request_answer,
) -> dict:
    if not all((access_token, id_token, organization_id)):
        raise ValueError("Session Auth0 autorisée et organisation requises.")
    base_url = require_safe_base_url(base_url)
    if not re.fullmatch(r"[a-f0-9]{40}", expected_revision):
        raise ValueError("Le SHA Git attendu doit contenir 40 caractères hexadécimaux.")
    if not 1 <= max_requests <= 100:
        raise ValueError("max_requests doit être entre 1 et 100.")
    if delay_seconds < 0:
        raise ValueError("delay_seconds ne peut pas être négatif.")
    questions = validate_dataset(dataset_path)
    stored = read_previous(output)
    case_texts = {question["id"]: question["question"] for question in questions}
    if any(
        case_id not in case_texts or row.get("question") != case_texts[case_id]
        or row.get("revision") != expected_revision or type(row.get("deadline_exceeded")) is not bool
        or not isinstance(row.get("sources"), list) or contains_private_source(row["sources"])
        for case_id, row in stored.items()
    ):
        raise ValueError("Résultats existants incompatibles avec le jeu ou la révision attendue.")
    try:
        ready_status, ready = request_func(urllib.request.Request(base_url + "/ready"))
    except (TimeoutError, urllib.error.URLError, ValueError) as exc:
        raise ValueError("Contrôle de la révision du service indisponible.") from exc
    if ready_status != 200 or ready.get("status") != "ready" or ready.get("revision") != expected_revision:
        raise ValueError("La révision du service ne correspond pas au SHA attendu.")
    output.parent.mkdir(parents=True, exist_ok=True)
    successes = 0
    failures: list[dict] = []
    halted = None
    with open(output, "a", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
        os.fchmod(handle.fileno(), 0o600)
        for case in questions:
            if successes >= max_requests:
                break
            case_id = case["id"]
            if case_id in stored:
                continue
            request = build_request(
                base_url, case["question"], access_token, id_token,
                organization_id,
            )
            started = time.monotonic()
            try:
                status, payload = request_func(request)
                if status in HALT_HTTP_CODES:
                    halted = "AUTH_OR_QUOTA_HTTP_" + str(status)
                    failures.append({"id": case_id, "error": halted})
                    break
                if status < 200 or status >= 300:
                    failures.append({"id": case_id, "error": "HTTP_" + str(status)})
                    # Stop after the first unexpected server failure rather
                    # than trigger 99 additional potentially billable calls.
                    halted = "SERVER_HTTP_" + str(status)
                    break
                if payload.get("revision") != expected_revision:
                    halted = "RESPONSE_REVISION_MISMATCH"
                    failures.append({"id": case_id, "error": halted})
                    break
                record = record_answer(
                    case_id, case["question"], payload,
                    round((time.monotonic() - started) * 1000),
                )
            except (TimeoutError, urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
                halted = "REQUEST_FAILURE_" + type(exc).__name__
                failures.append({"id": case_id, "error": halted})
                break
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            stored[case_id] = record
            successes += 1
            if successes < max_requests and delay_seconds:
                time.sleep(delay_seconds)
    durations = sorted(
        row["elapsed_ms"] for row in stored.values()
        if type(row.get("elapsed_ms")) is int and row["elapsed_ms"] >= 0
    )
    count = len(durations)
    latency = {"sample_count": count, "p50_ms": None, "p95_ms": None}
    if count:
        latency["p50_ms"] = durations[(50 * count + 99) // 100 - 1]
        latency["p95_ms"] = durations[(95 * count + 99) // 100 - 1]
    # No score is calculated: response collection and legal validation are
    # separate, with a mandatory human reviewer for every case.
    return {
        "benchmark": "FPT_Juridique",
        "cases_total": len(questions),
        "revision": expected_revision,
        "server_deadlines_exceeded": sum(row["deadline_exceeded"] for row in stored.values()),
        "real_responses_collected": len(stored),
        "requests_added_this_run": successes,
        "cases_remaining": len(questions) - len(stored),
        "halted_reason": halted,
        "failures": failures,
        "response_latency": latency,
        "legal_reliability_percentage": None,
        "legal_validation": "HUMAN_REVIEW_NOT_PERFORMED",
        "output_path": str(output),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--out", required=True, help="Fichier JSONL local, privé, des réponses réelles.")
    parser.add_argument("--api", default=DEFAULT_URL)
    parser.add_argument("--expected-revision", required=True, help="SHA Git complet du déploiement à évaluer.")
    parser.add_argument("--max-requests", type=int, default=100)
    parser.add_argument("--delay-seconds", type=float, default=2.0)
    parser.add_argument("--reference", help="Référentiel séparé, jamais envoyé à Juris.")
    parser.add_argument("--review-out", help="Grille de rapprochement automatique, même si la collecte est partielle.")
    args = parser.parse_args()
    if bool(args.reference) != bool(args.review_out):
        parser.error("--reference et --review-out doivent être fournis ensemble.")
    os.umask(0o077)
    access = os.environ.get("DIKEVIA_BENCHMARK_ACCESS_TOKEN", "")
    identity = os.environ.get("DIKEVIA_BENCHMARK_ID_TOKEN", "")
    org = os.environ.get("DIKEVIA_BENCHMARK_ORGANIZATION_ID", "")
    try:
        if args.reference:
            if len({Path(p).resolve() for p in (args.dataset, args.reference, args.out, args.review_out)}) != 4:
                raise ValueError("Les fichiers de collecte et de revue doivent être distincts.")
            questions = validate_dataset(args.dataset)
            reference = validate_dataset(args.reference)
            if [(q["id"], q["question"]) for q in questions] != [(q["id"], q["question"]) for q in reference]:
                raise ValueError("Questions et référentiel incompatibles.")
        summary = run(
            dataset_path=args.dataset, output=Path(args.out),
            base_url=args.api, expected_revision=args.expected_revision, access_token=access,
            id_token=identity, organization_id=org,
            max_requests=args.max_requests,
            delay_seconds=args.delay_seconds,
        )
        if args.reference and summary["real_responses_collected"]:
            review_path = Path(args.review_out)
            review_path.parent.mkdir(parents=True, exist_ok=True)
            if review_path.exists():
                review_path.chmod(0o600)
            prepare_review(args.reference, args.out, args.review_out, allow_partial=True)
            summary["review_output"] = args.review_out
    except ValueError as exc:
        # Deliberately generic: exceptions can otherwise expose confidential
        # fields injected by a malformed environment.
        print("Impossible d'exécuter : configuration ou entrée invalide.", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if not summary["halted_reason"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
