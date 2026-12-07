#!/usr/bin/env python3
"""Finite worker for the founder public legal benchmark only."""
import argparse
import os
import time
from urllib.error import HTTPError, URLError

from phone_solon_queue_probe import ROOT, LOCAL, call

LOCAL_BACKEND = os.environ.get('DIKEVIA_PHONE_BACKEND') == 'local'
REMOTE = ('http://127.0.0.1:18000' if LOCAL_BACKEND else 'https://dikevia-vector-beta-staging.onrender.com') + '/api/v1/internal/solon-rag-benchmark'


def transient(exc):
    if isinstance(exc, HTTPError):
        return exc.code in (408, 500, 502, 503, 504)
    return isinstance(exc, (OSError, URLError))


def work(remote, local, seconds, *, request=call, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + seconds
    count = failures = 0
    connected = False
    while clock() < deadline:
        try:
            job = request(REMOTE + '/claim', remote, timeout=min(8, deadline - clock()))['job']
        except (OSError, URLError) as exc:
            if not transient(exc):
                raise
            failures += 1
            print('CLAIM_RETRY', failures, type(exc).__name__, flush=True)
            if failures >= 5:
                raise
            sleep(min(4, .5 * 2 ** (failures - 1), max(0, deadline - clock())))
            continue
        failures = 0
        if not connected:
            print('WORKER_CONNECTED', flush=True)
            connected = True
        if job is None:
            sleep(min(.4, max(0, deadline - clock())))
            continue
        if clock() >= deadline:
            break
        local_started = clock()
        try:
            result = request(LOCAL, local, data={
                'query': job['query'], 'passages': job['passages'],
            }, timeout=min(16, deadline - clock()))
        except (OSError, URLError) as exc:
            if not transient(exc):
                raise
            print('TASK_LOCAL_ERROR', type(exc).__name__, round((clock() - local_started) * 1000), 'ms', flush=True)
            continue
        print('TASK_LOCAL_OK', len(job['passages']), round((clock() - local_started) * 1000), 'ms', flush=True)
        if clock() >= deadline:
            break
        try:
            request(REMOTE + '/complete', remote, data={
                'id': job['id'], 'ranking': result['ranking'],
            }, timeout=min(3, deadline - clock()))
        except HTTPError as exc:
            if exc.code != 409 and not transient(exc):
                raise
            print('TASK_EXPIRED' if exc.code == 409 else 'TASK_RESULT_UNCONFIRMED', flush=True)
        except (OSError, URLError) as exc:
            print('TASK_RESULT_UNCONFIRMED', type(exc).__name__, flush=True)
        else:
            count += 1
            print('TASK_COMPLETED', count, flush=True)
    return count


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
    parser.add_argument('--seconds', type=duration_seconds, default=120, metavar='30-14400')
    args = parser.parse_args()
    from pathlib import Path
    worker_home = Path(os.environ.get('DIKEVIA_PHONE_WORKER_HOME', str(ROOT)))
    token_path = worker_home / '.render-probe-token' if not LOCAL_BACKEND else ROOT.home() / '.dikevia/local-model-token'
    remote = token_path.read_text().strip()
    local_path = ROOT.home() / 'juris-engine/.solon-token' if LOCAL_BACKEND else worker_home / '.solon-token'
    local = local_path.read_text().strip()
    print('PUBLIC_BENCHMARK_WORKER_STARTED', flush=True)
    try:
        count = work(remote, local, args.seconds)
    except (OSError, ValueError, KeyError) as exc:
        print('WORKER_ERROR', type(exc).__name__, flush=True)
        raise SystemExit(1) from None
    print('WORKER_STOPPED', count, flush=True)


if __name__ == '__main__':
    main()
