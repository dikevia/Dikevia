#!/usr/bin/env python3
"""Opt-in supervisor for the existing Debian/Termux loopback backend.

Only fast-forward main to the exact public CI-approved SHA. Never install
packages, migrate a database, expose a port, or stop an unrelated process.
The supervisor itself is loaded once; restart it to pick up supervisor changes.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler, Request

import phone_local_backend as backend

ORIGIN = "https://github.com/dikevia/Dikevia.git"
API = "https://api.github.com/repos/dikevia/Dikevia"
CONTEXT = "dikevia/ci-test-and-audit"
SHA = re.compile(r"[0-9a-f]{40}")
HTTP = build_opener(ProxyHandler({}))


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, timeout=90,
        stderr=subprocess.DEVNULL,
    ).strip()


def clean_main(root):
    if git(root, "remote", "get-url", "origin") not in (ORIGIN, ORIGIN[:-4]):
        raise RuntimeError("UNEXPECTED_ORIGIN")
    if git(root, "symbolic-ref", "--short", "HEAD") != "main":
        raise RuntimeError("EXPECTED_MAIN")
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("TRACKED_LOCAL_CHANGES")


def get_json(url):
    request = Request(url, headers={"Accept": "application/json",
                                    "User-Agent": "Dikevia-Phone-Supervisor"})
    with HTTP.open(request, timeout=10) as response:
        return json.loads(response.read(1024 * 1024))


def ci_approved(sha):
    if not SHA.fullmatch(sha):
        return False
    data = get_json(f"{API}/commits/{sha}/status")
    if data.get("sha") != sha:
        return False
    for status in data.get("statuses", []):
        if status.get("context") != CONTEXT:
            continue
        status_id = status.get("id")
        target_url = status.get("target_url")
        if (
            status.get("state") != "success"
            or type(status_id) is not int
            or not re.fullmatch(
                r"https://github\.com/dikevia/Dikevia/actions/runs/\d+",
                str(target_url or ""),
                re.IGNORECASE,
            )
        ):
            return False
        # The combined response omits creator. Verify the same status in the
        # individual list for this exact SHA rather than trusting its context alone.
        details = get_json(f"{API}/commits/{sha}/statuses?per_page=100")
        return isinstance(details, list) and any(
            detail.get("id") == status_id
            and detail.get("context") == CONTEXT
            and detail.get("state") == "success"
            and detail.get("target_url") == target_url
            and (detail.get("creator") or {}).get("login") == "github-actions[bot]"
            for detail in details if isinstance(detail, dict)
        )
    return False


def safe_changes(paths):
    # Automatic updates are code-only. Dependency/schema/bootstrap changes
    # require a deliberate operator review; no database rollback is attempted.
    for path in paths:
        if (path.startswith(("database/", "deploy/"))
                or path in (".gitmodules", ".gitattributes", "pyproject.toml",
                            "scripts/phone_local_backend.py")
                or (path.startswith("backend/") and (
                    "requirements" in path.lower() or "migration" in path.lower()
                    or Path(path).name in ("pyproject.toml", "poetry.lock", "uv.lock",
                                          "Pipfile", "Pipfile.lock", "setup.py", "setup.cfg")
                ))):
            return False
    return True


def candidate(root, current):
    clean_main(root)
    git(root, "fetch", "--no-tags", ORIGIN, "refs/heads/main")
    target = git(root, "rev-parse", "FETCH_HEAD")
    if target == current:
        return None
    if not SHA.fullmatch(target):
        raise RuntimeError("INVALID_TARGET")
    git(root, "merge-base", "--is-ancestor", current, target)
    if not ci_approved(target):
        return None
    paths = git(root, "diff", "--name-only", "--no-renames", current, target).splitlines()
    if not safe_changes(paths):
        raise RuntimeError("MANUAL_UPDATE_REQUIRED")
    return target


def start(root, mode, models, env_path, sha):
    args = [sys.executable, str(root / "scripts/phone_local_backend.py"),
            "--repo", str(root), "--serve" if mode == "full" else "--serve-hybrid"]
    if models:
        args.append("--models")
    if env_path:
        args.extend(("--env", str(env_path)))
    return subprocess.Popen(args, cwd=root, env=dict(os.environ, RENDER_GIT_COMMIT=sha))


def ready(process, mode, sha, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and process.poll() is None:
        try:
            status = get_json("http://127.0.0.1:18000/ready")
            if mode == "hybrid":
                if status.get("status") == "LOCAL_BRIDGE_READY":
                    return True
            elif status.get("status") == "ready" and status.get("revision") == sha:
                return True
        except (OSError, ValueError):
            pass
        time.sleep(2)
    return False


def stop(process):
    if process.poll() is None:
        process.terminate()
        # Uvicorn drains existing requests on SIGTERM. Do not force-kill
        # active legal requests; a slow shutdown pauses deployment.
        process.wait()


def supervise(root, mode, models, env_path, interval):
    clean_main(root)
    if not backend.port_free():
        raise RuntimeError("STOP_EXISTING_BACKEND_FIRST")
    current = git(root, "rev-parse", "HEAD")
    process = start(root, mode, models, env_path, current)
    rejected = set()
    try:
        if not ready(process, mode, current):
            raise RuntimeError("INITIAL_BACKEND_NOT_READY")
        print("PHONE_BACKEND_READY", current, flush=True)
        while True:
            time.sleep(interval)
            if process.poll() is not None:
                raise RuntimeError("BACKEND_EXITED")
            try:
                target = candidate(root, current)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                print("UPDATE_DEFERRED", type(exc).__name__, flush=True)
                continue
            if not target or target in rejected:
                continue
            # Recheck clean state before stopping our own process.
            clean_main(root)
            if git(root, "rev-parse", "HEAD") != current:
                raise RuntimeError("CHECKOUT_CHANGED_EXTERNALLY")
            stop(process)
            try:
                git(root, "merge", "--ff-only", target)
                if git(root, "rev-parse", "HEAD") != target:
                    raise RuntimeError("TARGET_MISMATCH")
                process = start(root, mode, models, env_path, target)
                if not ready(process, mode, target):
                    raise RuntimeError("NEW_BACKEND_NOT_READY")
            except (OSError, RuntimeError, subprocess.SubprocessError):
                stop(process)
                # --keep refuses to overwrite conflicting local edits.
                git(root, "reset", "--keep", current)
                process = start(root, mode, models, env_path, current)
                if not ready(process, mode, current):
                    raise RuntimeError("ROLLBACK_NOT_READY")
                rejected.add(target)
                print("UPDATE_ROLLED_BACK", target, current, flush=True)
            else:
                current = target
                print("UPDATE_APPLIED", current, flush=True)
    finally:
        stop(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--mode", choices=("full", "hybrid"), required=True)
    parser.add_argument("--models", action="store_true")
    parser.add_argument("--env", type=Path)
    parser.add_argument("--interval", type=int, default=300)
    args = parser.parse_args()
    if args.interval < 120 or (args.models and args.mode != "full"):
        parser.error("interval >= 120; --models requires full mode")
    os.umask(0o077)
    root = backend.find_checkout(args.repo)
    lock_dir = Path.home() / ".dikevia"
    lock_dir.mkdir(mode=0o700, exist_ok=True)
    if lock_dir.is_symlink() or lock_dir.stat().st_mode & 0o077:
        raise RuntimeError("PRIVATE_CONFIG_DIRECTORY_REQUIRED")
    fd = os.open(lock_dir / "backend-supervisor.lock",
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        supervise(root, args.mode, args.models, args.env, args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        # Never output environment values or subprocess commands.
        print("SUPERVISOR_STOPPED", type(exc).__name__, file=sys.stderr)
        sys.exit(1)
