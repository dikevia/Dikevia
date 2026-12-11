#!/usr/bin/env python3
"""Bounded HTTP transport shared by the retained explicit Solon benchmark."""
import json
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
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

