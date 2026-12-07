#!/usr/bin/env python3
"""Serial Gemma/Qwen adapter for the existing founder queues and local router.

Solon is independent. Does not launch, kill or configure any model.
Only loopback inference; existing remote queue authorization is reused.
"""
import argparse
import json
import os
from pathlib import Path
import re
import time
from urllib.request import Request, build_opener, ProxyHandler

import phone_gemma_nlu as gemma
import phone_qwen_planner as qwen

ORIGIN = "http://127.0.0.1:8768"
MODELS = {"gemma-q2", "qwen-2b"}


def router_key():
    path = Path.home() / "dikevia-router/api-key"
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise RuntimeError("PRIVATE_ROUTER_KEY_REQUIRED")
    key = path.read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise RuntimeError("INVALID_ROUTER_KEY")
    return key


def available_mib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def local(key, endpoint, payload=None, timeout=3):
    if endpoint not in ("/v1/models", "/v1/chat/completions"):
        raise ValueError("INVALID_LOCAL_ENDPOINT")
    req = Request(ORIGIN + endpoint,
                  data=json.dumps(payload).encode() if payload is not None else None,
                  headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), gemma.NoRedirect()).open(req, timeout=timeout) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError("LOCAL_RESPONSE_TOO_LARGE")
    return json.loads(raw)


def router_models(key):
    result = local(key, "/v1/models")
    models = result.get("data")
    if not isinstance(models, list) or {m.get("id") for m in models} != MODELS:
        raise ValueError("UNEXPECTED_ROUTER_MODELS")
    return {m["id"]: m.get("status", {}).get("value", "unknown") for m in models}


def qwen_payload(job):
    if (not isinstance(job, dict) or set(job) != {"id", "question"}
            or not isinstance(job["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", job["id"])
            or not isinstance(job["question"], str) or not 1 <= len(job["question"].strip()) <= 500):
        raise ValueError("INVALID_QWEN_JOB")
    return {"model": "qwen-2b", "messages": [
        {"role": "system", "content": qwen.SYSTEM},
        {"role": "user", "content": json.dumps({"question": job["question"]}, ensure_ascii=False)},
    ], "temperature": 0, "max_tokens": 72, "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {"type": "json_object"}}


def handle_qwen(job, key, remote_key):
    payload = qwen_payload(job)
    result = local(key, "/v1/chat/completions", payload, timeout=20)
    choice = result["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError("INCOMPLETE_PLAN")
    queries = qwen.parse(choice["message"]["content"])
    return qwen.remote(remote_key, "complete", {"id": job["id"], "queries": queries})


def handle_gemma(job, key, remote_key):
    question = gemma.question_for_job(job)
    plan = job.get("plan") is True
    payload = gemma.payload(question, plan=plan, personal="question" in job)
    payload["model"] = "gemma-q2"
    result = local(key, "/v1/chat/completions", payload, timeout=12)
    labels = gemma.parse_plan(result) if plan else gemma.parse(result)
    return gemma.remote_call(remote_key, "complete", {"id": job["id"],
                             "labels" if plan else "label": labels})


def run(seconds):
    key = router_key()
    remote_key = qwen.token()
    print("ROUTER_MODELS", router_models(key), flush=True)
    deadline = time.monotonic() + seconds
    connected = set()
    previous_ready = None
    handlers = (("QWEN", qwen.remote, handle_qwen),
                ("GEMMA", gemma.remote_call, handle_gemma))
    while time.monotonic() + 25 < deadline:
        # Report availability even when memory is insufficient, without leasing work.
        for name, claim, handle in handlers:
            memory = available_mib()
            ready = memory >= 2250
            if ready != previous_ready:
                print("ROUTER_MEMORY", "READY" if ready else "PAUSED_LOW_RAM", memory, "Mio", flush=True)
                previous_ready = ready
            try:
                job = claim(remote_key, "claim", ready=ready)["job"]
                if name not in connected:
                    print(name + "_ROUTER_WORKER_CONNECTED", flush=True)
                    connected.add(name)
                if job is not None and not ready:
                    # A legacy server may ignore the readiness parameter. Fail closed.
                    print(name + "_ROUTER_LEASE_WHILE_PAUSED", flush=True)
                    continue
                if job is not None:
                    start = time.monotonic()
                    result = handle(job, key, remote_key)
                    print(name + "_ROUTER_RESULT", result.get("accepted") is True,
                          round(time.monotonic() - start, 2), "s", flush=True)
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                # Never print the remote question, answer or credentials.
                print(name + "_ROUTER_UNAVAILABLE_OR_EXPIRED", flush=True)
                time.sleep(1)
        time.sleep(.4)
    return 0


def self_test():
    assert qwen_payload({"id": "a" * 32, "question": "Question publique"})["model"] == "qwen-2b"
    try:
        qwen_payload({"id": "invalid", "question": "Question publique"})
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid job accepted")
    print("ROUTER_WORKERS_SELF_TEST_OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    elif not 60 <= args.seconds <= 14400:
        parser.error("seconds must be 60 to 14400")
    else:
        try:
            raise SystemExit(run(args.seconds))
        except (OSError, ValueError, RuntimeError) as exc:
            print("ROUTER_WORKERS_START_FAILED", type(exc).__name__, flush=True)
            raise SystemExit(1) from None
