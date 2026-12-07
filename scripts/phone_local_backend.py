#!/usr/bin/env python3
"""Local-only backend bootstrap, executed inside the installed Debian proot.

Does not deploy Render, modify Neon schema, import documents, or reveal secrets.
--check is read-only. --prepare explicitly installs a separate backend checkout.
--serve uses a private, already configured environment and one loopback worker.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import secrets
import re
import socket
import stat
import subprocess
import sys

HOME = Path.home()
DEFAULT_ROOT = HOME / "dikevia-backend"
ENV_DEFAULT = HOME / ".dikevia" / "backend.env"
PORT = 18000
REQUIRED = ("DATABASE_URL", "OIDC_ISSUER", "OIDC_AUDIENCE", "OIDC_JWKS_URL",
            "OIDC_NATIVE_CLIENT_ID", "LEGAL_CORPUS_INGEST_DATABASE_URL",
            "PLATFORM_ADMIN_DATABASE_URL")
PROVIDER_GROUPS = {
    "PISTE": ("LEGIFRANCE_CLIENT_ID", "LEGIFRANCE_CLIENT_SECRET"),
    "GEMINI": ("AI_API_BASE_URL", "AI_API_KEY", "AI_MODEL"),
}
DEPENDENCIES = ("fastapi", "uvicorn", "asyncpg", "pydantic_settings", "dotenv")


def find_checkout(explicit=None):
    if explicit:
        return explicit.expanduser().resolve()
    for root in (DEFAULT_ROOT, HOME / "juris-engine", HOME / "Dikevia", HOME / "dikevia"):
        if (root / "backend/app/main.py").is_file() and (root / "frontend").is_dir():
            return root
    return DEFAULT_ROOT


def private_env(root, explicit=None):
    choices = (explicit.expanduser(),) if explicit else (
        ENV_DEFAULT, root / ".env", HOME / "juris-engine/.env",
    )
    for path in choices:
        if path.is_file() and not path.is_symlink():
            mode = stat.S_IMODE(path.stat().st_mode)
            if mode & 0o077:
                raise RuntimeError("PRIVATE_ENV_PERMISSIONS_REQUIRED:" + str(path))
            return path
    return None


def interpreter(root):
    for p in (root / ".venv/bin/python", root / "backend/.venv/bin/python",
              HOME / "juris-engine/.venv/bin/python"):
        if p.is_file():
            return p
    return None


def check_dependencies(python):
    if python is None:
        return False
    cmd = [str(python), "-c", "import " + ", ".join(DEPENDENCIES)]
    return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=20).returncode == 0


def port_free():
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", PORT))
        except OSError:
            return False
    return True


def available_mib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def check(root, env_path):
    python = interpreter(root)
    result = {
        "backend_checkout": str(root),
        "backend_present": (root / "backend/app/main.py").is_file(),
        "frontend_present": (root / "frontend/index.html").is_file(),
        "venv_present": python is not None,
        "core_dependencies_ready": check_dependencies(python),
        "private_env_present": env_path is not None,
        "private_env_path": str(env_path or ENV_DEFAULT),
        "loopback_port_free": port_free(),
        "available_ram_mib": available_mib(),
    }
    # The dotenv parser runs only in the backend venv. Print key names, never values.
    if env_path and result["core_dependencies_ready"]:
        script = ("import json,sys; from dotenv import dotenv_values; "
                  "v=dotenv_values(sys.argv[1]); "
                  "print(json.dumps(sorted(k for k,x in v.items() if isinstance(x,str) and x.strip())))")
        completed = subprocess.run([str(python), "-c", script, str(env_path)],
                                   capture_output=True, text=True, timeout=20)
        if completed.returncode:
            raise RuntimeError("ENV_PARSE_FAILED")
        keys = set(json.loads(completed.stdout))
        result["missing_core_keys"] = sorted(set(REQUIRED) - keys)
        result["provider_keys_present"] = {
            k: all(x in keys for x in group) for k, group in PROVIDER_GROUPS.items()
        }
        if not result["provider_keys_present"]["PISTE"]:
            result["provider_keys_present"]["PISTE"] = {"PISTE_CLIENT_ID", "PISTE_CLIENT_SECRET"} <= keys
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return result


def prepare(root):
    # Never overwrite the existing model folder or modify a dirty checkout.
    if not (root / "backend/app/main.py").is_file():
        if root.exists():
            raise RuntimeError("CHECKOUT_TARGET_EXISTS; choose an empty new path")
        if not shutil.which("git"):
            raise RuntimeError("GIT_MISSING")
        if shutil.disk_usage(HOME).free < 3 * 1024**3:
            raise RuntimeError("FREE_DISK_BELOW_3_GIB")
        subprocess.run(["git", "clone", "--depth=1", "--filter=blob:none", "--sparse",
                        "--single-branch", "--branch", "main",
                        "https://github.com/dikevia/Dikevia.git", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "sparse-checkout", "set",
                        "backend", "frontend", "corpus_national/index", "database", "scripts"],
                       check=True)
    python = root / ".venv/bin/python"
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)
    subprocess.run([str(python), "-m", "pip", "install", "--no-cache-dir",
                    "-r", str(root / "backend/requirements.txt")], check=True)


def local_tokens():
    folder = HOME / ".dikevia"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or stat.S_IMODE(folder.stat().st_mode) & 0o077:
        raise RuntimeError("PRIVATE_CONFIG_DIRECTORY_REQUIRED")
    result = {}
    for key, name in (("JURIS_SOLON_PROBE_TOKEN", "local-model-token"),
                      ("JURIS_QWEN_OBSERVATION_TOKEN", "local-qwen-token")):
        path = folder / name
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as handle:
                handle.write(secrets.token_hex(32) + "\n")
        if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600:
            raise RuntimeError("PRIVATE_MODEL_TOKEN_REQUIRED")
        value = path.read_text().strip()
        if not re.fullmatch(r"[a-f0-9]{64}", value):
            raise RuntimeError("INVALID_MODEL_TOKEN")
        result[key] = value
    return result


def serve(root, env_path):
    result = check(root, env_path)
    if not (result["backend_present"] and result["frontend_present"]
            and result["core_dependencies_ready"] and result["private_env_present"]
            and result["loopback_port_free"] and not result.get("missing_core_keys", REQUIRED)):
        raise RuntimeError("LOCAL_BACKEND_PREREQUISITES_NOT_MET")
    if result["available_ram_mib"] < 1000:
        raise RuntimeError("RAM_BELOW_BACKEND_PRECAUTION_THRESHOLD")
    python = interpreter(root)
    # Keep the existing authentication, roles, RLS and validation logic.
    # No shell sourcing, no secrets in argv, no external listener, no access logs.
    env = dict(os.environ)
    env.update(PYTHONPATH=str(root / "backend"), DEBUG="false",
               CIG_PRIVATE_TEST_INGEST_ON_STARTUP="0", STARTUP_EXTERNAL_DIAGNOSTICS_ENABLED="false")
    if os.environ.get("DIKEVIA_LOCAL_MODELS") == "1":
        # Separate local worker tokens; never reuse cloud probe credentials.
        env.update(local_tokens())
        env.update(JURIS_GEMMA_NLU_BENCHMARK_ENABLED="true",
                   JURIS_SOLON_RAG_BENCHMARK_ENABLED="true",
                   JURIS_QWEN_OBSERVATION_ENABLED="true",
                   JURIS_SOLON_PROBE_ENABLED="false",
                   JURIS_SOLON_QUEUE_PROBE_ENABLED="false")
    else:
        env.update(JURIS_GEMMA_NLU_BENCHMARK_ENABLED="false",
                   JURIS_SOLON_RAG_BENCHMARK_ENABLED="false",
                   JURIS_QWEN_OBSERVATION_ENABLED="false",
                   JURIS_SOLON_PROBE_ENABLED="false",
                   JURIS_SOLON_QUEUE_PROBE_ENABLED="false")
    print(f"LOCAL_BACKEND_START http://127.0.0.1:{PORT}", flush=True)
    os.chdir(root)
    os.execve(str(python), [str(python), "-m", "uvicorn", "app.main:app",
                            "--host", "127.0.0.1", "--port", str(PORT),
                            "--workers", "1", "--no-access-log",
                            "--env-file", str(env_path)], env)


def serve_hybrid(root):
    """Start only the local API entry point, without Neon/PISTE/Gemini secrets."""
    result = check(root, None)
    if not (result["backend_present"] and result["core_dependencies_ready"]
            and result["loopback_port_free"]):
        raise RuntimeError("LOCAL_HYBRID_PREREQUISITES_NOT_MET")
    if result["available_ram_mib"] < 1000:
        raise RuntimeError("RAM_BELOW_BACKEND_PRECAUTION_THRESHOLD")
    if not (root / "backend/app/phone_hybrid_runtime.py").is_file():
        raise RuntimeError("HYBRID_RUNTIME_MISSING_UPDATE_CHECKOUT")
    python = interpreter(root)
    env = dict(os.environ, PYTHONPATH=str(root / "backend"), DEBUG="false")
    print(f"LOCAL_HYBRID_START http://127.0.0.1:{PORT}", flush=True)
    os.chdir(root)
    os.execve(str(python), [str(python), "-m", "uvicorn",
                            "app.phone_hybrid_runtime:app", "--host", "127.0.0.1",
                            "--port", str(PORT), "--workers", "1",
                            "--no-access-log", "--no-proxy-headers"], env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--serve", action="store_true")
    mode.add_argument("--serve-hybrid", action="store_true", help="Local entry point with existing cloud API")
    parser.add_argument("--models", action="store_true", help="Enable only local model routes")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--env", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    root = find_checkout(args.repo)
    if args.prepare:
        prepare(root)
    elif args.serve_hybrid:
        if args.models:
            parser.error("--models is not yet supported by the hybrid bridge")
        serve_hybrid(root)
    elif args.serve:
        os.environ["DIKEVIA_LOCAL_MODELS"] = "1" if args.models else "0"
        serve(root, private_env(root, args.env))
    else:
        check(root, private_env(root, args.env))


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        # Never print a subprocess environment or dotenv contents.
        if isinstance(exc, RuntimeError):
            print(str(exc), file=sys.stderr)
        else:
            print("LOCAL_BACKEND_ERROR", type(exc).__name__, file=sys.stderr)
        sys.exit(1)
