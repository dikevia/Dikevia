"""Conservative observations about a live request, never proof of facts or law.

Unknown subject/period stays unknown. No observation excludes a legal mechanism.
Keep raw evidence in request context only; telemetry must contain counts, never text.
"""
from __future__ import annotations

import re
import unicodedata


def fold(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in value if not unicodedata.combining(c))).strip()


# Search in the original text so evidence really is a literal quotation.
_NO_OVERTIME = re.compile(
    r"\bsans\s+(?:jamais\s+)?(?:d[ée]passer\s+(?:(?:mes|mon|les)\s+)?(?:horaires?|heures?)"
    r"|faire\s+d['’ ]heures\s+(?:en\s+plus|suppl[ée]mentaires?))"
    r"|\b(?:dans|pendant|durant|sur)\s+mes\s+(?:horaires?|heures?)(?:\s+(?:habituels?|normaux|habituelles?|normales?))?"
    r"|\bsans\s+d[ée]passement\s+de\s+mes\s+(?:horaires?|heures?)"
    r"|\bje\s+ne\s+d[ée]passe\s+pas\s+mes\s+horaires"
    r"|\bje\s+n['’ ](?:effectue|fais|travaille)\s+(?:aucune|pas\s+d['’ ])\s*heures?\s+suppl[ée]mentaires?"
    r"|\bpas\s+d['’ ]heures\s+(?:en\s+plus|suppl[ée]mentaires?)",
    re.IGNORECASE,
)
_THIRD_ABSENCE = re.compile(
    r"\b(?:une?|ma|mon|la|le)\s+(?P<role>coll[èe]gue|agent(?:e)?|responsable|chef(?:fe)?|bin[ôo]me)"
    r"\s+(?:(?:qui|actuellement)\s+)?(?:est|[ée]tait|reste)\s+"
    r"(?P<state>en\s+(?:arr[êe]t(?:\s+maladie)?|cong[ée](?:\s+(?:de\s+)?(?:maternit[ée]|paternit[ée]|maladie))?)|absent[e]?|malade)"
    r"(?:\s+depuis\s+\d+\s+(?:jours?|semaines?|mois|ans?))?",
    re.IGNORECASE,
)
_OWN_ABSENCE = re.compile(r"\b(?:je\s+suis\s+(?:(?:moi[- ]m[êe]me|aussi|[ée]galement)\s+)?(?:en\s+(?:arr[êe]t|cong[ée])|malade)|mon\s+arr[êe]t\s+maladie)\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:je|j|mes|mon|ma|moi)\b")
_INSTITUTIONS = ("centre de gestion", "cnfpt", "centre national de la fonction publique", "etablissements publics", "collectivites territoriales")
_FLOW = ("compensation financiere", "convention entre", "contribution", "remboursement", "financement")


def extract_case_facts(question: str) -> dict:
    """Extract literal observations from the current user turn, not inherited history."""
    raw = str(question or "")[:5000]
    negations = []
    for match in _NO_OVERTIME.finditer(raw):
        # Only explicit first-person wording establishes the subject of this
        # observation; do not attach a third party's schedule to the requester.
        quote = match.group(0)
        own = bool(re.search(r"\b(?:mes|mon|je)\b", fold(quote)))
        negations.append({"kind": "NO_OVERTIME_DECLARED", "evidence_quote": quote,
                          "subject": "REQUESTER" if own else "UNKNOWN", "period": None})
    third_parties = []
    for match in _THIRD_ABSENCE.finditer(raw):
        # A duration directly attached to the third party's absence is not a
        # period of overtime, nor a date of the requester's own facts.
        period = re.search(r"\bdepuis\s+\d+\s+(?:jours?|semaines?|mois|ans?)\b", match.group(0), re.IGNORECASE)
        third_parties.append({
            "kind": "THIRD_PARTY_ABSENCE", "role": match.group("role"),
            "state": match.group("state"), "evidence_quote": match.group(0),
            "subject": "THIRD_PARTY", "period": period.group(0) if period else None,
        })
    own_absence = [{"kind": "REQUESTER_ABSENCE", "evidence_quote": m.group(0),
                    "subject": "REQUESTER", "period": None}
                   for m in _OWN_ABSENCE.finditer(raw)]
    return {"negations": negations, "third_parties": third_parties, "own_absence": own_absence,
            "limitation": "Declared observations only; subject/period may be unknown. Never infer entitlement."}


def institutional_scope_candidate(question: str, source_text: str) -> bool:
    """Observation only: an individual query may match an inter-institutional flow."""
    q = fold(question)
    if not _FIRST_PERSON.search(q) or any(term in q for term in _INSTITUTIONS + ("cdg", "budget", "convention")):
        return False
    s = fold(source_text)[:1200]
    return any(term in s for term in _INSTITUTIONS) and any(term in s for term in _FLOW)


def semantic_plan_should_degrade(*, semantic_first: bool, enabled: bool,
                                 has_model_queries: bool, has_deterministic_axes: bool) -> bool:
    """Keep the original experimental arm when explicitly disabled."""
    return semantic_first and enabled and (not has_model_queries or has_deterministic_axes)
