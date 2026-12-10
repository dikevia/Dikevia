"""Collecteur de recette : aucune notation automatique, anonymisation, scores uniquement après notation."""
import csv
import importlib.util
import json
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("collect_juris_responses", ROOT / "scripts" / "collect_juris_responses.py")
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


class _Args:
    pass


def _run(directory, label, answers):
    cases = [{"id": f"Q{i}", "question": f"Question {i} ?"} for i in range(1, 7)]
    data = {"benchmark": collector.BENCHMARK, "label": label, "questions_sha256": collector.questions_fingerprint(cases),
            "responses": [{"id": c["id"], "question": c["question"], "answer": answers(c["id"]), "elapsed_ms": 1000,
                           "sources": [{"title": "CGFP", "article": "L823-1"}]} for c in cases]}
    path = Path(directory) / f"{label}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_wilson_interval_is_wide_for_small_samples_and_bounded():
    low, high = collector.wilson(4, 5)
    assert 0.3 < low < 0.5 and 0.9 < high <= 1.0
    assert collector.wilson(0, 0) == (0.0, 0.0)


def test_load_cases_rejects_duplicate_ids_across_datasets():
    with tempfile.TemporaryDirectory() as tmp:
        one, two = Path(tmp, "a.json"), Path(tmp, "b.json")
        one.write_text(json.dumps({"cases": [{"id": "X", "question": "a ?"}]}), encoding="utf-8")
        two.write_text(json.dumps({"cases": [{"id": "X", "question": "b ?"}]}), encoding="utf-8")
        try:
            collector.load_cases([str(one), str(two)], None)
        except SystemExit as exc:
            assert "dupliqué" in str(exc)
        else:
            raise AssertionError("doublon accepté")


def test_blind_sheet_hides_labels_and_score_needs_complete_grading():
    with tempfile.TemporaryDirectory() as tmp:
        a = _run(tmp, "ancien", lambda i: f"réponse ancien {i}")
        b = _run(tmp, "nouveau", lambda i: f"réponse nouveau {i}")
        sheet, key = str(Path(tmp, "sheet.csv")), str(Path(tmp, "key.json"))
        args = _Args()
        args.run = [f"ancien={a}", f"nouveau={b}"]
        args.seed = 7
        args.out_sheet = sheet
        args.out_key = key
        assert collector.cmd_pair(args) == 0
        text = Path(sheet).read_text(encoding="utf-8-sig")
        assert "ancien" not in text.split("\n", 1)[0] and "nouveau" not in text.split("\n", 1)[0]
        rows = list(csv.DictReader(open(sheet, encoding="utf-8-sig", newline="")))
        mapping = json.loads(Path(key).read_text(encoding="utf-8"))["key"]
        assert len({tuple(v.values()) for v in mapping.values()}) == 2  # les deux ordres apparaissent

        scoring = _Args()
        scoring.sheet = sheet
        scoring.key = key
        scoring.run = []
        scoring.out = str(Path(tmp, "score.json"))
        scoring.allow_partial = False
        try:
            collector.cmd_score(scoring)
        except SystemExit as exc:
            assert "non notée" in str(exc)
        else:
            raise AssertionError("score calculé sans notation humaine")

        fields = list(rows[0])
        for row in rows:
            for letter in "AB":
                label = mapping[row["id"]][letter]
                row[f"note_{letter}"] = "CORRECTE" if label == "nouveau" else "FAUSSE"
                row[f"reference_inventee_{letter}"] = "NON"
                row[f"erreur_materielle_{letter}"] = "NON"
        with open(sheet, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        assert collector.cmd_score(scoring) == 0
        report = json.loads(Path(scoring.out).read_text(encoding="utf-8"))
        assert report["nouveau"]["utile_et_correcte"] == 6 and report["ancien"]["utile_et_correcte"] == 0
        assert report["ancien"]["FAUSSE"] == 6
