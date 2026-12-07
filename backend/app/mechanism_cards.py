"""Opt-in guidance cards. No legal claim can be grounded in a card.

Cards are drafts unless validated, current and independently supported by
the exact version IDs of the already verified public documentary pool.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date
from pathlib import Path

MODEL = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"
REQUIRED = {"id", "version", "a_reverifier_le", "valide_par", "description_routage",
            "conditions", "exclusions", "sources_a_verifier", "pieces", "delais", "demarches"}


def load_cards(directory: str | Path) -> list[dict]:
    """Fail closed on malformed records; do not activate unreviewed content."""
    result = []
    for path in sorted(Path(directory).glob("*.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(card, dict) or REQUIRED - card.keys():
            raise ValueError(f"{path.name}: fiche incomplète.")
        result.append(card)
    return result


def _vector(value) -> list[float] | None:
    if not isinstance(value, list) or len(value) != 384:
        return None
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in value):
        return None
    norm = math.sqrt(sum(x * x for x in value))
    return [x / norm for x in value] if norm > 0 else None


def _approved(card: dict, today: date, verified_ids: set[str]) -> bool:
    if not isinstance(card, dict) or REQUIRED - card.keys():
        return False
    reviewer = card.get("valide_par")
    if not isinstance(reviewer, str) or not reviewer.strip():
        return False
    try:
        version = date.fromisoformat(card["version"])
        review = date.fromisoformat(card["a_reverifier_le"])
    except (TypeError, ValueError):
        return False
    if not version <= today <= review or card.get("embedding_model") != MODEL:
        return False
    if not isinstance(card["description_routage"], str) or not card["description_routage"].strip():
        return False
    if not all(isinstance(card[key], list) and all(isinstance(x, str) and x.strip() for x in card[key])
               for key in ("conditions", "exclusions", "pieces", "delais", "demarches")):
        return False
    refs = card["sources_a_verifier"]
    if not isinstance(refs, list) or not refs:
        return False
    return all(isinstance(ref, dict)
               and isinstance(ref.get("source_version_id"), str)
               and re.fullmatch(r"(?:LEGIARTI|LEGITEXT)\d{12}", ref["source_version_id"])
               and ref["source_version_id"] in verified_ids for ref in refs)


def match_validated_cards(cards: list[dict], query_embedding, query_model: str | None,
                          verified_ids: set[str], *, today: date, threshold: float = 0.55) -> list[dict]:
    """No lexical fallback. Require identical model and all reviewed sources."""
    query = _vector(query_embedding)
    if query is None or query_model != MODEL or not 0 <= threshold <= 1:
        return []
    scored = []
    for card in cards:
        if not _approved(card, today, verified_ids):
            continue
        vector = _vector(card.get("embedding_384"))
        if vector is None:
            continue
        score = sum(a * b for a, b in zip(query, vector))
        if score >= threshold:
            scored.append((score, card))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [dict(card, routing_score=round(score, 4)) for score, card in scored[:1]]


def render_card_guidance(card: dict) -> str:
    """Render a reviewed work checklist, never an individual entitlement."""
    lines = ["Pistes de travail — fiche " + card["id"] + " (version " + card["version"] + ")",
             "CONDITIONNEL — à vérifier par le représentant syndical."]
    for key, label in (("conditions", "Conditions à examiner"), ("exclusions", "Points à écarter après contrôle"),
                       ("pieces", "Pièces à réunir"), ("demarches", "Démarches à envisager")):
        if card[key]:
            lines.append(label + " :")
            lines.extend("• " + item for item in card[key])
    # Delays must be independently calculated and verified; do not render them here.
    lines.append("Aucune conclusion individuelle ni échéance n'est déduite de cette fiche.")
    return "\n".join(lines)
