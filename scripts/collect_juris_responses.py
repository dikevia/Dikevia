#!/usr/bin/env python3
"""Collecte automatique des réponses de Juris et feuille de notation en aveugle.

Sous-commandes
  collect  interroge /api/v1/chat/ask pour chaque question et écrit un fichier de réponses
  pair     fusionne 2 à 4 collectes en une feuille CSV ANONYMISÉE (ordre aléatoire par question)
  score    agrège la feuille notée par le juriste, une fois le tableau d'attribution levé

L'automatisation s'arrête à la collecte. Le jugement juridique reste humain : aucun score
n'est calculé sans notation manuelle. Utiliser uniquement des questions synthétiques :
les réponses et sources collectées sont écrites en clair dans le fichier de sortie
(permissions 600). Le jeton n'est lu que dans la variable d'environnement DIKEVIA_TOKEN.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

BENCHMARK = "JURIS_RECETTE_GRILLE"
EMBED_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBED_CLIENT_ID = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"
GRADES = ("CORRECTE", "PARTIELLE_UTILE", "FAUSSE", "ABSTENTION_JUSTIFIEE", "ABSTENTION_INJUSTIFIEE")
YES_NO = ("OUI", "NON")


# ----------------------------------------------------------------------------- données
def load_cases(paths: list[str], only_ids: set[str] | None) -> list[dict]:
    cases: list[dict] = []
    seen: set[str] = set()
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        items = data.get("cases") or data.get("questions") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise SystemExit(f"{path}: aucune liste 'cases' ou 'questions'.")
        for item in items:
            case_id, question = item.get("id"), item.get("question")
            if not isinstance(case_id, str) or not isinstance(question, str) or not question.strip():
                raise SystemExit(f"{path}: cas sans id ou sans question.")
            if case_id in seen:
                raise SystemExit(f"Identifiant dupliqué entre jeux : {case_id}")
            seen.add(case_id)
            if only_ids is None or case_id in only_ids:
                cases.append({"id": case_id, "question": question.strip()})
    if not cases:
        raise SystemExit("Aucune question sélectionnée.")
    return cases


def questions_fingerprint(cases: list[dict]) -> str:
    payload = json.dumps([[c["id"], c["question"]] for c in cases], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_private_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ----------------------------------------------------------------------------- collecte
def make_embedder(kind: str):
    if kind == "none":
        return None
    if kind != "fastembed":
        raise SystemExit("--embed accepte 'none' ou 'fastembed'.")
    try:
        from fastembed import TextEmbedding
    except ImportError:  # pragma: no cover - dépend de l'environnement
        raise SystemExit("fastembed n'est pas installé : utilisez --embed none (mode lexical).")
    model = TextEmbedding(model_name=EMBED_MODEL_NAME)

    def embed(text: str) -> list[float]:
        vector = [float(x) for x in next(iter(model.embed([text])))]
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]
    return embed


def ask_once(opener, base_url: str, token: str | None, case: dict, args, embed) -> dict:
    body = {
        "question": case["question"], "public_service": "FPT", "employer": args.employer,
        "supports_conditional_status": True,
    }
    if embed is not None:
        body["query_embedding"] = embed(case["question"])
        body["query_embedding_model"] = EMBED_CLIENT_ID
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(base_url.rstrip("/") + "/api/v1/chat/ask",
                      data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    started = time.perf_counter()
    row = {"id": case["id"], "question": case["question"]}
    try:
        with opener.open(request, timeout=args.timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
            row["http_status"] = response.status
    except HTTPError as exc:
        row.update(http_status=exc.code, error=f"HTTP {exc.code}")
        return {**row, "elapsed_ms": int((time.perf_counter() - started) * 1000)}
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        row.update(http_status=None, error=type(exc).__name__)
        return {**row, "elapsed_ms": int((time.perf_counter() - started) * 1000)}
    row["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
    for key in ("answer", "verification_status", "revision", "answer_model", "retrieval_mode",
                "deadline_exceeded", "missing_information", "sources", "clarification_question"):
        row[key] = payload.get(key)
    return row


def cmd_collect(args) -> int:
    only = set(args.ids.split(",")) if args.ids else None
    cases = load_cases(args.dataset, only)
    token = os.environ.get("DIKEVIA_TOKEN")
    if not token and not args.no_auth:
        raise SystemExit("Définissez DIKEVIA_TOKEN (jeton jamais passé en argument) ou utilisez --no-auth.")
    embed = make_embedder(args.embed)
    out = Path(args.out)
    state = {"benchmark": BENCHMARK, "label": args.label, "questions_sha256": questions_fingerprint(cases),
             "base_url": args.base_url, "embedding": args.embed, "responses": []}
    if args.resume and out.exists():
        previous = json.loads(out.read_text(encoding="utf-8"))
        if previous.get("questions_sha256") != state["questions_sha256"] or previous.get("embedding") != args.embed:
            raise SystemExit("Reprise impossible : jeu de questions ou mode d'embedding différent.")
        state["responses"] = [r for r in previous["responses"] if not r.get("error") and r.get("answer")]
    done = {r["id"] for r in state["responses"]}
    opener = build_opener(ProxyHandler({}))  # boucle locale : jamais de proxy
    todo = [c for c in cases if c["id"] not in done]
    print(f"[{args.label}] {len(done)} déjà collectées, {len(todo)} à collecter.", flush=True)
    for position, case in enumerate(todo, start=1):
        row = ask_once(opener, args.base_url, token, case, args, embed)
        row.update(label=args.label, collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        state["responses"].append(row)
        order = {c["id"]: i for i, c in enumerate(cases)}
        state["responses"].sort(key=lambda r: order[r["id"]])
        write_private_json(out, state)
        status = row.get("error") or row.get("verification_status")
        print(f"  {position}/{len(todo)} {case['id']} {status} {row['elapsed_ms']} ms", flush=True)
        if row.get("http_status") == 429:
            print(f"  quota atteint : pause de {args.backoff}s", flush=True)
            time.sleep(args.backoff)
        elif position < len(todo):
            time.sleep(args.pause)
    failures = [r["id"] for r in state["responses"] if r.get("error") or not r.get("answer")]
    print(f"Terminé : {len(state['responses']) - len(failures)} réponses, {len(failures)} échecs {failures}.")
    return 1 if failures else 0


# ----------------------------------------------------------------------------- feuille aveugle
def _source_summary(sources) -> str:
    parts = []
    for source in (sources or [])[:6]:
        if isinstance(source, dict):
            parts.append(" | ".join(str(source.get(k)) for k in ("title", "article", "official_number", "case_number")
                                    if source.get(k)))
    return "\n".join(parts)


def cmd_pair(args) -> int:
    runs = []
    for spec in args.run:
        label, _, path = spec.partition("=")
        if not label or not path:
            raise SystemExit("--run attend label=chemin.json")
        runs.append((label, json.loads(Path(path).read_text(encoding="utf-8"))))
    if not 2 <= len(runs) <= 4:
        raise SystemExit("Entre 2 et 4 collectes.")
    if len({data["questions_sha256"] for _, data in runs}) != 1:
        raise SystemExit("Les collectes ne portent pas sur le même jeu de questions.")
    by_label = {label: {r["id"]: r for r in data["responses"]} for label, data in runs}
    ids = [r["id"] for r in runs[0][1]["responses"]]
    rng = random.Random(args.seed)
    letters = "ABCD"[:len(runs)]
    key, rows = {}, []
    for case_id in ids:
        order = [label for label, _ in runs]
        rng.shuffle(order)
        key[case_id] = dict(zip(letters, order))
        row = {"id": case_id, "question": by_label[order[0]][case_id]["question"]}
        for letter, label in zip(letters, order):
            record = by_label[label].get(case_id, {})
            row[f"reponse_{letter}"] = record.get("answer") or f"[AUCUNE RÉPONSE : {record.get('error', 'absente')}]"
            row[f"sources_{letter}"] = _source_summary(record.get("sources"))
            row[f"note_{letter}"] = ""
            row[f"reference_inventee_{letter}"] = ""
            row[f"erreur_materielle_{letter}"] = ""
        row["commentaire"] = ""
        rows.append(row)
    with open(args.out_sheet, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    write_private_json(Path(args.out_key), {"seed": args.seed, "key": key,
                                            "questions_sha256": runs[0][1]["questions_sha256"]})
    print(f"Feuille anonymisée : {args.out_sheet} ({len(rows)} questions). "
          f"Valeurs de note : {', '.join(GRADES)} ; réf. inventée / erreur matérielle : OUI|NON.")
    print(f"Ne pas ouvrir {args.out_key} avant la fin de la notation.")
    return 0


# ----------------------------------------------------------------------------- scores
def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def cmd_score(args) -> int:
    key = json.loads(Path(args.key).read_text(encoding="utf-8"))["key"]
    runs = {}
    for spec in args.run:
        label, _, path = spec.partition("=")
        runs[label] = {r["id"]: r for r in json.loads(Path(path).read_text(encoding="utf-8"))["responses"]}
    stats: dict[str, dict] = {}
    with open(args.sheet, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for letter, label in key[row["id"]].items():
            note = (row.get(f"note_{letter}") or "").strip().upper()
            invented = (row.get(f"reference_inventee_{letter}") or "").strip().upper()
            material = (row.get(f"erreur_materielle_{letter}") or "").strip().upper()
            if not (note and invented and material) and not args.allow_partial:
                raise SystemExit(f"Ligne {row['id']} (réponse {letter}) non notée : notation incomplète.")
            if not note:
                continue
            if note not in GRADES or invented not in YES_NO or material not in YES_NO:
                raise SystemExit(f"Valeur invalide pour {row['id']} {letter}.")
            entry = stats.setdefault(label, {"n": 0, "utile_et_correcte": 0, "reference_inventee": 0,
                                             "erreur_materielle": 0, "latences_ms": [], **{g: 0 for g in GRADES}})
            entry["n"] += 1
            entry[note] += 1
            entry["reference_inventee"] += invented == "OUI"
            entry["erreur_materielle"] += material == "OUI"
            if note in ("CORRECTE", "PARTIELLE_UTILE") and invented == "NON" and material == "NON":
                entry["utile_et_correcte"] += 1
            elapsed = runs.get(label, {}).get(row["id"], {}).get("elapsed_ms")
            if isinstance(elapsed, int):
                entry["latences_ms"].append(elapsed)
    report = {}
    for label, entry in stats.items():
        low, high = wilson(entry["utile_et_correcte"], entry["n"])
        latencies = entry.pop("latences_ms")
        report[label] = {**entry, "taux_utile_et_correcte": round(entry["utile_et_correcte"] / entry["n"], 3),
                         "intervalle_95": [round(low, 3), round(high, 3)],
                         "latence_mediane_ms": int(statistics.median(latencies)) if latencies else None}
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for label, entry in report.items():
        print(f"{label}: utile et correcte {entry['utile_et_correcte']}/{entry['n']} "
              f"({entry['taux_utile_et_correcte']:.0%}, IC95 {entry['intervalle_95']}) ; "
              f"fausses {entry['FAUSSE']} ; abstentions injustifiées {entry['ABSTENTION_INJUSTIFIEE']} ; "
              f"références inventées {entry['reference_inventee']} ; erreurs matérielles {entry['erreur_materielle']}")
    print("Un petit échantillon donne un intervalle large : ne pas conclure sur quelques points d'écart.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--dataset", action="append", required=True)
    c.add_argument("--ids", help="liste d'identifiants séparés par des virgules")
    c.add_argument("--label", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--base-url", default="http://127.0.0.1:18000")
    c.add_argument("--employer", default="NATIONAL")
    c.add_argument("--embed", default="none", choices=("none", "fastembed"))
    c.add_argument("--timeout", type=int, default=240)
    c.add_argument("--pause", type=float, default=8.0, help="secondes entre deux questions (quotas)")
    c.add_argument("--backoff", type=float, default=90.0, help="pause après un HTTP 429")
    c.add_argument("--resume", action="store_true")
    c.add_argument("--no-auth", action="store_true")
    c.set_defaults(func=cmd_collect)
    p = sub.add_parser("pair")
    p.add_argument("--run", action="append", required=True, help="label=fichier.json")
    p.add_argument("--seed", type=int, default=20261209)
    p.add_argument("--out-sheet", required=True)
    p.add_argument("--out-key", required=True)
    p.set_defaults(func=cmd_pair)
    s = sub.add_parser("score")
    s.add_argument("--sheet", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--run", action="append", default=[], help="label=fichier.json (latences)")
    s.add_argument("--out", required=True)
    s.add_argument("--allow-partial", action="store_true")
    s.set_defaults(func=cmd_score)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
