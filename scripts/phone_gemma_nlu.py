#!/usr/bin/env python3
"""Local public-fixture classification smoke test; no credentials or private questions."""
import argparse
import os
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, ProxyHandler, build_opener

URL = "http://127.0.0.1:8766/v1/chat/completions"
LOCAL_BACKEND = os.environ.get("DIKEVIA_PHONE_BACKEND") == "local"
REMOTE = ("http://127.0.0.1:18000" if LOCAL_BACKEND else "https://dikevia-vector-beta-staging.onrender.com") + "/api/v1/internal/gemma-nlu"
PUBLIC_TERMS = (
    "temps de travail",
    "temps partiel",
    "temps partiel therapeutique",
    "temps non complet",
    "heures supplementaires",
    "heures sup",
    "ihts",
    "astreinte",
    "annualisation",
    "repos compensateur",
    "travail de nuit",
    "travail le dimanche",
    "sanction",
    "discipline",
    "conseil de discipline",
    "avertissement",
    "blame",
    "revocation",
    "exclusion temporaire",
    "dossier individuel",
    "rapport hierarchique",
    "insuffisance professionnelle",
    "radiation des cadres",
    "licenciement",
    "fin de contrat",
    "renouvellement",
    "non renouvellement",
    "recrutement",
    "periode d essai",
    "titularisation",
    "stagiaire",
    "fonctionnaire",
    "contractuel",
    "cdd",
    "cdi",
    "syndicat",
    "droit syndical",
    "cst",
    "cap",
    "ccp",
    "formation specialisee",
    "credit d heures",
    "decharge syndicale",
    "autorisation speciale d absence",
    "asa",
    "greve",
    "droit de retrait",
    "charge de travail",
    "sous effectif",
    "risques professionnels",
    "risques psychosociaux",
    "sante et securite",
    "accident de service",
    "maladie professionnelle",
    "citis",
    "conge maladie",
    "clm",
    "cld",
    "cmo",
    "inaptitude",
    "reclassement",
    "handicap",
    "rqth",
    "amenagement du poste",
    "medecine preventive",
    "harcelement",
    "agression",
    "protection fonctionnelle",
    "discrimination",
    "remuneration",
    "traitement indiciaire",
    "regime indemnitaire",
    "rifseep",
    "ifse",
    "nbi",
    "qpv",
    "prime",
    "indemnite",
    "conges annuels",
    "conge annuel",
    "conge parental",
    "conge maternite",
    "conge paternite",
    "compte epargne temps",
    "cet",
    "retraite",
    "pension",
    "teletravail",
    "formation professionnelle",
    "cpf",
    "avancement",
    "promotion interne",
    "entretien professionnel",
    "mobilite",
    "mutation",
    "detachement",
    "disponibilite",
    "demission",
    "droit a la formation",
    "deontologie",
    "cumul d activites",
    "obligation de reserve",
    "secret professionnel",
    "lanceur d alerte",
    "recours",
    "contestation",
    "delai",
    "prescription",
    "preuve",
    "demande",
    "refus",
    "eligibilite",
    "calcul",
    "motivation",
    "procedure",
    "jurisprudence",
    "competence",
    "egalite",
    "conditions",
    "obligation",
)
PUBLIC_PREFIX = "fonction publique territoriale"


def public_query_from_terms(terms):
    if (not isinstance(terms, (list, tuple)) or len(terms) > 16
            or any(type(term) is not str or term not in PUBLIC_TERMS for term in terms)
            or len(set(terms)) != len(terms)):
        raise ValueError("Invalid public legal vocabulary")
    result = PUBLIC_PREFIX
    for term in terms:
        if len(result) + len(term) + 3 > 500:
            break
        result += " ; " + term
    return result


LABELS = {
    "WORKING_TIME": "heures supplémentaires, temps de travail, temps partiel",
    "DISCIPLINE": "sanctions, procédure disciplinaire",
    "UNION_RIGHTS": "droits syndicaux, comité social territorial (CST), formation spécialisée",
    "HARASSMENT_AND_PROTECTION": "protection fonctionnelle, harcèlement",
    "REMUNERATION": "rémunération, régime indemnitaire, traitement, NBI, IFSE",
    "LEAVE": "congés, absences, compte épargne temps",
    "CAREER": "carrière, avancement, mobilité, promotion, mutation",
    "EMPLOYMENT": "recrutement, contrat, licenciement, titularisation",
    "HEALTH_AND_SAFETY": "santé, sécurité, accident, maladie, reclassement",
    "RETIREMENT": "retraite, pension",
    "TRAINING": "formation professionnelle, CPF",
    "TELEWORK": "télétravail",
    "ETHICS": "déontologie, obligations, cumul activités",
    "RECOURSE": "recours administratif, contentieux, délais",
    "UNCLASSIFIED": "autre sujet ou incertitude",
}
CASES = (
    ("Mon employeur refuse de payer mes heures supplémentaires.", "WORKING_TIME"),
    ("On envisage de me sanctionner sans me laisser consulter mon dossier.", "DISCIPLINE"),
    ("Les élus du CST peuvent-ils recevoir les documents avant la réunion ?", "UNION_RIGHTS"),
    ("Un agent demande la protection fonctionnelle après des menaces.", "HARASSMENT_AND_PROTECTION"),
    ("Quelles sont les règles du temps partiel dans la fonction publique territoriale ?", "WORKING_TIME"),
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def payload(question, *, plan=False, personal=False):
    if personal:
        if not plan or not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
            raise ValueError("Invalid personal question")
    elif question not in {q for q, _ in CASES}:
        parts = question.split(" ; ")
        if not parts or parts[0] != PUBLIC_PREFIX or public_query_from_terms(parts[1:]) != question:
            raise ValueError("Public legal vocabulary only")
    instruction = (
        "Analyse les axes de recherche en droit de la fonction publique territoriale française. "
        "Choisis de un à trois codes pertinents, dans l'ordre de priorité, séparés par |. "
        "Identifie la demande réelle et distingue le demandeur, les tiers et les circonstances. "
        "Ne confonds pas le sujet du contexte avec l’objet de la demande. UNCLASSIFIED seul si aucun. "
        "N'ajoute aucune explication, citation, conseil ni code absent de la liste : "
        if plan else
        "Classification en droit de la fonction publique territoriale française. Choisis uniquement un code de la liste, sans explication ni conseil : "
    )
    return {
        "messages": [
            {"role": "system", "content": instruction + "; ".join(f"{k}: {v}" for k, v in LABELS.items())},
            {"role": "user", "content": question if personal else re.sub(r"\bCST\b", "comité social territorial (CST)", question)},
        ],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0,
        "max_tokens": 64 if plan else 24,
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


def parse_plan(result):
    choice = result["choices"][0]
    content = choice["message"]["content"]
    if choice.get("finish_reason") != "stop" or not isinstance(content, str):
        raise ValueError("Incomplete plan")
    labels = [label.strip() for label in content.split("|")]
    if (not 1 <= len(labels) <= 3 or len(set(labels)) != len(labels)
            or any(label not in LABELS for label in labels)
            or ("UNCLASSIFIED" in labels and len(labels) != 1)):
        raise ValueError("Invalid plan")
    return labels


def classify(question, timeout=20, *, plan=False, personal=False):
    req = Request(URL, data=json.dumps(payload(question, plan=plan, personal=personal)).encode(), headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
        raw = response.read(32769)
    if len(raw) > 32768:
        raise ValueError("Response too large")
    result = json.loads(raw)
    return parse_plan(result) if plan else parse(result)


def smoke():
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


def remote_call(token, endpoint, data=None, timeout=3, *, ready=True):
    if endpoint not in ("claim", "complete"):
        raise ValueError("Invalid endpoint")
    raw = json.dumps(data).encode() if data is not None else None
    suffix = "?protocol=3&plan=true" if endpoint == "claim" else ""
    if endpoint == "claim" and not ready:
        suffix += "&ready=false"
    req = Request(REMOTE + "/" + endpoint + suffix, data=raw, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json",
    })
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
        raw = response.read(4097)
    if len(raw) > 4096:
        raise ValueError("Response too large")
    return json.loads(raw)


def question_for_job(job):
    if not isinstance(job, dict) or set(job) not in ({"id", "case"}, {"id", "terms"}, {"id", "terms", "plan"}, {"id", "question", "plan"}):
        raise ValueError("Invalid job")
    if not isinstance(job["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", job["id"]):
        raise ValueError("Invalid job ID")
    if "question" in job:
        question = job["question"]
        if job["plan"] is not True or not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
            raise ValueError("Invalid personal question")
        return question
    if "terms" in job:
        if "plan" in job and job["plan"] is not True:
            raise ValueError("Invalid plan flag")
        return public_query_from_terms(job["terms"])
    if type(job["case"]) is not int or not 0 <= job["case"] < len(CASES):
        raise ValueError("Invalid case")
    return CASES[job["case"]][0]


def run_worker(seconds):
    token_path = Path.home() / ".dikevia/local-model-token" if LOCAL_BACKEND else Path(os.environ.get("DIKEVIA_PHONE_WORKER_HOME", str(Path(__file__).resolve().parent))) / ".render-probe-token"
    token = token_path.read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid token format")
    deadline = time.monotonic() + seconds
    failures = completed = 0
    connected = False
    while time.monotonic() < deadline:
        try:
            job = remote_call(token, "claim", timeout=min(3, deadline - time.monotonic()))["job"]
        except HTTPError as exc:
            if exc.code not in (408, 500, 502, 503, 504):
                print("GEMMA_WORKER_HTTP_ERROR", exc.code, flush=True)
                return 1
            job = None
            failures += 1
        except OSError:
            job = None
            failures += 1
        else:
            failures = 0
            if not connected:
                print("GEMMA_WORKER_CONNECTED", flush=True)
                connected = True
        if failures >= 5:
            print("GEMMA_WORKER_CONNECTION_FAILED", flush=True)
            return 1
        if job is None:
            time.sleep(min(2, 0.4 * 2 ** failures, max(0, deadline - time.monotonic())))
            continue
        try:
            question = question_for_job(job)
        except (ValueError, KeyError, TypeError):
            print("GEMMA_INVALID_JOB", flush=True)
            continue
        plan = job.get("plan") is True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        started = time.monotonic()
        try:
            label = classify(question, timeout=min(12, remaining), plan=plan, personal="question" in job)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            print("GEMMA_LOCAL_ERROR", type(exc).__name__, flush=True)
            continue
        print("GEMMA_LOCAL_OK", label, round((time.monotonic() - started) * 1000), "ms", flush=True)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            response = {"id": job["id"], "labels" if plan else "label": label}
            result = remote_call(token, "complete", response, timeout=min(2, remaining))
        except (OSError, ValueError):
            print("GEMMA_RESULT_UNCONFIRMED", flush=True)
            continue
        if result.get("accepted") is True:
            completed += 1
            print("GEMMA_TASK_COMPLETED", completed, flush=True)
    print("GEMMA_WORKER_STOPPED", completed, flush=True)
    return 0


def duration_seconds(value):
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("Durée entière requise.") from None
    if not 30 <= seconds <= 14400:
        raise argparse.ArgumentTypeError("Durée comprise entre 30 et 14400 secondes.")
    return seconds


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--seconds", type=duration_seconds, default=180)
    args = parser.parse_args()
    return run_worker(args.seconds) if args.worker else smoke()


if __name__ == "__main__":
    raise SystemExit(main())
