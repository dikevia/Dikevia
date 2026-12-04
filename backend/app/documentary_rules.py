"""Independent documentary retrieval leads; not generated legal conclusions."""
import re
import unicodedata

from .legal_search_plan import (
    is_annual_leave_report_question,
    is_public_pay_claim_deadline,
    is_working_time_balance_question,
)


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


# Extend the same exact-source mechanism to other statutory topics. The
# anchors are relevance checks, never substitute text or eligibility rules.
_LEAVE = ("calendrier des congés annuels", "85-1250", "3", "LEGIARTI000006369520",
          ("calendrier des conges", "interet du service"))
_LEAVE_CARRYOVER = ("report des congés annuels", "85-1250", "5-1", "LEGIARTI000054670012",
                    ("quinze mois", "quatre premieres semaines", "date de reprise", "date certaine"))
_QPV = ("conditions de la NBI en QPV", "2006-780", "1", "LEGIARTI000050864932",
        ("quartiers prioritaires", "fonctions mentionnees en annexe"))
_PRESCRIPTION = ("prescription des créances publiques", "68-1250", "1", "LEGIARTI000006528553",
                 ("quatre ans", "premier jour"))
_PRESCRIPTION_INTERRUPTION = ("interruption de la prescription", "68-1250", "2", "LEGIARTI000006528554",
                              ("demande de paiement", "recours", "nouveau delai de quatre ans"))
_PART_TIME = ("IHTS des fonctionnaires à temps partiel", "2004-777", "7", "LEGIARTI000006401560",
              ("temps partiel", "indemnites horaires pour travaux supplementaires"))
_OVERTIME_RECORDS = ("décompte des heures supplémentaires accomplies", "2002-60", "2", "LEGIARTI000006207435",
                     ("controle automatise", "decompte declaratif controlable"))
_TERRITORIAL_CYCLE = ("mise en place des cycles de travail", "2001-623", "4", "LEGIARTI000043498472",
                      ("organe deliberant", "cycles de travail"))
_CYCLE_ACCOUNTING = ("décompte des heures dans un cycle de travail", "2000-815", "4", "LEGIARTI000042560147",
                     ("cycle de travail", "decompte"))
_TERRITORIAL_IHTS_JOBS = ("emplois ouvrant droit aux IHTS", "91-875", "2", "LEGIARTI000054242308",
                         ("organe competent", "liste des emplois", "heures supplementaires"))

_LODA_IDS = {
    "2002-60": "LEGITEXT000005632103",
    "2004-777": "LEGITEXT000005817645",
    "85-1250": "LEGITEXT000006064760",
    "2006-780": "LEGITEXT000006053957",
}


def documentary_rule_context(leads: list[tuple]) -> list[str]:
    numbers = {lead[1] for lead in leads}
    notes = []
    if numbers & {"2002-60", "2004-777"}:
        notes.append("Pour les heures supplémentaires, vérifier le statut, les fonctions, le cycle de travail, la délibération locale et les éventuelles règles particulières. Demandez aux RH le dispositif de compensation applicable et conservez les relevés horaires et les demandes du responsable.")
    if "2001-623" in numbers:
        notes.append("Demandez aux RH la délibération ou le règlement du cycle de travail, et comparez vos relevés avant et après la clôture du compteur. Ces dispositions nationales ne déterminent pas, à elles seules, le sort d'un solde individuel.")
    if _LEAVE in leads:
        notes.append("Vérifiez votre statut, les dates demandées, la décision de l'autorité territoriale et les règles locales. Demandez les motifs du refus et conservez votre demande écrite.")
    if _LEAVE_CARRYOVER in leads:
        notes.append("Pour faire vérifier le report, rassemblez votre solde de congés par année, la date de reprise et l'information des RH sur le nombre de jours et la date limite.")
    if "2006-780" in numbers:
        notes.append("Vérifiez les fonctions réellement exercées dans l'annexe du décret, le statut, la localisation du service et les conditions propres aux établissements scolaires. Demandez aux RH l'examen de votre situation et, le cas échéant, l'attribution et la régularisation de la NBI. Le nombre de points n'est pas établi par le seul article 1.")
    if "68-1250" in numbers:
        notes.append("Vérifiez la date de naissance de chaque créance et les causes éventuelles d'interruption ou de suspension de la prescription. Conservez les demandes écrites et leurs justificatifs ; aucun délai individuel n'est calculé ici.")
    return notes


def documentary_rule_leads(question: str, public_service: str) -> list[tuple]:
    if public_service != "FPT":
        return []
    q = _fold(question)
    overtime = bool(re.search(
        r"\b(?:heures? supplementaires?|heures? sup|ihts|travaux supplementaires"
        r"|rester apres (?:mon|son|l) horaire)\b", q,
    ))
    selected = []
    if is_working_time_balance_question(question):
        selected.extend((_TERRITORIAL_CYCLE, _CYCLE_ACCOUNTING))
    elif overtime and re.search(r"\b(?:deliberation|organe deliberant|cycles? de travail)\b", q):
        selected.extend((_TERRITORIAL_CYCLE, _TERRITORIAL_IHTS_JOBS))
    if re.search(r"\b(?:nbi|nouvelle bonification indiciaire)\b", q) and re.search(r"\b(?:qpv|quartiers? prioritaires?|zones? sensibles?)\b", q):
        selected.append(_QPV)
    if is_annual_leave_report_question(question) and "indemnisation" not in q:
        selected.append(_LEAVE_CARRYOVER)
    elif re.search(r"\bconges? annuels?\b", q) and re.search(r"\b(?:refus\w*|impos\w*|calendrier|dates|choix|periode)\b", q) and not re.search(r"\b(?:report|maternite|maladie|indemnisation|cet)\b", q):
        selected.append(_LEAVE)
    explicit_pay_prescription = (
        re.search(r"\b(?:prescription|prescrit\w*|quadriennale|combien de temps|delai)\b", q)
        and re.search(r"\b(?:heures? supplementaires?|creances?|rappels? de (?:salaire|traitement)|ihts)\b", q)
    )
    if is_public_pay_claim_deadline(question) or explicit_pay_prescription:
        selected.extend((_PRESCRIPTION, _PRESCRIPTION_INTERRUPTION))
    if re.search(r"\btemps partiel\b", q) and not re.search(r"\b(?:therapeutique|temps non complet)\b", q) and (overtime or re.search(r"\bau dela de (?:mon|son|l) horaire\b", q)):
        selected.append(_PART_TIME)
    # Do not mistake special regimes for the common overtime regime.
    if not overtime or re.search(r"\b(?:temps partiel|temps non complet|astreinte|enseignant|enseignement|categorie a)\b", q):
        return selected
    if re.search(r"\b(?:preuves?|prouv\w*|pointage|justificatifs?|validation ecrite)\b", q):
        selected.append(_OVERTIME_RECORDS)
    if re.search(r"\b(?:recuper\w*|repos|compens\w*)\b", q) and not re.search(r"\b(?:dimanche|ferie|nuit)\b", q):
        selected.append(_RULES[0])
    if re.search(r"\b(?:dimanche|ferie|feries)\b", q):
        selected.append(_RULES[1])
        if re.search(r"\b(?:recuper\w*|repos|compens\w*)\b", q):
            selected.append(_RULES[0])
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
                or not _LODA_IDS.get(number)
                or source.get("source_version_id") != _LODA_IDS[number]):
            return None
        headings = list(re.finditer(r"(?m)^[ \t]*Article[ \t]+(\d+(?:-\d+)*)[ \t]*$", raw))
        matches = [i for i, heading in enumerate(headings) if heading.group(1) == article]
        if len(matches) != 1 or matches[0] + 1 >= len(headings):
            return None
        i = matches[0]
        raw = raw[headings[i].end():headings[i + 1].start()]
    elif identifier not in ids or str(source.get("article") or "") != article:
        return None
    full = " ".join(raw.split())
    # Never use a fragment ending in the middle of a word or silently shorten
    # a provision. The two longer articles must match their exact version.
    limit = 2400 if lead in (_LEAVE_CARRYOVER, _OVERTIME_RECORDS) and identifier in ids else 1800
    if not 30 <= len(full) <= limit or full[-1] not in ".;":
        return None
    normalized = _fold(full)
    return full if all(anchor in normalized for anchor in anchors) else None
