"""The Android embedding page must permit its worker's pinned module import."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


class _ContentSecurityPolicy(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.directives: dict[str, list[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag != "meta" or attributes.get("http-equiv") != "Content-Security-Policy":
            return
        for item in (attributes.get("content") or "").split(";"):
            tokens = item.split()
            if tokens:
                self.directives[tokens[0]] = tokens[1:]


def test_native_embedding_csp_allows_only_the_pinned_remote_worker_module():
    policy = _ContentSecurityPolicy()
    policy.feed((FRONTEND / "native-embedding.html").read_text(encoding="utf-8"))
    worker = (FRONTEND / "legal-embedding-worker.js").read_text(encoding="utf-8")
    imports = re.findall(r'^import .* from "(https://[^"]+)";$', worker, re.MULTILINE)
    assert len(imports) == 1
    assert re.fullmatch(
        r"https://cdn\.jsdelivr\.net/npm/@huggingface/transformers@\d+\.\d+\.\d+",
        imports[0],
    )
    assert set(policy.directives["worker-src"]) == {"'self'", imports[0]}
    assert policy.directives["default-src"] == ["'none'"]
