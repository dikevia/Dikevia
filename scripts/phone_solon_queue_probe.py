#!/usr/bin/env python3
"""Finite synthetic roundtrip, or one fallback test; no continuous polling."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
REMOTE = 'https://dikevia-vector-beta-staging.onrender.com/api/v1/internal/solon-queue-probe'
LOCAL = 'http://127.0.0.1:8765/rank'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call(url, token, *, post=False, data=None, timeout=5):
    raw = json.dumps(data).encode() if data is not None else (b'' if post else None)
    request = Request(url, data=raw, headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
    })
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(32769)
        if len(raw) > 32768:
            raise ValueError('Response too large')
        return json.loads(raw)


def run(remote, local, *, fallback=False):
    if fallback:
        return call(REMOTE + '/run', remote, post=True, timeout=8)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(call, REMOTE + '/run', remote, post=True, timeout=8)
        deadline = time.monotonic() + 8
        for _ in range(20):
            if future.done() or time.monotonic() >= deadline:
                break
            claimed = call(REMOTE + '/claim', remote, timeout=3)['job']
            if claimed is None:
                time.sleep(.15)
                continue
            result = call(LOCAL, local, data={
                'query': claimed['query'], 'passages': claimed['passages'],
            }, timeout=3)
            call(REMOTE + '/complete', remote, data={
                'id': claimed['id'], 'ranking': result['ranking'],
            }, timeout=3)
            break
        return future.result(timeout=8)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--fallback', action='store_true')
    args = parser.parse_args()
    remote = (ROOT / '.render-probe-token').read_text().strip()
    local = (ROOT / '.solon-token').read_text().strip()
    result = run(remote, local, fallback=args.fallback)
    print(json.dumps(result, ensure_ascii=False))
    success = result.get('fallback') is True if args.fallback else (
        result.get('worker_used') is True and result.get('expected_top1') is True)
    raise SystemExit(0 if success else 1)


if __name__ == '__main__':
    main()
