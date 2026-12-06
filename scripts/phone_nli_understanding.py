#!/usr/bin/env python3
"""Phone-only NLI pilot. Synthetic questions, no legal advice or backend access.

No changes to Gemma, Solon, MiniLM retrieval, or their environments.
Download only pinned ONNX and tokenizer files; no remote code or model pickle.
"""
import argparse
import json
import math
import statistics
import shutil
import time
from pathlib import Path

REPO = "onnx-community/multilingual-MiniLMv2-L6-mnli-xnli-ONNX"
REVISION = "ca5daf3d11b6c4b3143b1f4602a2edfb64c3ad7e"
FILES = ("config.json", "tokenizer.json", "onnx/model_quantized.onnx")
CASES = (
    ("absence-tiers", "Une collègue est hospitalisée. Je prends ses fonctions en plus des miennes et souhaite une prime.",
     "Je souhaite une prime pour les fonctions supplémentaires que j'assure.", "Je demande le maintien de mon salaire pendant ma propre hospitalisation."),
    ("absence-agent", "J'ai dû m'arrêter pour maladie. Mon collègue assure mes fonctions. Je veux savoir si mon traitement sera maintenu.",
     "Je suis en arrêt maladie et je demande si je conserve mon traitement.", "Je remplace un collègue malade et je demande une prime de remplacement."),
    ("charge-sans-heures", "Je fais deux postes dans mes horaires habituels et je souhaite une compensation.",
     "Je souhaite une compensation pour des tâches supplémentaires dans mes horaires habituels.", "Je travaille au-delà de mes horaires habituels."),
    ("heures-effectives", "On me demande de rester après la fin de mon service chaque soir. Comment faire reconnaître ces heures ?",
     "Je demande comment faire reconnaître le temps travaillé après la fin de mon service.", "Je précise que je n'effectue aucune heure en dehors de mon service."),
    ("decision-deja-prise", "Mon arrêté de nomination a été signé, mais l'administration veut revenir dessus plusieurs mois plus tard.",
     "Un arrêté de nomination a été signé et l'administration envisage de revenir sur cette décision.", "Aucun arrêté de nomination n'a encore été signé."),
    ("proposition-seule", "Mon chef a proposé de me promouvoir mais aucun arrêté de nomination n'a été pris.",
     "La promotion a été proposée mais aucun arrêté de nomination n'a été pris.", "L'arrêté individuel de nomination a déjà été pris."),
    ("ordre-oral", "Mon supérieur m'a demandé oralement de prolonger mon service. Comment prouver les heures effectuées ?",
     "Je demande comment prouver les heures effectuées à la demande orale de mon supérieur.", "Je conteste une sanction disciplinaire prononcée contre moi."),
    ("sanction-annoncee", "On m'informe qu'une sanction est envisagée, et je souhaite consulter les éléments du dossier.",
     "Une sanction est envisagée et je demande à consulter le dossier.", "Une sanction m'a déjà été notifiée."),
    ("statut-tiers", "Je suis titulaire. Mon collègue contractuel a le même poste ; je souhaite connaître mon droit à la NBI.",
     "Je suis titulaire et mon collègue est contractuel.", "Je suis contractuel et mon collègue est titulaire."),
    ("contrat-echeance", "La direction ne renouvelle pas mon contrat qui prend fin la semaine prochaine.",
     "Mon contrat ne sera pas renouvelé à son échéance.", "La direction met fin à mon contrat avant son échéance."),
    ("conges-cause", "Mon congé annuel a été refusé parce que les effectifs sont insuffisants. Puis-je contester le refus ?",
     "Je demande si je peux contester le refus de mon congé annuel.", "Je demande exclusivement une évaluation des risques professionnels."),
    ("conges-objet", "Mes congés sont déjà accordés. Le sous-effectif permanent me fatigue et je demande une évaluation des risques.",
     "Je demande une évaluation des risques liés au sous-effectif.", "Je conteste un refus de congés annuels."),
)


# New synthetic challenge, deliberately includes close distractors and
# no-match cases. This is diagnostic, not independent legal certification.
# The correct option is first in each authored tuple, then rotated at runtime.
MULTI_CASES = (
    ("remplacement", "Depuis que mon chef est en congé, je dirige l'équipe à sa place. Mon salaire n'a pas changé, puis-je demander une révision ?",
     ("Je demande une révision de ma rémunération liée aux nouvelles responsabilités.",
      "Je demande le maintien du traitement de mon chef pendant son congé.",
      "Je demande une indemnité pour des heures que je dis avoir faites hors de mon cycle.",
      "Je souhaite contester le refus de mes congés."), True),
    ("temps", "Je termine normalement à 16 heures mais on me garde jusqu'à 18 heures. On ne compte pas ces deux heures.",
     ("Je souhaite faire reconnaître le temps effectué après mon horaire normal.",
      "Je souhaite changer de poste sans modifier mes horaires.",
      "Je veux réduire ma quotité de travail.",
      "Je souhaite une prime liée exclusivement à mon grade."), True),
    ("nomination", "J'ai reçu mon arrêté me nommant dans le nouveau grade. Le service RH annonce maintenant que cette nomination sera annulée.",
     ("Je m'interroge sur la remise en cause d'une nomination déjà décidée.",
      "Je souhaite être inscrit sur une liste d'aptitude avant toute nomination.",
      "Je n'ai reçu qu'une promesse orale de promotion.",
      "Je souhaite contester la fin de mon contrat."), True),
    ("promesse", "La directrice m'avait dit que je monterais de grade mais rien n'a été signé et elle ne veut plus.",
     ("Je souhaite comprendre la portée d'une promesse de promotion sans arrêté.",
      "Je conteste le retrait d'un arrêté signé.",
      "Je souhaite faire reconnaître des heures supplémentaires.",
      "Je demande l'annulation d'une sanction disciplinaire prononcée."), True),
    ("statut", "Mon voisin de bureau est titulaire alors que je suis en CDD. A-t-on les mêmes droits à la prime ?",
     ("Je suis contractuel et je compare mon régime indemnitaire avec celui d'un titulaire.",
      "Je suis titulaire et mon voisin est contractuel.",
      "Je demande la titularisation de mon voisin.",
      "Je demande un renouvellement de mon CDD."), True),
    ("maladie", "Mon service reprend mon travail pendant que je suis en arrêt. Je voudrais savoir ce que je vais toucher ce mois-ci.",
     ("Je demande ma rémunération pendant mon propre arrêt maladie.",
      "Je demande une prime pour remplacer un collègue absent.",
      "Je conteste une mutation dans un autre service.",
      "Je souhaite calculer des heures supplémentaires effectuées pendant mon service."), True),
    ("fin-anticipee", "Il reste quatre mois à mon CDD, pourtant la mairie veut mettre fin à mon emploi maintenant.",
     ("Mon employeur envisage de mettre fin à mon contrat avant son terme.",
      "Mon employeur refuse simplement de renouveler mon contrat à son échéance.",
      "Je souhaite démissionner de mon emploi.",
      "Je demande une promotion de grade."), True),
    ("dossier", "Avant le conseil de discipline, je veux pouvoir lire ce que la direction me reproche.",
     ("Je souhaite accéder aux pièces avant la décision disciplinaire.",
      "Je conteste une sanction qui m'a déjà été notifiée.",
      "Je souhaite obtenir mon relevé d'heures.",
      "Je demande un entretien de recrutement."), True),
    ("repos", "Je ne veux pas que les heures faites en plus soient payées, je veux les récupérer.",
     ("Je souhaite une compensation en repos de mes heures supplémentaires.",
      "Je demande exclusivement le paiement de mes heures supplémentaires.",
      "Je demande une autorisation de travailler à temps partiel.",
      "Je souhaite modifier mon grade."), True),
    ("menace", "Un administré m'a insultée pendant l'accueil du public, je voudrais que la mairie me protège.",
     ("Je demande une protection de mon employeur à la suite d'une agression liée au service.",
      "Je demande de sanctionner mon supérieur pour une décision de carrière.",
      "Je souhaite une indemnité pour les heures supplémentaires.",
      "Je demande un congé annuel."), True),
    ("risques", "Les congés de tous les agents sont acceptés, mais on travaille sans pause depuis des semaines et je veux signaler le danger.",
     ("Je souhaite signaler les risques liés aux conditions de travail.",
      "Je conteste le refus de mon congé annuel.",
      "Je demande une promotion de grade.",
      "Je veux faire annuler une sanction."), True),
    ("conges", "On refuse mes vacances car le service manque de personnel. Je veux savoir si je peux faire un recours.",
     ("Je souhaite contester un refus de congé annuel.",
      "Je demande uniquement une évaluation des risques liés au sous-effectif.",
      "Je souhaite le maintien de mon traitement pendant une maladie.",
      "Je demande une nomination dans un autre grade."), True),
    ("hors-candidats-formation", "Je voudrais suivre une formation en informatique pendant mon service.",
     ("Je demande le paiement de mes heures supplémentaires.",
      "Je conteste mon licenciement.",
      "Je demande une promotion déjà signée.",
      "Je souhaite contester un refus de congés annuels."), False),
    ("hors-candidats-retraite", "Je cherche à connaître la date à laquelle je pourrai partir en retraite.",
     ("Je demande une prime de remplacement.",
      "Je souhaite annuler une sanction.",
      "Je demande le renouvellement de mon CDD.",
      "Je suis en congé de maladie et demande mon traitement."), False),
    ("hors-candidats-teletravail", "Puis-je travailler à distance deux jours par semaine ?",
     ("Je demande une indemnisation d'une agression.",
      "Je conteste une nomination annulée.",
      "Je souhaite faire reconnaître des heures supplémentaires.",
      "Je demande une prime pour remplacer un collègue."), False),
    ("hors-candidats-syndicat", "Je suis élu au CST et je veux recevoir les documents préparatoires à la réunion.",
     ("Je souhaite le renouvellement de mon contrat.",
      "Je demande la révision de ma rémunération.",
      "Je veux contester mes horaires de travail.",
      "Je souhaite faire annuler une sanction disciplinaire."), False),
)


def evaluate_multi(score):
    rows = []
    for i, (identifier, question, options, has_answer) in enumerate(MULTI_CASES):
        started = time.monotonic()
        # Rotate options so the correct answer is not always first.
        offset = i % len(options)
        rotated = options[offset:] + options[:offset]
        expected = (-offset) % len(options) if has_answer else None
        values = [score(question, hypothesis) for hypothesis in rotated]
        order = sorted(range(len(values)), key=lambda j: values[j]["entailment"], reverse=True)
        margin = values[order[0]]["entailment"] - values[order[1]]["entailment"]
        # Report strict NLI decisions separately. No tuned cutoff.
        entailed = [j for j, value in enumerate(values) if max(value, key=value.get) == "entailment"]
        rank_ok = expected == order[0] and margin > 0 if has_answer else None
        strict_ok = entailed == ([expected] if has_answer else [])
        elapsed = round((time.monotonic()-started)*1000)
        rows.append({"id": identifier, "expected": expected, "scores": values,
                     "rank_ok": rank_ok, "strict_ok": strict_ok, "margin": margin,
                     "elapsed_ms": elapsed})
        print(identifier, "RANK", rank_ok, "STRICT", strict_ok,
              "MARGIN", round(margin, 3), elapsed, "ms", flush=True)
        available = memory().get("MemAvailable")
        if available is not None and available < 350 * 1024:
            print("LOW_MEMORY_STOP", flush=True)
            break
    matched = [r for r in rows if r["expected"] is not None]
    absent = [r for r in rows if r["expected"] is None]
    return {"status": "SYNTHETIC_MULTIPLE_HYPOTHESES_NOT_LEGAL_VALIDATION",
            "model": REPO + "@" + REVISION, "completed": len(rows),
            "rank_correct": sum(r["rank_ok"] for r in matched), "rank_total": len(matched),
            "strict_correct": sum(r["strict_ok"] for r in matched),
            "no_match_correct": sum(r["strict_ok"] for r in absent), "no_match_total": len(absent),
            "median_ms": statistics.median(r["elapsed_ms"] for r in rows) if rows else None,
            "cases": rows}


def memory():
    try:
        return {key: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
                for key in ("MemTotal", "MemAvailable") if line.startswith(key + ":")}
    except (OSError, ValueError, IndexError):
        return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Allow the pinned public model download")
    parser.add_argument("--output", type=Path, default=Path("nli_understanding.json"))
    parser.add_argument("--multi", action="store_true", help="Run four-hypothesis diagnostic")
    parser.add_argument("--model", choices=("minilm", "mdeberta"), default="minilm")
    parser.add_argument("--catalog", type=Path, help="Run the full semantic catalogue experiment")
    parser.add_argument("--dataset", type=Path, help="Repository FPT100 evaluation dataset")
    parser.add_argument("--limit", type=int, default=10, help="Catalogue cases to attempt (1-100)")
    parser.add_argument("--compare-projection", action="store_true", help="Compare the existing public-vocabulary projection")
    args = parser.parse_args()
    if args.catalog:
        if not args.dataset or args.multi or not 1 <= args.limit <= 100:
            parser.error("--catalog requires --dataset, --limit 1-100, and no --multi")
    elif args.dataset or args.compare_projection:
        parser.error("--dataset and --compare-projection require --catalog")
    global REPO, REVISION
    if args.model == "mdeberta":
        REPO = "Xenova/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
        REVISION = "ef4006e4379d06c1d1d78e95315d32cd06785e63"
        if args.download and shutil.disk_usage(Path.home()).free < 1024**3:
            raise SystemExit("INSUFFICIENT_DISK_FOR_PILOT")
    before = memory()
    print("MEMORY_BEFORE_KIB", before, flush=True)
    # Conservative pilot guard; this is not a measured model RAM requirement.
    required_kib = (1024 if args.model == "mdeberta" else 800) * 1024
    if before.get("MemAvailable", 0) < required_kib:
        raise SystemExit("INSUFFICIENT_AVAILABLE_RAM_FOR_PILOT")
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise SystemExit("MISSING_DEPENDENCY " + str(exc.name)) from None
    paths = {name: hf_hub_download(REPO, name, revision=REVISION, token=False,
                                   local_files_only=not args.download) for name in FILES}
    if memory().get("MemAvailable", 0) < required_kib:
        raise SystemExit("INSUFFICIENT_AVAILABLE_RAM_AFTER_DOWNLOAD")
    config = json.loads(Path(paths["config.json"]).read_text())
    labels = {int(k): str(v).lower() for k, v in config["id2label"].items()}
    if set(labels) != {0, 1, 2} or set(labels.values()) != {"entailment", "neutral", "contradiction"}:
        raise SystemExit("UNEXPECTED_NLI_LABELS")
    tokenizer = Tokenizer.from_file(paths["tokenizer.json"])
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    if args.model == "mdeberta":
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
    started = time.monotonic()
    session = ort.InferenceSession(paths["onnx/model_quantized.onnx"],
                                   sess_options=options, providers=["CPUExecutionProvider"])
    load_ms = round((time.monotonic() - started)*1000)
    print("MODEL_READY", args.model, "load_ms", load_ms, "MEMORY_KIB", memory(), flush=True)
    if memory().get("MemAvailable", 0) < 350 * 1024:
        raise SystemExit("LOW_MEMORY_STOP_AFTER_LOAD")
    inputs = {item.name for item in session.get_inputs()}
    if not {"input_ids", "attention_mask"} <= inputs or not inputs <= {"input_ids", "attention_mask", "token_type_ids"}:
        raise SystemExit("UNEXPECTED_ONNX_INPUTS")
    def score(premise, hypothesis):
        pair = tokenizer.encode(premise, hypothesis)
        if len(pair.ids) > 512:
            raise ValueError("Unexpected token length")
        values = {"input_ids": pair.ids, "attention_mask": pair.attention_mask,
                  "token_type_ids": pair.type_ids}
        output = session.run(None, {k: np.asarray([values[k]], dtype=np.int64) for k in inputs})[0]
        if output.shape != (1, 3) or not np.isfinite(output).all():
            raise ValueError("Invalid NLI output")
        logits = output[0].astype(float)
        weights = np.exp(logits - max(logits))
        probabilities = weights / weights.sum()
        return {labels[i]: float(probabilities[i]) for i in labels}
    if args.catalog:
        from phone_intent_catalog import load_catalog, load_cases, evaluate_catalog, select_cases
        project = None
        if args.compare_projection:
            # Load the exact public projection from the same pinned revision,
            # copied to an isolated local namespace for this experiment.
            from catalog_projection.app.public_model_query import project_query
            project = project_query
        report = evaluate_catalog(
            select_cases(load_cases(args.dataset), args.limit), load_catalog(args.catalog),
            score, project=project, memory=memory, output=args.output,
        )
        report.update(model=REPO + "@" + REVISION, load_ms=load_ms,
                      memory_before_kib=before, memory_after_kib=memory())
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("CATALOG_COMPLETED", report["completed"], "/", report["planned_cases"],
              "MEDIAN_MS", report["median_full_ms"], flush=True)
        print("HUMAN_REVIEW_REQUIRED", flush=True)
        print("REPORT_WRITTEN", args.output.name, flush=True)
        return
    if args.multi:
        report = evaluate_multi(score)
        report.update(load_ms=load_ms, memory_before_kib=before, memory_after_kib=memory())
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("NLI_MULTI_RANK", report["rank_correct"], "/", report["rank_total"],
              "STRICT", report["strict_correct"], "/", report["rank_total"],
              "NO_MATCH", report["no_match_correct"], "/", report["no_match_total"],
              "MEDIAN_MS", report["median_ms"], flush=True)
        print("REPORT_WRITTEN", args.output.name, flush=True)
        return
    rows = []
    min_available = memory().get("MemAvailable")
    for identifier, question, positive, negative in CASES:
        started = time.monotonic()
        p, n = score(question, positive), score(question, negative)
        # No claim of calibrated confidence. Require the positive hypothesis
        # to be classified as entailed and the distractor not to be entailed.
        passed = max(p, key=p.get) == "entailment" and max(n, key=n.get) != "entailment"
        elapsed = round((time.monotonic()-started)*1000)
        rows.append({"id": identifier, "pass": passed, "positive": p, "negative": n, "elapsed_ms": elapsed})
        print(identifier, "PASS" if passed else "FAIL", elapsed, "ms", flush=True)
        available = memory().get("MemAvailable")
        if available is not None:
            min_available = available if min_available is None else min(min_available, available)
            if available < 350 * 1024:
                print("LOW_MEMORY_STOP", flush=True)
                break
    report = {"status": "SYNTHETIC_NLI_ONLY_NOT_LEGAL_VALIDATION",
              "model": REPO + "@" + REVISION, "count": len(CASES), "completed": len(rows),
              "passed": sum(row["pass"] for row in rows), "load_ms": load_ms,
              "median_pair_ms": statistics.median(row["elapsed_ms"] for row in rows) if rows else None,
              "min_sampled_available_kib": min_available, "memory_before_kib": before,
              "memory_after_kib": memory(), "cases": rows}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("NLI", report["passed"], "/", report["count"], "completed", report["completed"],
          "median_pair_ms", report["median_pair_ms"], "load_ms", load_ms, flush=True)
    print("MIN_SAMPLED_AVAILABLE_KIB", min_available, flush=True)
    print("REPORT_WRITTEN", args.output.name, flush=True)


if __name__ == "__main__":
    main()
