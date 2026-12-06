#!/usr/bin/env python3
"""Phone-only NLI pilot. Synthetic questions, no legal advice or backend access.

No changes to Gemma, Solon, MiniLM retrieval, or their environments.
Download only pinned ONNX and tokenizer files; no remote code or model pickle.
"""
import argparse
import json
import math
import statistics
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
    args = parser.parse_args()
    before = memory()
    print("MEMORY_BEFORE_KIB", before, flush=True)
    # Conservative pilot guard; this is not a measured model RAM requirement.
    if before.get("MemAvailable", 0) < 800 * 1024:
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
    config = json.loads(Path(paths["config.json"]).read_text())
    labels = {int(k): str(v).lower() for k, v in config["id2label"].items()}
    if set(labels) != {0, 1, 2} or set(labels.values()) != {"entailment", "neutral", "contradiction"}:
        raise SystemExit("UNEXPECTED_NLI_LABELS")
    tokenizer = Tokenizer.from_file(paths["tokenizer.json"])
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    started = time.monotonic()
    session = ort.InferenceSession(paths["onnx/model_quantized.onnx"],
                                   sess_options=options, providers=["CPUExecutionProvider"])
    load_ms = round((time.monotonic() - started)*1000)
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
