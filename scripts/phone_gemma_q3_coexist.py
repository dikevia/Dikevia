#!/usr/bin/env python3
"""Public-only Gemma Q3 smoke test alongside an existing Solon process."""
import argparse
import os
from pathlib import Path
import secrets
import shutil
import sys
import time

from phone_qwen_collaboration import chat, mem, server

GEMMA_Q3 = Path.home() / "models/gemma-4-E2B-it-Q3_K.gguf"
MIN_AVAILABLE_MIB = 2500
GEMMA_PORT = 8766


def command(binary, model, key):
    return [binary, "-m", str(model), "--host", "127.0.0.1",
            "--port", str(GEMMA_PORT), "--api-key", key, "-t", "2",
            "-c", "256", "-np", "1", "-b", "16", "-ub", "16", "-ngl", "0",
            "--no-warmup", "--no-repack"]


def run(model):
    os.umask(0o077)
    binary = shutil.which("llama-server")
    if binary is None or not model.is_file() or model.name != GEMMA_Q3.name:
        raise RuntimeError("EXISTING_GEMMA_Q3_OR_SERVER_NOT_FOUND")
    key = secrets.token_hex(32)
    started = time.monotonic()
    with server(command(binary, model, key), GEMMA_PORT, key, MIN_AVAILABLE_MIB,
                "gemma_q3", private=True, coexist=True):
        print("GEMMA_Q3_READY", "MEM_AVAILABLE_MIB", mem(), flush=True)
        for label in ("COLD", "WARM"):
            tick = time.monotonic()
            reply, _ = chat(GEMMA_PORT, key,
                            "Reformule la question en français en une phrase courte, sans y répondre.",
                            "Puis-je consulter mon dossier disciplinaire ?", limit=32)
            if not isinstance(reply, str) or not reply.strip():
                raise RuntimeError("EMPTY_GEMMA_REPLY")
            print("GEMMA_Q3_COMPLETED", label, round(time.monotonic() - tick, 2),
                  "s", "MEM_AVAILABLE_MIB", mem(), flush=True)
    print("GEMMA_Q3_PROBE_FINISHED", round(time.monotonic() - started, 2), "s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=GEMMA_Q3,
                        help="Existing Gemma Q3 GGUF; nothing is downloaded.")
    try:
        run(parser.parse_args().model.expanduser())
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, IndexError) as exc:
        # Never print the API key, command line or provider response.
        print("GEMMA_Q3_PROBE_FAILED", str(exc) if isinstance(exc, RuntimeError)
              else type(exc).__name__, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
