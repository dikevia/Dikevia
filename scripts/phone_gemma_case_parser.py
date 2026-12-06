#!/usr/bin/env python3
"""Experimental local semantic understanding of synthetic FPT questions.

No legal conclusions, no network outside loopback, no personal dossiers.
The structured output is untrusted research context, not legal evidence.
"""
import argparse
import json
import statistics
import time
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from phone_semantic_benchmark import CASES

URL = "http://127.0.0.1:8766/v1/chat/completions"
ROLES = {"AGENT", "TIERS", "EMPLOYEUR", "INDETERMINE"}
PROMPT = (
    "Comprends le sens de la question d'un agent territorial, sans répondre en droit. "
    "Sépare son objectif des circonstances. Identifie qui fait ou subit chaque événement. "
    "Ne confonds pas le collègue et le demandeur, une intention et une décision, "
    "un fait et une hypothèse. N'invente aucun fait, droit, statut ou date. "
    "Retourne seulement un JSON compact : "
    '{"objet":"reformulation courte de la demande",'
    '"faits":[{"acteur":"AGENT|TIERS|EMPLOYEUR|INDETERMINE","citation":"passage exact de la question"}]}. '
    "Donne 1 à 3 faits utiles avec leurs citations littérales, même en cas de faute d'orthographe. "
    "Ne mets aucune référence juridique. Si un acteur est incertain, utilise INDETERMINE."
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate(question, data):
    if not isinstance(data, dict) or set(data) != {"objet", "faits"}:
        raise ValueError("Invalid fields")
    obj = data["objet"]
    if not isinstance(obj, str) or not 1 <= len(obj.strip()) <= 240:
        raise ValueError("Invalid object")
    facts = data["faits"]
    if not isinstance(facts, list) or not 1 <= len(facts) <= 3:
        raise ValueError("Invalid facts")
    seen = set()
    for fact in facts:
        if not isinstance(fact, dict) or set(fact) != {"acteur", "citation"}:
            raise ValueError("Invalid fact")
        actor, quote = fact["acteur"], fact["citation"]
        if (not isinstance(actor, str) or actor not in ROLES
                or not isinstance(quote, str) or not 4 <= len(quote) <= 300
                or quote not in question or quote in seen):
            raise ValueError("Invalid literal quote or actor")
        seen.add(quote)
    return data


def parse(question, result):
    choice = result["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError("Incomplete output")
    return validate(question, json.loads(choice["message"]["content"]))


def understand(question):
    # This experiment accepts only fixed synthetic fixtures. A future Android
    # integration must establish explicit device trust and separate consent.
    if question not in {case[1] for case in CASES}:
        raise ValueError("Synthetic fixtures only")
    payload = {
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": question},
        ],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0,
        "max_tokens": 220,
        "stream": False,
        "response_format": {"type": "json_object"},
    }
    request = Request(URL, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=90) as response:
        raw = response.read(32769)
    if len(raw) > 32768:
        raise ValueError("Response too large")
    return parse(question, json.loads(raw))


def evaluate(cases, scorer):
    rows = []
    for identifier, question, _, _ in cases:
        started = time.monotonic()
        row = {"id": identifier}
        try:
            row.update(status="FORMAT_AND_QUOTES_OK", analysis=scorer(question))
        except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
            row.update(status=type(exc).__name__, analysis=None)
        row["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        rows.append(row)
        print(identifier, row["status"], row["elapsed_ms"], "ms", flush=True)
        if row["analysis"]:
            print(json.dumps(row["analysis"], ensure_ascii=False), flush=True)
    valid = [row for row in rows if row["status"] == "FORMAT_AND_QUOTES_OK"]
    return {
        "status": "SYNTHETIC_FORMAT_AND_LITERAL_QUOTES_ONLY_HUMAN_SEMANTIC_REVIEW_REQUIRED",
        "count": len(rows), "valid_format_and_quotes": len(valid),
        "median_ms": statistics.median(row["elapsed_ms"] for row in valid) if valid else None,
        "cases": rows,
    }


def self_test():
    question = CASES[0][1]
    expected = {"objet": "Demande de prime pour fonctions supplémentaires",
                "faits": [{"acteur": "TIERS", "citation": "Une collègue est hospitalisée."}]}
    assert validate(question, expected) == expected
    for invalid in (
        {"objet": "test", "faits": [{"acteur": "TIERS", "citation": "Elle est malade depuis 22 mois"}]},
        {"objet": "test", "faits": [{"acteur": "AUTRE", "citation": "Une collègue est hospitalisée."}]},
        {"objet": "test", "faits": [], "extra": 1},
    ):
        try:
            validate(question, invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid structure accepted")
    print("CASE_PARSER_SELF_TEST_OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--limit", type=int, choices=range(1, len(CASES)+1), default=3)
    parser.add_argument("--output", type=Path, default=Path("gemma_case_parser.json"))
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    report = evaluate(CASES[:args.limit], understand)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("CASE_PARSER_FORMAT_OK", report["valid_format_and_quotes"], "/", report["count"],
          "median_ms", report["median_ms"], flush=True)
    print("REPORT_WRITTEN", args.output.name, flush=True)


if __name__ == "__main__":
    main()
