#!/usr/bin/env python3
"""One-shot synthetic probe, no periodic polling or personal data."""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
RENDER = "https://dikevia-vector-beta-staging.onrender.com"
BASE = RENDER + "/api/v1/internal/solon-probe"

def call(url, token, data=None):
    raw = None if data is None else json.dumps(data).encode()
    req = Request(url, data=raw, headers={"Authorization": "Bearer " + token,
                  "Content-Type": "application/json"})
    with urlopen(req, timeout=60 if url.startswith(RENDER) else 15) as response:
        return json.load(response)

def main():
    remote = (ROOT / ".render-probe-token").read_text().strip()
    local = (ROOT / ".solon-token").read_text().strip()
    fixture = call(BASE + "/fixture", remote)
    # The fixture contains exclusively public synthetic test strings.
    ranking = call("http://127.0.0.1:8765/rank", local, fixture)
    result = call(BASE + "/result", remote, ranking)
    print(json.dumps(result, ensure_ascii=False))

if __name__ == "__main__":
    main()
