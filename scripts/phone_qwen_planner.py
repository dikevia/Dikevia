#!/usr/bin/env python3
"""Native Termux Qwen planner for the existing founder-only remote queue."""
import argparse
import json
import os
import re
import secrets
import subprocess
import time
from urllib.request import Request, build_opener, ProxyHandler
from phone_qwen_collaboration import MODEL, server, chat, NoRedirect

REMOTE = "https://dikevia-vector-beta-staging.onrender.com/api/v1/internal/qwen-planner"
SYSTEM = (
    "Juriste documentaliste FPT. Comprends les faits, négations, sujet et demande. "
    "Propose 1 à 3 requêtes juridiques courtes, distinctes, pertinentes. "
    "N'inclus pas les faits concernant un tiers sauf pertinence. "
    "Ne cherche pas un droit dont une condition est explicitement absente. "
    "Ne donne ni réponse, ni référence inventée, ni données personnelles. "
    "JSON uniquement : {\"queries\":[\"notions juridiques\"]}."
)


def token():
    code = ("from pathlib import Path; import stat; "
            "p=Path.home()/'juris-engine/.render-probe-token'; "
            "assert not p.is_symlink() and p.is_file() and not p.stat().st_mode & 0o077; "
            "print(p.read_text().strip())")
    result = subprocess.run(["proot-distro", "login", "debian", "--", "python3", "-c", code],
                            capture_output=True, text=True, timeout=15)
    value = result.stdout.strip()
    if result.returncode or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise RuntimeError("EXISTING_RENDER_WORKER_TOKEN_REQUIRED")
    return value


def remote(key, endpoint, body=None, *, ready=True):
    if endpoint not in {"claim", "complete"}:
        raise ValueError("INVALID_ENDPOINT")
    suffix = "?ready=false" if endpoint == "claim" and not ready else ""
    req = Request(REMOTE + "/" + endpoint + suffix,
                  data=json.dumps(body).encode() if body is not None else None,
                  headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=3) as response:
        raw = response.read(4097)
    if len(raw) > 4096:
        raise ValueError("RESPONSE_TOO_LARGE")
    return json.loads(raw)


def parse(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {"queries"}:
        raise ValueError("INVALID_PLAN")
    queries = obj["queries"]
    if not isinstance(queries, list) or not 1 <= len(queries) <= 3 or any(
        not isinstance(q, str) or not 8 <= len(q.strip()) <= 180 or
        any(ord(c) < 32 for c in q) for q in queries
    ):
        raise ValueError("INVALID_QUERIES")
    return queries


def run(seconds):
    os.umask(0o077)
    key = token()
    if not MODEL.is_file() or MODEL.stat().st_size != 1280835840:
        raise RuntimeError("MODEL_NOT_INSTALLED")
    local = secrets.token_hex(32)
    command = ["llama-server", "-m", str(MODEL), "--host", "127.0.0.1",
               "--port", "8767", "--api-key", local, "-t", "2", "-c", "1024",
               "-np", "1", "-b", "32", "-ub", "32", "-ngl", "0",
               "--no-warmup", "--reasoning", "off"]
    with server(command, 8767, local, 2600, "qwen_planner", private=True, coexist=True):
        deadline = time.monotonic() + seconds
        connected = False
        failures = 0
        while time.monotonic() + 3 < deadline:
            try:
                job = remote(key, "claim")["job"]
            except (OSError, ValueError, KeyError, TypeError):
                failures += 1
                if failures >= 5:
                    print("QWEN_PLANNER_CONNECTION_FAILED", flush=True)
                    return 1
                time.sleep(1)
                continue
            failures = 0
            if not connected:
                print("QWEN_PLANNER_CONNECTED", flush=True)
                connected = True
            if job is None:
                time.sleep(.5)
                continue
            try:
                if (not isinstance(job, dict) or set(job) != {"id", "question"}
                        or not isinstance(job["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", job["id"])
                        or not isinstance(job["question"], str) or not 1 <= len(job["question"].strip()) <= 500):
                    raise ValueError("INVALID_JOB")
                started = time.monotonic()
                raw, _ = chat(8767, local, SYSTEM, json.dumps({"question": job["question"]},
                              ensure_ascii=False), 72, True)
                response = remote(key, "complete", {"id": job["id"], "queries": parse(raw)})
                print("QWEN_PLAN_ACCEPTED", response.get("accepted") is True,
                      round(time.monotonic() - started, 2), "s", flush=True)
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                print("QWEN_PLAN_UNAVAILABLE_OR_EXPIRED", flush=True)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    if not 60 <= args.seconds <= 14400:
        parser.error("seconds must be 60 to 14400")
    try:
        raise SystemExit(run(args.seconds))
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print("QWEN_START_FAILED", str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
        raise SystemExit(1) from None
