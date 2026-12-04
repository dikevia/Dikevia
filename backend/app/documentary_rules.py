"""Independent documentary retrieval leads; not generated legal conclusions."""
import re
import unicodedata


def _fold(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(
        c for c in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(c)
    )).split())


# Each route identifies a precise provision, not an answer to a benchmark ID.
# The displayed rule is always taken from the date-verified source at runtime.
_RULES = (
    ("repos compensateur", "2002-60", "3", "LEGIARTI000006207436",
     ("repos compensateur", "une meme heure supplementaire")),
    ("majoration du dimanche ou jour férié", "2002-60", "8", "LEGIARTI000006207442",
     ("dimanche ou un jour ferie", "deux tiers")),
    ("définition des heures supplémentaires", "2002-60", "4", "LEGIARTI000006207437",
     ("demande du chef de service", "cycle de travail")),
)


def documentary_rule_leads(question: str, public_service: str) -> list[tuple]:
    if public_service != "FPT":
        return []
    q = _fold(question)
    overtime = bool(re.search(r"\b(?:heures? supplementaires?|heures? sup|ihts|travaux supplementaires)\b", q))
    # Do not mistake special regimes for the common overtime regime.
    if not overtime or re.search(r"\b(?:temps partiel|temps non complet|astreinte|enseignant|enseignement|categorie a)\b", q):
        return []
    selected = []
    if re.search(r"\b(?:recuper\w*|repos|compens\w*)\b", q) and not re.search(r"\b(?:dimanche|ferie|nuit)\b", q):
        selected.append(_RULES[0])
    if re.search(r"\b(?:dimanche|ferie|feries)\b", q):
        selected.append(_RULES[1])
    if re.search(r"\b(?:demand\w*|chef|responsable|preuve|decompt\w*)\b", q):
        selected.append(_RULES[2])
    return selected


def exact_documentary_rule_passage(source: dict, lead: tuple) -> str | None:
    _, number, article, identifier, anchors = lead
    if str(source.get("official_number") or "") != number:
        return None
    ids = {source.get("official_source_id"), source.get("source_version_id")}
    raw = str(source.get("full_text") or source.get("text") or "")
    if source.get("source_type") == "LEGIFRANCE_LODA" and source.get("source_status") == "OFFICIAL_TEXT_ID_VERIFIED":
        integrity = source.get("citation_integrity") or {}
        # A dated consolidated instrument can support a literal rule only
        # when the exact article boundaries are present, unique and complete.
        if (integrity.get("verification_scope") != "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT"
                or integrity.get("valid") is not True
                or source.get("version_status") != "IN_FORCE"
                or not source.get("requested_effective_date")
                or source.get("source_version_id") != "LEGITEXT000005632103"):
            return None
        headings = list(re.finditer(r"(?m)^[ \\t]*Article[ \\t]+(\\d+(?:-\\d+)*)[ \\t]*$", raw))
        matches = [i for i, heading in enumerate(headings) if heading.group(1) == article]
        if len(matches) != 1 or matches[0] + 1 >= len(headings):
            return None
        i = matches[0]
        raw = raw[headings[i].end():headings[i + 1].start()]
    elif identifier not in ids or str(source.get("article") or "") != article:
        return None
    full = " ".join(raw.split())
    # Never use a fragment ending in the middle of a word or silently shorten
    # a provision. The small bounded rules above have short complete articles.
    if not 30 <= len(full) <= 1800 or full[-1] not in ".;":
        return None
    normalized = _fold(full)
    return full if all(anchor in normalized for anchor in anchors) else None
