#!/usr/bin/env python3
"""Evaluate question understanding locally on synthetic cases only.

No Render, database, user dossier, new model, dependency or credential.
The expected labels are test oracles, never sent to Gemma.
"""
import argparse
import json
import statistics
import time
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from phone_semantic_benchmark import CASES

URL = "http://127.0.0.1:8766/v1/chat/completions"
FIELDS = {
    "objet": (
        "FONCTIONS_INDEMNITES", "MALADIE_REMUNERATION", "HEURES_SUPPLEMENTAIRES",
        "RETRAIT_NOMINATION", "AVANCEMENT_PROPOSITION", "DOSSIER_DISCIPLINAIRE",
        "NBI", "NON_RENOUVELLEMENT", "REFUS_CONGES", "PREVENTION_RISQUES", "AUTRE",
    ),
    "maladie": ("AGENT", "TIERS", "NON_MENTIONNEE"),
    "nomination": ("SIGNEE", "PROPOSEE", "NON_MENTIONNEE"),
    "horaires": ("DEPASSES", "HABITUELS", "INCONNUS"),
    "statut": ("TITULAIRE", "CONTRACTUEL", "INCONNU"),
}
DEFAULTS = {
    "maladie": "NON_MENTIONNEE", "nomination": "NON_MENTIONNEE",
    "horaires": "INCONNUS", "statut": "INCONNU",
}
EXPECTED = {
    "absence-tiers": dict(objet="FONCTIONS_INDEMNITES", maladie="TIERS"),
    "absence-agent": dict(objet="MALADIE_REMUNERATION", maladie="AGENT"),
    "charge-sans-heures": dict(objet="FONCTIONS_INDEMNITES", horaires="HABITUELS"),
    "heures-effectives": dict(objet="HEURES_SUPPLEMENTAIRES", horaires="DEPASSES"),
    "decision-deja-prise": dict(objet="RETRAIT_NOMINATION", nomination="SIGNEE"),
    "proposition-seule": dict(objet="AVANCEMENT_PROPOSITION", nomination="PROPOSEE"),
    "ordre-oral": dict(objet="HEURES_SUPPLEMENTAIRES", horaires="DEPASSES"),
    "sanction-annoncée": dict(objet="DOSSIER_DISCIPLINAIRE"),
    "statut-tiers": dict(objet="NBI", statut="TITULAIRE"),
    "contrat-echeance": dict(objet="NON_RENOUVELLEMENT", statut="CONTRACTUEL"),
    "conges-cause": dict(objet="REFUS_CONGES"),
    "conges-objet": dict(objet="PREVENTION_RISQUES"),
}

INSTRUCTION = (
    "Tu analyses une question d'agent territorial français avant toute recherche juridique. "
    "Identifie ce que le demandeur veut obtenir, pas simplement le sujet des mots employés. "
    "Distingue l'agent de ses collègues, une cause du litige de son objet, "
    "une nomination signée d'une proposition, et plus de tâches de plus d'heures. "
    "Ne réponds pas à la question juridique. N'invente aucun fait. "
    "Statut CONTRACTUEL si le demandeur dit que son contrat prend fin ou qu'il est contractuel; "
    "TITULAIRE seulement si déclaré par le demandeur. "
    "Pour chaque champ, choisis exactement une valeur autorisée. "
    "Retourne uniquement un objet JSON avec les cinq clés suivantes : "
    + "; ".join(key + "=" + "|".join(values) for key, values in FIELDS.items())
    + "."
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse(result):
    choice = result["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError("Incomplete output")
    value = json.loads(choice["message"]["content"])
    if not isinstance(value, dict) or set(value) != set(FIELDS):
        raise ValueError("Unexpected fields")
    if any(type(value[key]) is not str or value[key] not in allowed
           for key, allowed in FIELDS.items()):
        raise ValueError("Unexpected value")
    return value


def understand(question):
    # The only callers are fixed public synthetic fixtures. No user input.
    if question not in {case[1] for case in CASES}:
        raise ValueError("Unknown synthetic question")
    payload = {
        "messages": [
            {"role": "system", "content": INSTRUCTION},
            {"role": "user", "content": question},
        ],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0,
        "max_tokens": 112,
        "stream": False,
        "response_format": {"type": "json_object"},
    }
    req = Request(URL, data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=60) as response:
        raw = response.read(32769)
    if len(raw) > 32768:
        raise ValueError("Response too large")
    return parse(json.loads(raw))


def evaluate(cases, scorer):
    rows = []
    for identifier, question, _, _ in cases:
        expected = {**DEFAULTS, **EXPECTED[identifier]}
        start = time.monotonic()
        row = {"id": identifier, "expected": expected}
        try:
            actual = scorer(question)
            row.update(status="OK", actual=actual,
                       wrong_fields=[key for key in FIELDS if actual[key] != expected[key]])
        except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
            row.update(status=type(exc).__name__, actual=None, wrong_fields=list(FIELDS))
        row["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        row["pass"] = row["status"] == "OK" and not row["wrong_fields"]
        rows.append(row)
        print(identifier, row["status"], "PASS" if row["pass"] else "FAIL",
              ",".join(row["wrong_fields"]) or "-", row["elapsed_ms"], "ms", flush=True)
    completed = [row for row in rows if row["status"] == "OK"]
    return {
        "status": "SYNTHETIC_QUESTION_UNDERSTANDING_NOT_LEGAL_VALIDATION",
        "count": len(rows), "completed": len(completed),
        "passed_all_fields": sum(row["pass"] for row in rows),
        "field_correct": {
            key: sum(row["status"] == "OK" and key not in row["wrong_fields"] for row in rows)
            for key in FIELDS
        },
        "median_ms": statistics.median(row["elapsed_ms"] for row in completed) if completed else None,
        "cases": rows,
    }


def self_test():
    assert set(EXPECTED) == {case[0] for case in CASES}
    expected = {**DEFAULTS, **EXPECTED["absence-tiers"]}
    def response(value):
        return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}]}
    assert parse(response(expected)) == expected
    for invalid in ({**expected, "maladie": "UNKNOWN"}, {"objet": "NBI"}, {**expected, "extra": 1}):
        try:
            parse(response(invalid))
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid output accepted")
    print("SELF_TEST_OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("gemma_understanding.json"))
    parser.add_argument("--limit", type=int, choices=range(1, len(CASES)+1), default=len(CASES))
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    report = evaluate(CASES[:args.limit], understand)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("GEMMA_UNDERSTANDING", report["passed_all_fields"], "/", report["count"],
          "completed", report["completed"], "median_ms", report["median_ms"], flush=True)
    print("FIELD_CORRECT", json.dumps(report["field_correct"]), flush=True)
    print("REPORT_WRITTEN", args.output.name, flush=True)


if __name__ == "__main__":
    main()
