"""Offline strict public packet replay. Run with PYTHONPATH pointing at the backend to compare."""
import json
from collections import Counter
from pathlib import Path

from app.ai_provider import _compact_public_synthesis
from app.cgfp_relevance import search_cgfp
from app.config import settings


def main():
    root = Path(__file__).resolve().parents[1]
    cases = json.loads((root / "docs/quality/fpt_chatbot_eval_v1.json").read_text())["cases"]
    snapshot = json.loads((root / "corpus_national/index/CGFP_articles_2026-10-31.json").read_text())
    articles = {item["article"]: item["text"] for item in snapshot["articles"]}
    settings.juris_strict_citable_evidence_enabled = True
    settings.juris_literal_passage_contract_enabled = True
    settings.juris_groq_safe_compaction_enabled = False
    counts = Counter()
    for case in cases:
        hits = search_cgfp(case["question"], limit=1)["results"]
        if not hits:
            counts["no_hit"] += 1
            continue
        article = hits[0]["article"]
        text = articles[article]
        # Synthetic citable row isolates transport. It grants no legal authority.
        row = {"identifiant_source": "PREUVE_1", "titre": article, "extrait": text,
               "admissible_pour_citation": True, "axes_citables": []}
        packet = {"qualification_juridique_pre_recherche": {}, "extraits_documentaires_valides": [row],
                  "question_actuelle": case["question"], "date_de_reference_pour_la_recherche": "2026-12-12"}
        messages = _compact_public_synthesis(packet, {"PREUVE_1": text}, standard=False)
        if messages is None:
            counts["no_packet"] += 1
        else:
            actual = json.loads(messages[1]["content"])["extraits_documentaires_valides"][0]["extrait"]
            counts["whole" if actual == text else "cut"] += 1
    print(json.dumps({"scope": "OFFLINE_SINGLE_PUBLIC_ARTICLE", "cases": len(cases), "results": counts}))


if __name__ == "__main__":
    main()
