"""Render previously admitted evidence without inventing legal assertions.

This module does not select or authenticate sources. The caller must pass the
existing verified documentary pool or clearly identified documentary leads.
"""
from __future__ import annotations

from datetime import date
import re

from .fpt_scope import _fold


def _iso(value) -> str:
    if isinstance(value, date):
        return value.isoformat()[:10]
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def render_documentary_evidence(source: dict, *, verified_version: bool = False) -> str:
    """Distinguish a verified text from a verified individual entitlement."""
    title = " ".join(str(source.get("title") or "Source documentaire").split())[:250]
    ref = str(source.get("article") or source.get("official_number") or "")
    if ref and ref not in title:
        title += " — réf. " + ref
    dates = []
    requested = _iso(source.get("requested_effective_date")) or _iso(source.get("effective_date_requested"))
    valid_from, valid_to = _iso(source.get("valid_from")), _iso(source.get("valid_to"))
    if requested:
        dates.append("date recherchée : " + requested)
    if valid_from:
        dates.append("début de version : " + valid_from)
    if valid_to and valid_to != "2999-01-01":
        dates.append("fin enregistrée : " + valid_to)
    excerpt = source.get("excerpt")
    integrity = source.get("citation_integrity") or {}
    established = bool(verified_version and isinstance(excerpt, str) and excerpt.strip()
                       and isinstance(integrity, dict) and integrity.get("valid") is True
                       and bool(requested or valid_from)
                       and source.get("version_status") not in {"REPEALED", "NOT_IN_FORCE", "ABROGATED"}
                       and source.get("temporal_status") in {"IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE",
                                                            "VERSION_RETRIEVED_AT_REQUESTED_DATE"})
    label = "ÉTABLI — passage et version contrôlés" if established else "À VÉRIFIER — portée ou version non établie"
    lines = [f"• [{label}] {title}"]
    lines.append("  " + (" ; ".join(dates) if dates else "Date de version non confirmée."))
    if isinstance(excerpt, str) and excerpt.strip():
        identifier = str(source.get("source_id") or "")
        marker = f" [source:{identifier}]" if established and re.fullmatch(r"[A-Za-z0-9._:-]+", identifier) else ""
        lines.append("  « " + excerpt + " »" + marker
                     + (" (passage tronqué ; consulter le texte complet)" if source.get("excerpt_truncated") else ""))
    if source.get("public_service_scope") == "FPT_REFERENCE":
        lines.append("  Cadre de référence de l’État. Son articulation avec les règles territoriales reste à vérifier.")
    if established:
        lines.append("  CONDITIONNEL — vérifier les conditions du texte et les pièces de la situation.")
    return "\n".join(lines)


# Questions and practical checks, never rules of law or procedural deadlines.
# Reuse the topic names in legal_playbooks; do not infer a new legal mechanism.
_DEFENSE_REVIEW = {
    "DISCIPLINE": "la décision ou la convocation, les griefs formulés et les observations de l'agent",
    "REPORT_HIERARCHICAL_CONTESTATION": "le rapport, les éléments factuels contestés, vos observations et les suites données",
    "CONTRACTUAL_EMPLOYMENT": "le contrat et ses avenants, les échanges sur sa poursuite et le courrier reçu",
    "TERMINATION_OF_TITULAR": "la décision reçue, son motif indiqué, sa date et les échanges antérieurs",
    "WORKING_TIME": "les horaires prévus et réalisés, les consignes, les relevés et les actes locaux utiles",
    "REMUNERATION": "les fonctions exercées, la fiche de poste, les bulletins et les actes locaux utiles",
    "SICK_LEAVE_AND_SERVICE_INJURY": "les décisions, dates, pièces utiles à la qualification et échanges avec l'employeur",
    "LEAVE": "la demande, les dates, la réponse reçue et les règles locales utiles",
    "UNION_RIGHTS": "le mandat concerné, la demande, les échanges et le dispositif local éventuel",
    "STAFFING_AND_WORK_CONDITIONS": "les éléments d'organisation, les signalements, les conséquences concrètes et les réponses",
    "WORKPLACE_INCIDENT_AND_AGENT_PROTECTION": "la chronologie de l'événement, les signalements, la demande et les réponses reçues",
    "HARASSMENT_AND_PROTECTION": "les événements datés, les éléments dont vous disposez et les réponses éventuelles",
    "TELEWORK": "la demande, l'organisation prévue, la réponse et le cadre local utile",
}


def render_defense_documentary_support(context: dict, *, current_question: str) -> str:
    """Prepare a defense review in degraded mode, without asserting law.

    The caller retains the original response, excerpts, missing information and
    verification status. Topic hints select practical checks only. No source
    polarity is inferred, and no document content is copied into this section.
    """
    if context.get("versant_fonction_publique") != "FPT":
        return ""
    if context.get("requested_response_mode") in ("GENERAL_DEFINITION", "GENERAL_LEGAL_FRAMEWORK"):
        return ""
    facets = context.get("aspects_demandes")
    if not isinstance(facets, list) or "RECOURS" not in facets:
        return ""
    if not isinstance(current_question, str) or not current_question.strip():
        return ""
    if "PIÈCES JOINTES TRANSMISES" in current_question.upper():
        # This helper is not a document reader. Keep the existing private-piece
        # path and do not echo text appended to the request.
        return ""
    topic = context.get("topic")
    check = _DEFENSE_REVIEW.get(topic) if isinstance(topic, str) else None
    if check is None:
        return ""
    from .case_facts import extract_case_facts

    observations = extract_case_facts(current_question)
    quotes = []
    for key in ("negations", "third_parties", "own_absence"):
        for item in observations[key]:
            quote = item.get("evidence_quote")
            if isinstance(quote, str) and 0 < len(quote) <= 180 and quote in current_question:
                if quote not in quotes:
                    quotes.append(quote)
            if len(quotes) >= 3:
                break
        if len(quotes) >= 3:
            break

    lines = ["\n\nPour préparer votre défense, je vous propose de distinguer les points suivants."]
    if quotes:
        lines.append(
            "Dans votre demande, je relève ces formulations, dont le sens et les faits restent à confirmer : "
            + " ; ".join("« " + quote + " »" for quote in quotes) + "."
        )
    lines.append("Les éléments utiles à examiner, s'ils existent et concernent votre situation, sont " + check + ".")
    lines.append(
        "Pour éprouver un éventuel argument, il faudra confronter les faits et les pièces "
        "aux conditions, exceptions et limites des textes applicables. Je n'ai pas établi ici "
        "la portée favorable ou défavorable d'une jurisprudence ni les objections effectives "
        "de l'administration. L'absence d'analyse contradictoire ne signifie pas l'absence de risque."
    )
    lines.append(
        "Si des références sont affichées, conservez-les et vérifiez leur version. Complétez "
        "les pièces avant de choisir une démarche. Je ne peux pas conclure sur l'issue d'un recours."
    )
    # Avoid a repeated or unnecessary question when the existing context has
    # already collected information; the prompt must not demand the same fact.
    # This first implementation deliberately uses a practical review, not a
    # new automatic clarification question.
    return "\n\n".join(lines)


# Preparation steps are optional and never determine a right, deadline or competence.
_DOCUMENTARY_NEXT_STEP = {
    "DOCUMENT_ANALYSIS": ("Pour poursuivre, relevez dans chaque pièce l’auteur, la date et le passage exact qui pose question. "
                          "Distinguez ce que la pièce indique de ce qu’elle permet de vérifier."),
    "INSTANCE_PREPARATION": ("Pour préparer la séance, partez de l’ordre du jour et de la note soumise à l’instance. "
                             "Repérez les points qui appellent un échange et vérifiez la compétence avant de conclure."),
    "DEFENSE_PREPARATION": ("Pour préparer la défense, séparez les griefs, les éléments admis et ceux qui sont contestés. "
                            "Rattachez chaque point à une pièce ou à une précision à obtenir."),
    "ADMINISTRATIVE_CHALLENGE": ("Identifiez l’acte que vous souhaitez faire revoir, sa date et la façon dont il vous a été communiqué. "
                                 "Ces éléments serviront à vérifier la démarche et le point de départ d’un éventuel délai."),
    "INDIVIDUAL_ASSESSMENT": ("Pour examiner votre situation, rapprochez le statut de l’agent et les dates figurant dans les pièces "
                             "du champ d’application et de la version des textes retrouvés."),
}


def documentary_next_step(context: dict, *, defense_already_covered: bool) -> str:
    mode = context.get("requested_response_mode")
    if context.get("versant_fonction_publique") != "FPT" or defense_already_covered:
        return ""
    step = _DOCUMENTARY_NEXT_STEP.get(mode)
    return "\n\n" + step if step else ""


def ambiguous_document_dispute_review(question: str) -> tuple[str, str] | None:
    """Help assemble observations while the document's procedural use is unknown."""
    if re.search(
        r"\b(?:procedure disciplinaire|sanction disciplinaire|entretien professionnel|"
        r"enquete administrative|enquete interne|audition administrative|"
        r"verse au dossier|dossier individuel|decision administrative)\b", _fold(question),
    ):
        return None
    preparation = (
        "Vous pouvez préparer vos observations en distinguant chaque mention contestée de votre propre version des faits. "
        "Pour chaque document, relevez son auteur, sa date de rédaction, la date des faits qu’il indique et le passage concerné. "
        "Si les versions divergent, conservez les deux et notez précisément l’écart.\n\n"
        "Rassemblez les copies intégrales, les annexes mentionnées, les échanges datés et, s’il en existe, "
        "la convocation ou le courrier qui précise l’usage du document. Indiquez ce que chaque pièce peut confirmer et ce qui reste incertain."
    )
    clarification = (
        "Savez-vous à quoi servent ces documents pour votre employeur, par exemple à une évaluation, "
        "à une enquête, à une procédure disciplinaire ou à un suivi interne ?"
    )
    return preparation, clarification
