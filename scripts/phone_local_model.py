#!/usr/bin/env python3
"""One local model worker at a time in Debian; no Render polling.

Run from the actual backend checkout. Existing manually started processes are
never stopped. Native Termux Qwen is started separately, after stopping this
worker. Cold model startup and full collaboration still require handset tests.
"""
import argparse
import fcntl
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

from phone_models_supervisor import ROOT, GEMMA_ROOT, commands, existing_process, local_ready

SCRIPTS = Path(__file__).resolve().parent
PORTS = (8765, 8766, 8767)
STOP = False


def stop(_signal, _frame):
    global STOP
    STOP = True


def available_mib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def free(port):
    with socket.socket() as sock:
        sock.settimeout(.5)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def private_token(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise RuntimeError("PRIVATE_TOKEN_REQUIRED")
    value = path.read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{64}", value):
        raise RuntimeError("INVALID_TOKEN_FORMAT")
    return value


def terminate(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def run(model, seconds, *, render=False):
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / ".models-supervisor.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("EXISTING_MODELS_SUPERVISOR_ACTIVE") from None
        return run_locked(model, seconds, render=render)


def run_locked(model, seconds, *, render=False):
    private_token(ROOT / ".render-probe-token" if render else Path.home() / ".dikevia/local-model-token")
    if not local_ready(18000):
        raise RuntimeError("LOCAL_BACKEND_NOT_READY")
    if not all(free(p) for p in PORTS) or existing_process("solon_server.py") or any(
        existing_process("llama-server", required=("--port", str(p))) for p in (8766, 8767)
    ):
        raise RuntimeError("EXISTING_LOCAL_MODEL_ACTIVE")
    configured = commands()
    command = configured[model]
    python = ROOT / ".venv-solon/bin/python"
    if not command or not python.is_file():
        raise RuntimeError("MODEL_NOT_INSTALLED")
    model_path = GEMMA_ROOT / "gemma-4-E2B-it-Q4_0.gguf"
    minimum = max(3000, model_path.stat().st_size // 1048576 + 850) if model == "gemma" else 2200
    current = available_mib()
    print("MEM_AVAILABLE_MIB", current, "MINIMUM", minimum, flush=True)
    if current < minimum:
        raise RuntimeError("RAM_BELOW_PRECAUTION_THRESHOLD")
    token = private_token(ROOT / ".solon-token") if model == "solon" else None
    port = 8765 if model == "solon" else 8766
    script = "phone_gemma_nlu.py" if model == "gemma" else "phone_solon_rag_benchmark.py"
    if not (SCRIPTS / script).is_file():
        raise RuntimeError("LOCAL_WORKER_SCRIPT_MISSING")
    if model == "gemma":
        # Lower CPU parallelism on the phone; no unsupported GPU assumptions.
        command = list(command)
        command[command.index("-t") + 1] = "2"
    worker_command = [str(python), str(SCRIPTS / script), "--seconds", str(seconds)]
    if model == "gemma":
        worker_command.append("--worker")
    env = dict(os.environ, DIKEVIA_PHONE_BACKEND="render" if render else "local",
               DIKEVIA_PHONE_WORKER_HOME=str(ROOT))
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    runtime = worker = None
    try:
        # Keep model prompts out of disk logs.
        runtime = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 90
        while not STOP and time.monotonic() < deadline:
            if runtime.poll() is not None:
                raise RuntimeError("MODEL_EXITED")
            if local_ready(port, token):
                break
            time.sleep(1)
        else:
            return 1
        worker = subprocess.Popen(worker_command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL)
        print("LOCAL_MODEL_WORKER_STARTED", model, flush=True)
        deadline = time.monotonic() + seconds
        while not STOP and time.monotonic() < deadline:
            if runtime.poll() is not None or worker.poll() is not None:
                return worker.returncode if worker.returncode is not None else 1
            if available_mib() < 500:
                print("LOCAL_MODEL_STOP_LOW_RAM", flush=True)
                return 1
            time.sleep(2)
        return 0
    finally:
        terminate(worker)
        terminate(runtime)
        print("LOCAL_MODEL_WORKER_STOPPED", model, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=("gemma", "solon"))
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--render", action="store_true", help="Use existing remote orchestration queues")
    args = parser.parse_args()
    if not 30 <= args.seconds <= 14400:
        parser.error("seconds must be 30 to 14400")
    try:
        sys.exit(run(args.model, args.seconds, render=args.render))
    except (OSError, RuntimeError) as exc:
        print(str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__, file=sys.stderr)
        sys.exit(1)
