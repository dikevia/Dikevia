"""Experimental event-oriented retrieval hints, never legal facts or conclusions."""
import re

# Input is the existing accent-folded, punctuation-normalized question.
_CONTRACT = r"\b(?:cdd|contrat(?: de travail)?)\b"
_EARLY = r"\b(?:avant (?:son |la date de |sa )?(?:echeance|terme|fin)|rupture anticipee|rompre (?:mon|son|le) contrat)\b"
_EXPIRY = r"\b(?:arriv\w* a (?:son |sa |l )?(?:terme|echeance)|(?:ne |n )?(?:veut|souhaite|compte) pas (?:le |la )?(?:prolonger|renouveler)|non renouvellement|refus de renouvellement)\b"
_SUSPENSION = r"\b(?:ecart\w* provisoirement|suspend\w* de (?:mes|ses|vos|leurs) fonctions|suspension (?:conservatoire|de fonctions)|ecart\w* (?:du service|de mes fonctions) en attendant)\b"
_INJURY = r"\b(?:bless\w*|accident|chut\w*)\b"
_SERVICE = r"\b(?:pendant (?:mes|ses|les) fonctions|dans l exercice (?:de |des |de mes |de ses )?fonctions|au boulot|au travail|en service)\b"


def semantic_research_hint(folded_question: str) -> str:
    """Return one bounded discovery query or none; preserve ambiguous alternatives."""
    text = folded_question[:5000]
    if re.search(_CONTRACT, text):
        early = bool(re.search(_EARLY, text))
        expiry = bool(re.search(_EXPIRY, text))
        if early and expiry:
            return "contrat CDD distinction non-renouvellement échéance rupture anticipée"
        if early:
            return "contrat CDD rupture anticipée licenciement avant échéance garanties"
        if expiry:
            return "contrat CDD échéance non-renouvellement garanties préavis"
    if re.search(_SUSPENSION, text):
        return "suspension conservatoire de fonctions distinction sanction exclusion temporaire"
    if re.search(_INJURY, text) and re.search(_SERVICE, text):
        return "accident de service accident du travail imputabilité statut agent territorial"
    return ""
