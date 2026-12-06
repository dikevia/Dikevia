#!/usr/bin/env python3
"""Local public-fixture classification smoke test; no credentials or private questions."""
import json
import time
from urllib.request import HTTPRedirectHandler, Request, ProxyHandler, build_opener

URL = "http://127.0.0.1:8766/v1/chat/completions"
LABELS = {
    "WORKING_TIME": "heures supplémentaires, temps de travail",
    "DISCIPLINE": "sanctions, procédure disciplinaire",
    "UNION_RIGHTS": "droits syndicaux, CST, formation spécialisée",
    "HARASSMENT_AND_PROTECTION": "protection fonctionnelle, harcèlement",
    "UNCLASSIFIED": "autre sujet ou incertitude",
}
CASES = (
    ("Mon employeur refuse de payer mes heures supplémentaires.", "WORKING_TIME"),
    ("On envisage de me sanctionner sans me laisser consulter mon dossier.", "DISCIPLINE"),
    ("Les élus du CST peuvent-ils recevoir les documents avant la réunion ?", "UNION_RIGHTS"),
    ("Un agent demande la protection fonctionnelle après des menaces.", "HARASSMENT_AND_PROTECTION"),
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def payload(question):
    if question not in {q for q, _ in CASES}:
        raise ValueError("Public fixtures only")
    return {
        "messages": [
            {"role": "system", "content": "Classification en droit de la fonction publique territoriale française. Choisis uniquement un code de la liste, sans explication ni conseil : " + "; ".join(f"{k}: {v}" for k, v in LABELS.items())},
            {"role": "user", "content": question},
        ],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0,
        "max_tokens": 24,
        "stream": False,
    }


def parse(result):
    choice = result["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError("Incomplete output")
    content = choice["message"]["content"]
    if not isinstance(content, str) or content.strip() not in LABELS:
        raise ValueError("Invalid label")
    return content.strip()


def classify(question):
    req = Request(URL, data=json.dumps(payload(question)).encode(), headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=20) as response:
        raw = response.read(32769)
    if len(raw) > 32768:
        raise ValueError("Response too large")
    return parse(json.loads(raw))


def main():
    correct = 0
    for i, (question, expected) in enumerate(CASES, 1):
        started = time.monotonic()
        try:
            actual = classify(question)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            actual = "ERROR_" + type(exc).__name__
        correct += actual == expected
        print(f"CAS {i}: {actual} / attendu {expected} | {time.monotonic()-started:.2f} s", flush=True)
    print(f"GEMMA_NLU_SMOKE {correct}/{len(CASES)}", flush=True)
    return 0 if correct == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
