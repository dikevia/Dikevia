#!/usr/bin/env python3
"""Local synthetic evaluation of the existing Solon service. No Render or DB calls.

Use the existing phone model, test both passage orders, and report margins and
timings. No user dossiers, tokens or embeddings are exported.
"""
import argparse
import json
import math
import statistics
import time
from pathlib import Path
from urllib.request import Request, ProxyHandler, HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765/rank"

# Independent synthetic semantic contrasts; not legal determinations.
CASES = (
    ("absence-tiers", "Une collègue est hospitalisée. Je prends ses fonctions en plus des miennes et souhaite une prime.",
     "Réexamen du régime indemnitaire après attribution de responsabilités supplémentaires.",
     "Maintien de la rémunération de l'agent placé en congé de maladie."),
    ("absence-agent", "J'ai dû m'arrêter pour maladie. Mon collègue assure mes fonctions. Je veux savoir si mon traitement sera maintenu.",
     "Rémunération de l'agent pendant son propre congé de maladie.",
     "Compensation indemnitaire de l'agent qui reprend les fonctions d'un collègue absent."),
    ("charge-sans-heures", "Je fais deux postes dans mes horaires habituels et je souhaite une compensation.",
     "Réexamen des indemnités liées aux fonctions et sujétions en cas de responsabilités accrues.",
     "Indemnisation d'heures supplémentaires effectivement accomplies au-delà du cycle de travail."),
    ("heures-effectives", "On me demande de rester après la fin de mon service chaque soir. Comment faire reconnaître ces heures ?",
     "Décompte et compensation des heures de travail accomplies au-delà des horaires du cycle.",
     "Réexamen du groupe de fonctions sans dépassement de la durée du travail."),
    ("decision-deja-prise", "Mon arrêté de nomination a été signé, mais l'administration veut revenir dessus plusieurs mois plus tard.",
     "Retrait ou abrogation d'une décision individuelle de nomination créatrice de droits.",
     "Conditions pour être inscrit au tableau d'avancement avant toute nomination."),
    ("proposition-seule", "Mon chef a proposé de me promouvoir mais aucun arrêté de nomination n'a été pris.",
     "Conditions d'avancement de grade et distinction entre proposition et nomination.",
     "Retrait d'un arrêté individuel de nomination déjà signé."),
    ("ordre-oral", "Mon supérieur m'a demandé oralement de prolonger mon service. Comment prouver les heures effectuées ?",
     "Établissement des heures supplémentaires demandées par la hiérarchie et pièces justificatives.",
     "Contestation d'une sanction disciplinaire infligée pour désobéissance."),
    ("sanction-annoncée", "On m'informe qu'une sanction est envisagée, et je souhaite consulter les éléments du dossier.",
     "Accès au dossier individuel dans une procédure disciplinaire avant décision.",
     "Recours contre une sanction disciplinaire déjà prononcée et notifiée."),
    ("statut-tiers", "Je suis titulaire. Mon collègue contractuel a le même poste ; je souhaite connaître mon droit à la NBI.",
     "Conditions de nouvelle bonification indiciaire pour un fonctionnaire exerçant les fonctions concernées.",
     "Régime indemnitaire du contractuel territorial."),
    ("contrat-echeance", "La direction ne renouvelle pas mon contrat qui prend fin la semaine prochaine.",
     "Non-renouvellement du contrat arrivé à son terme.",
     "Licenciement avant le terme du contrat à durée déterminée."),
    ("conges-cause", "Mon congé annuel a été refusé parce que les effectifs sont insuffisants. Puis-je contester le refus ?",
     "Refus d'autorisation de congés annuels motivé par les nécessités de service et recours.",
     "Obligations de prévention liées aux risques psychosociaux du sous-effectif."),
    ("conges-objet", "Mes congés sont déjà accordés. Le sous-effectif permanent me fatigue et je demande une évaluation des risques.",
     "Prévention des risques professionnels et psychosociaux liés à la charge de travail.",
     "Contestation d'un refus de congés annuels."),
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def meminfo():
    try:
        lines = Path("/proc/meminfo").read_text().splitlines()
        return {key: int(line.split()[1]) for key in ("MemTotal", "MemAvailable")
                for line in lines if line.startswith(key + ":")}
    except (OSError, ValueError, IndexError):
        return {}


def scores_for(response, count):
    rows = response.get("ranking")
    if not isinstance(rows, list) or len(rows) != count:
        raise ValueError("Invalid ranking")
    scores = {}
    for row in rows:
        index, score = row["index"], row["score"]
        if (type(index) is not int or index in scores or not 0 <= index < count
                or type(score) not in (int, float) or not math.isfinite(score)
                or not -1.00001 <= score <= 1.00001):
            raise ValueError("Invalid score")
        scores[index] = score
    return scores


def rank(query, passages, token):
    request = Request(URL, data=json.dumps({"query": query, "passages": passages}).encode(),
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=20) as response:
        body = response.read(32769)
        if len(body) > 32768:
            raise ValueError("Oversized response")
    return scores_for(json.loads(body), len(passages))


def load_reference(path):
    dataset = json.loads(path.read_text(encoding="utf-8"))
    items = {item["id"]: item["text"] for item in dataset["items"]}
    return [(case["id"], *(items[case[k]] for k in ("query", "positive", "negative")))
            for case in dataset["cases"]]


def evaluate(cases, scorer):
    results = []
    for identifier, query, positive, negative in cases:
        row = {"id": identifier, "status": "OK", "trials": []}
        for passages, expected in (([positive, negative], 0), ([negative, positive], 1)):
            start = time.monotonic()
            try:
                scores = scorer(query, passages)
                margin = scores[expected] - scores[1-expected]
                row["trials"].append({"margin": margin, "pass": margin > 1e-9,
                                      "elapsed_ms": round((time.monotonic()-start)*1000)})
            except (OSError, ValueError, KeyError, TypeError) as exc:
                row["status"] = type(exc).__name__
                break
        row["pass"] = row["status"] == "OK" and len(row["trials"]) == 2 and all(
            trial["pass"] for trial in row["trials"])
        results.append(row)
        print(identifier, row["status"], "PASS" if row["pass"] else "FAIL", flush=True)
    completed = [r for r in results if r["status"] == "OK" and len(r["trials"]) == 2]
    trials = [t for r in completed for t in r["trials"]]
    return {"count": len(results), "completed": len(completed),
            "passed": sum(r["pass"] for r in results),
            "accuracy": sum(r["pass"] for r in results)/len(results) if results else None,
            "median_rank_ms": statistics.median(t["elapsed_ms"] for t in trials) if trials else None,
            "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, help="Existing FPT contrastive v1 JSON (optional)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    token = (ROOT / ".solon-token").read_text().strip()
    if not token:
        raise SystemExit("Local Solon token missing")
    before = meminfo()
    def scorer(q, p):
        return rank(q, p, token)
    report = {"status": "SYNTHETIC_SEMANTIC_ONLY_NOT_LEGAL_VALIDATION",
              "service": "EXISTING_LOCAL_SOLON", "memory_before_kib": before,
              "role_contrasts": evaluate(CASES, scorer)}
    if args.reference:
        report["reference_v1"] = evaluate(load_reference(args.reference), scorer)
    report["memory_after_kib"] = meminfo()
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for group in ("role_contrasts", "reference_v1"):
        if group in report:
            result = report[group]
            print(group, "passed", result["passed"], "/", result["count"],
                  "completed", result["completed"], "median_ms", result["median_rank_ms"], flush=True)
    print("MEMORY_BEFORE_KIB", before, flush=True)
    print("MEMORY_AFTER_KIB", report["memory_after_kib"], flush=True)
    print("REPORT_WRITTEN", args.output.name, flush=True)


if __name__ == "__main__":
    main()
