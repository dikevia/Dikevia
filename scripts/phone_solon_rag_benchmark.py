#!/usr/bin/env python3
"""Finite worker for the founder public-CGFP benchmark only."""
import argparse
import time
from urllib.error import HTTPError

from phone_solon_queue_probe import ROOT, LOCAL, call

REMOTE = 'https://dikevia-vector-beta-staging.onrender.com/api/v1/internal/solon-rag-benchmark'


def work(remote, local, seconds):
    deadline = time.monotonic() + seconds
    count = 0
    while time.monotonic() < deadline:
        job = call(REMOTE + '/claim', remote, timeout=3)['job']
        if job is None:
            time.sleep(.8)
            continue
        result = call(LOCAL, local, data={
            'query': job['query'], 'passages': job['passages'],
        }, timeout=3)
        try:
            call(REMOTE + '/complete', remote, data={
                'id': job['id'], 'ranking': result['ranking'],
            }, timeout=3)
        except HTTPError as exc:
            if exc.code != 409:
                raise
            print('TASK_EXPIRED', flush=True)
        else:
            count += 1
            print('TASK_COMPLETED', count, flush=True)
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=int, choices=range(30, 181), default=120, metavar='30-180')
    args = parser.parse_args()
    remote = (ROOT / '.render-probe-token').read_text().strip()
    local = (ROOT / '.solon-token').read_text().strip()
    print('PUBLIC_BENCHMARK_WORKER_STARTED', flush=True)
    try:
        count = work(remote, local, args.seconds)
    except (OSError, ValueError, KeyError) as exc:
        print('WORKER_ERROR', type(exc).__name__, flush=True)
        raise SystemExit(1) from None
    print('WORKER_STOPPED', count, flush=True)


if __name__ == '__main__':
    main()
