#!/usr/bin/env python3
"""Local public-fixture classification smoke test; no credentials or private questions."""
import argparse
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, ProxyHandler, build_opener

URL = "http://127.0.0.1:8766/v1/chat/completions"
REMOTE = "https://dikevia-vector-beta-staging.onrender.com/api/v1/internal/gemma-nlu"
LABELS = {
    "WORKING_TIME": "heures supplémentaires, temps de travail, temps partiel",
    "DISCIPLINE": "sanctions, procédure disciplinaire",
    "UNION_RIGHTS": "droits syndicaux, comité social territorial (CST), formation spécialisée",
    "HARASSMENT_AND_PROTECTION": "protection fonctionnelle, harcèlement",
    "UNCLASSIFIED": "autre sujet ou incertitude",
}
CASES = (
    ("Mon employeur refuse de payer mes heures supplémentaires.", "WORKING_TIME"),
    ("On envisage de me sanctionner sans me laisser consulter mon dossier.", "DISCIPLINE"),
    ("Les élus du CST peuvent-ils recevoir les documents avant la réunion ?", "UNION_RIGHTS"),
    ("Un agent demande la protection fonctionnelle après des menaces.", "HARASSMENT_AND_PROTECTION"),
    ("Quelles sont les règles du temps partiel dans la fonction publique territoriale ?", "WORKING_TIME"),
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def payload(question):
    if question not in {q for q, _ in CASES}:
        raise ValueError("Public fixtures only")
    return {
        "messages": [
            {"role": "system", "content": "Classification en droit de la fonction publique territoriale française. Choisis uniquement un code de la liste, sans explication ni conseil : " + "; ".join(f"{k}: {v}" for k, v in LABELS.items())},
            {"role": "user", "content": re.sub(r"\bCST\b", "comité social territorial (CST)", question)},
        ],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0,
        "max_tokens": 24,
        "stream": False,
    }


def parse(result):
    choice = result["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError("Incomplete output")
    content = choice["message"]["content"]
    if not isinstance(content, str) or content.strip() not in LABELS:
        raise ValueError("Invalid label")
    return content.strip()


def classify(question, timeout=20):
    req = Request(URL, data=json.dumps(payload(question)).encode(), headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
        raw = response.read(32769)
    if len(raw) > 32768:
        raise ValueError("Response too large")
    return parse(json.loads(raw))


def smoke():
    correct = 0
    for i, (question, expected) in enumerate(CASES, 1):
        started = time.monotonic()
        try:
            actual = classify(question)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            actual = "ERROR_" + type(exc).__name__
        correct += actual == expected
        print(f"CAS {i}: {actual} / attendu {expected} | {time.monotonic()-started:.2f} s", flush=True)
    print(f"GEMMA_NLU_SMOKE {correct}/{len(CASES)}", flush=True)
    return 0 if correct == len(CASES) else 1


def remote_call(token, endpoint, data=None, timeout=3):
    if endpoint not in ("claim", "complete"):
        raise ValueError("Invalid endpoint")
    raw = json.dumps(data).encode() if data is not None else None
    req = Request(REMOTE + "/" + endpoint, data=raw, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json",
    })
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
        raw = response.read(4097)
    if len(raw) > 4096:
        raise ValueError("Response too large")
    return json.loads(raw)


def question_for_job(job):
    if not isinstance(job, dict) or set(job) != {"id", "case"}:
        raise ValueError("Invalid job")
    if not isinstance(job["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", job["id"]):
        raise ValueError("Invalid job ID")
    if type(job["case"]) is not int or not 0 <= job["case"] < len(CASES):
        raise ValueError("Invalid case")
    return CASES[job["case"]][0]


def run_worker(seconds):
    token = (Path(__file__).resolve().parent / ".render-probe-token").read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid token format")
    deadline = time.monotonic() + seconds
    failures = completed = 0
    connected = False
    while time.monotonic() < deadline:
        try:
            job = remote_call(token, "claim", timeout=min(3, deadline - time.monotonic()))["job"]
        except HTTPError as exc:
            if exc.code not in (408, 500, 502, 503, 504):
                print("GEMMA_WORKER_HTTP_ERROR", exc.code, flush=True)
                return 1
            job = None
            failures += 1
        except OSError:
            job = None
            failures += 1
        else:
            failures = 0
            if not connected:
                print("GEMMA_WORKER_CONNECTED", flush=True)
                connected = True
        if failures >= 5:
            print("GEMMA_WORKER_CONNECTION_FAILED", flush=True)
            return 1
        if job is None:
            time.sleep(min(2, 0.4 * 2 ** failures, max(0, deadline - time.monotonic())))
            continue
        question = question_for_job(job)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        started = time.monotonic()
        try:
            label = classify(question, timeout=min(12, remaining))
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            print("GEMMA_LOCAL_ERROR", type(exc).__name__, flush=True)
            continue
        print("GEMMA_LOCAL_OK", label, round((time.monotonic() - started) * 1000), "ms", flush=True)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            result = remote_call(token, "complete", {"id": job["id"], "label": label}, timeout=min(2, remaining))
        except (OSError, ValueError):
            print("GEMMA_RESULT_UNCONFIRMED", flush=True)
            continue
        if result.get("accepted") is True:
            completed += 1
            print("GEMMA_TASK_COMPLETED", completed, flush=True)
    print("GEMMA_WORKER_STOPPED", completed, flush=True)
    return 0


def duration_seconds(value):
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("Durée entière requise.") from None
    if not 30 <= seconds <= 14400:
        raise argparse.ArgumentTypeError("Durée comprise entre 30 et 14400 secondes.")
    return seconds


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--seconds", type=duration_seconds, default=180)
    args = parser.parse_args()
    return run_worker(args.seconds) if args.worker else smoke()


if __name__ == "__main__":
    raise SystemExit(main())
