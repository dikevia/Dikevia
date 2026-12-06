#!/usr/bin/env python3
"""Start only the installed local Juris models and workers in Debian.

No downloads, secrets on the command line, public listeners or new dependencies.
The supervisor owns only the children it starts; existing manual processes are
left alone. A lock makes repeated Android launches idempotent.
"""
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.request import Request, ProxyHandler, HTTPRedirectHandler, build_opener

ROOT = Path.home() / "juris-engine"
GEMMA_ROOT = Path.home() / "juris-local-models" / "gemma4-e2b"
MAX_SESSION_SECONDS = 14400
POLL_SECONDS = 5
RESTART_DELAY = 30
STOP = False


def stop(_signum, _frame):
    global STOP
    STOP = True


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def local_ready(port, token=None):
    try:
        headers = {"Authorization": "Bearer " + token} if token else {}
        req = Request(f"http://127.0.0.1:{port}/health", headers=headers)
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=1) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


def existing_process(name, *, required=()):
    """Avoid duplicating manually launched local processes, including warmup."""
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
            args = [os.fsdecode(arg) for arg in args if arg]
        except OSError:
            continue
        if any(Path(arg).name == name for arg in args) and all(arg in args for arg in required):
            return True
    return False


def commands():
    python = ROOT / ".venv-solon" / "bin" / "python"
    servers = sorted(GEMMA_ROOT.glob("runtime-b13029/**/llama-server"))
    server = next((p for p in servers if p.is_file() and os.access(p, os.X_OK)), None)
    model = GEMMA_ROOT / "gemma-4-E2B-it-Q4_0.gguf"
    gemma = ([str(server), "-m", str(model), "--host", "127.0.0.1",
              "--port", "8766", "-c", "1024", "-np", "1", "-t", "4", "-ngl", "0",
              "--flash-attn", "off"] if server and model.is_file() else None)
    solon = [str(python), str(ROOT / "solon_server.py")] if python.is_file() and (ROOT / "solon_server.py").is_file() else None
    gemma_worker = [str(python), str(ROOT / "phone_gemma_nlu.py"), "--worker", "--seconds", "14400"] if python.is_file() and (ROOT / "phone_gemma_nlu.py").is_file() else None
    solon_worker = [str(python), str(ROOT / "phone_solon_rag_benchmark.py"), "--seconds", "14400"] if python.is_file() and (ROOT / "phone_solon_rag_benchmark.py").is_file() else None
    return {"gemma": gemma, "solon": solon, "gemma_worker": gemma_worker, "solon_worker": solon_worker}


def run():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / ".models-supervisor.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("JURIS_MODELS_ALREADY_SUPERVISED", flush=True)
            return 0
        return supervise()


def supervise():
    configured = commands()
    try:
        solon_token = (ROOT / ".solon-token").read_text().strip()
    except OSError:
        solon_token = None
    remote_ready = (ROOT / ".render-probe-token").is_file()
    children = {}
    attempted = {}
    started = time.monotonic()
    deadline = started + MAX_SESSION_SECONDS
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def launch(key, name, required=()):
        if not configured[key]:
            return
        proc = children.get(key)
        if proc and proc.poll() is None:
            return
        if existing_process(name, required=required):
            return
        now = time.monotonic()
        if now - attempted.get(key, float("-inf")) < RESTART_DELAY:
            return
        attempted[key] = now
        try:
            # One bounded log per launch, protected by umask; no token printed.
            with (ROOT / f".{key}-startup.log").open("w") as log:
                children[key] = subprocess.Popen(configured[key], cwd=ROOT, stdin=subprocess.DEVNULL,
                                                 stdout=log, stderr=subprocess.STDOUT)
            print("JURIS_STARTED", key, flush=True)
        except OSError:
            print("JURIS_START_FAILED", key, flush=True)

    print("JURIS_MODELS_SUPERVISOR_STARTED", flush=True)
    try:
        while not STOP and time.monotonic() < deadline:
            solon_ready = bool(solon_token) and local_ready(8765, solon_token)
            gemma_ready = local_ready(8766)
            # Load sequentially to limit peak memory during model startup.
            # If one model is already running, do not reload it.
            if not gemma_ready:
                launch("gemma", "llama-server", ("--port", "8766"))
            if not solon_ready and (gemma_ready or not configured["gemma"] or time.monotonic() - started >= 90):
                launch("solon", "solon_server.py")
            if remote_ready and gemma_ready:
                launch("gemma_worker", "phone_gemma_nlu.py", ("--worker",))
            if remote_ready and solon_ready:
                launch("solon_worker", "phone_solon_rag_benchmark.py")
            time.sleep(POLL_SECONDS)
    finally:
        # Stop only processes started by this session, workers first.
        for key in ("gemma_worker", "solon_worker", "solon", "gemma"):
            proc = children.get(key)
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        print("JURIS_MODELS_SUPERVISOR_STOPPED", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(run())
