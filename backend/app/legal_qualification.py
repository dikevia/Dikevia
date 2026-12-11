"""Deterministic routing hints for questions handled by the selected public-service branch.

This module classifies the subject and explicit status cues only. It does not
decide legal applicability, infer missing facts, or create legal evidence.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .legal_topic_registry import normalize_administrative_acronyms


def _fold(value: str) -> str:
    value = normalize_administrative_acronyms(str(value or ""))
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", value)).strip()


CONVERSATION_HISTORY_MESSAGE_LIMIT = 20
RECENT_USER_CONTEXT_LIMIT = 10


_CLARIFICATION_REPLY = re.compile(
    r"^(?:oui\b|non\b|exactement\b|c['’]est\s+(?:ça|bien\s+ça)\b|"
    r"je\s+suis\s+(?:(?:un|une|agent(?:e)?\s+)?(?:contractuel(?:le)?s?|stagiaires?|titulaires?|fonctionnaires?)\b)|"
    r"je\s+ne\s+suis\s+(?:plus|pas|jamais)\s+(?:(?:un|une|agent(?:e)?\s+)?(?:contractuel(?:le)?s?|stagiaires?|titulaires?|fonctionnaires?)\b)|"
    r"je\s+travaille\s+(?:comme|en\s+tant\s+que)\b|mon\s+statut\b|"
    r"depuis\s+(?:le\s+)?(?:\d|janvier\b|février\b|mars\b|avril\b|"
    r"mai\b|juin\b|juillet\b|août\b|septembre\b|octobre\b|"
    r"novembre\b|décembre\b)|"
    r"je\s+ne\s+suis\s+(?:plus|pas)\s+(?:à|a)\s+temps\s+(?:partiel|complet|non\s+complet)\b|"
    r"je\s+ne\s+suis\s+plus\s+en\s+(?:cdi|cdd)\b|"
    r"à\s+temps\b|à\s+\d{1,3}\s*%|"
    r"(?:cdi|cdd)\s*[.!]?\s*$|en\s+(?:cdi|cdd|catégorie\s+[abc]|classe\s+normale)\b|"
    r"titulaire\b|contractuel(?:le)?\b|stagiaire\b|fonctionnaire\b|"
    r"je\s+viens\s+d['’]être\s+(?:agent\s+)?titularisé(?:e|s|es)?\b|"
    r"j['’]ai\s+été\s+(?:agent\s+)?titularisé(?:e|s|es)?\b|"
    r"agent\b|temps\s+(?:partiel|complet|non\s+complet)\b)",
    re.IGNORECASE,
)


_CONTEXTUAL_SCOPE_MODIFIER = re.compile(
    r"^(?:et pour|meme question pour) (?:les? |la )?(?:agent(?:e)?s? )?(?:contractuel(?:le)?s?|stagiaires?|"
    r"titulaires?|fonctionnaires?|fpt|fpe|fph|moi|nous|"
    r"temps partiel|temps complet|temps non complet)\b",
    re.IGNORECASE,
)


# Carry only an explicitly declared first-person public-agent status across
# genuine follow-ups. Population questions and third-party descriptions do not
# become facts about the current user.
_EXPLICIT_STATUS_DECLARATION = re.compile(
    r"\b(?:je\s+ne\s+suis\s+(?:plus|pas|jamais)\s+(?:(?:un|une|agent(?:e)?)\s+)?(?:contractuel(?:le)?s?|stagiaires?|titulaires?|fonctionnaires?)|"
    r"(?:je\s+viens\s+d['’]être|j['’]ai\s+été|je\s+suis)\s+(?:(?:un|une|agent(?:e)?)\s+)?titularisé(?:e|s|es)?|"
    r"(?:je\s+suis|je\s+travaille\s+(?:comme|en\s+tant\s+que)|mon\s+statut\s+est)\s+"
    r"(?:(?:un|une)\s+)?(?:(?:agent|agente|fonctionnaire)\s+)?"
    r"(?:contractuel(?:le)?s?|stagiaires?|titulaires?|fonctionnaires?)\b)",
    re.IGNORECASE,
)

def _hypothetical_turn(question: str) -> bool:
    return bool(re.match(r"^(?:et )?(?:si|a supposer que|dans l hypothese ou)\b", _fold(question)))


def _declared_status(question: str):
    return None if _hypothetical_turn(question) else _EXPLICIT_STATUS_DECLARATION.search(question)


def _declared_agent_entities(question: str) -> dict[str, str]:
    """Extract routing hints only from explicit first-person clauses."""
    if _hypothetical_turn(question):
        return {}
    folded = _fold(question)
    entities = {}
    category = re.search(
        r"\b(?:je suis|je releve|mon emploi est) (?:un agent )?(?:(?:en|de) )?cat\s*(?:egorie\s*)?([abc])\b",
        folded,
    )
    if category:
        entities["categorie"] = category.group(1).upper()
    employer = re.search(
        r"\bje travaille (?:pour|a|dans) (?:la|le|une|un) (mairie|commune|departement|region|epci)\b",
        folded,
    )
    if employer:
        entities["type_employeur_declare"] = employer.group(1)
    return entities


_CONTEXTUAL_FOLLOWUP = re.compile(
    r"^(?:"
    r"(?:est[- ]ce que\s+)?(?:ça|cela|ceci|cette règle|ce principe|cette disposition)\s+(?:s['’]applique|vaut|concerne|fonctionne)\b|"
    r"(?:est[- ]ce que\s+)?(?:c['’]est|ce serait)\s+(?:pareil|la même chose)\b|"
    r"(?:et\s+)?(?:dans mon cas|pour moi|pour ma situation)\b|"
    r"et\s+(?:pour|si|dans|concernant)\b|"
    r"et\s+(?:les|la|le)\s+(?:agent(?:e)?s?\s+)?(?:contractuel(?:le)?s?|stagiaires?|"
    r"titulaires?|fonctionnaires?)\b|"
    r"pour\s+les?\s+(?:agent(?:e)?s?\s+)?(?:contractuel(?:le)?s?|stagiaires?|"
    r"titulaires?|fonctionnaires?)\s*\??$|"
    r"dans ce cas\b|"
    r"qu['’]en est-il\b|quid\b|même chose\b|m[eê]me question(?:\s+(?:pour|sur|concernant)\b)?|cela\b|ça\b)",
    re.IGNORECASE,
)

_ASSISTANT_REFERENTIAL_FOLLOWUP = re.compile(
    r"^(?:"
    r"(?:peux[- ]tu|pourrais[- ]tu)\s+(?:préciser|détailler|développer|expliquer|reformuler|reprendre)\b|"
    r"(?:qu['’]entends-tu par|que veux-tu dire par)\b|"
    r"tu\s+(?:dis|as dit|as indiqué|viens de dire)\b|"
    r"dans ta réponse\b|"
    r"(?:et\s+)?(?:le|la)\s+(?:premier|première|deuxième|second|seconde|dernier|dernière|précédent|précédente)\s+"
    r"(?:point|élément|condition|règle|disposition|argument)\b|"
    r"(?:ce|cette)\s+(?:point|passage|terme|mot|principe|condition|règle|disposition)\b"
    r")",
    re.IGNORECASE,
)

_CONVERSATIONAL_REFERENCE = re.compile(
    r"^(?:(?:et\s+)?(?:peut|doit|pouvait|devait|pourrait|a|avait)[- ](?:il|elle|ils|elles)\b"
    r"|(?:est-ce qu['’]?(?:il|elle|ils|elles)|est-ce que (?:cela|ça))\b"
    r"|(?:pour être précis(?:e)?|je précise que|petite précision|pour compléter)\b)",
    re.IGNORECASE,
)


def _conversational_reference(text: str) -> bool:
    return bool(_CONVERSATIONAL_REFERENCE.match(text))


_LONG_CONTEXTUAL_FOLLOWUP = re.compile(
    r"^(?:dans (?:cette|la) (?:situation|affaire|hypothèse)|"
    r"pour revenir à|à ce propos|concernant (?:ce|cette|mon|ma)|"
    r"suite à (?:ce|cette|mon|ma)|par rapport à (?:ce|cette|mon|ma)|"
    r"comme je (?:l['’]ai|l['’]avais) indiqué|"
    r"pour préciser (?:ma|cette) situation|"
    r"(?:peux[- ]tu|pourrais[- ]tu)\s+(?:préciser|détailler|développer|expliquer|reprendre)\s+"
    r"(?:le (?:premier|première|deuxième|second|seconde|dernier|dernière) point|"
    r"ce point|cette règle|cette disposition|ta réponse|ce que tu as dit))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ContextualResearchContext:
    question: str
    is_followup: bool
    assistant_context: str | None = None


def _explicit_working_time_declaration(question: str) -> str | None:
    """Distinguish declared working time from a population or a requested change.

    A negative or part-time declaration prevents carrying forward an obsolete
    full/non-complete-time status. Part-time alone does not establish the
    statutory duration of the underlying post.
    """
    if _hypothetical_turn(question):
        return None
    folded = _fold(str(question or ""))
    duration = r"temps (?:non complet|complet|plein|partiel)"
    subject = (
        r"(?:je (?:suis|travaille|occupe)|mon (?:emploi|poste) est)"
        r"(?: (?:un|une|agent|agente|fonctionnaire|territoriale?|titulaire|"
        r"stagiaire|contractuelle?|emploi|poste|desormais|actuellement)){0,6}"
    )
    if re.search(r"\bje (?:ne )?(?:suis|travaille) (?:plus|pas|jamais) (?:a )?" + duration + r"\b", folded):
        return "duree du poste non confirmee"
    matches = re.findall(r"\b" + subject + r" (?:a )?(" + duration + r")\b", folded)
    short_reply = re.fullmatch(r"(?:a )?(" + duration + r")", folded)
    if short_reply:
        matches.append(short_reply.group(1))
    canonical = {"temps complet" if value == "temps plein" else value for value in matches}
    if not canonical:
        return None
    if len(canonical) != 1:
        return "duree du poste non confirmee"
    return canonical.pop()


def _requested_answer_facets(question: str) -> list[str]:
    """Identify independent user requests without inferring missing facts."""
    from .config import settings

    text = _fold(question)
    defense_actions = r"preparer?|construir(?:e|s)|rediger?|structurer?"
    if settings.juris_structured_documentary_fallback_enabled:
        # Shared intent vocabulary, not a topic-specific legal rule. This only
        # routes an explicit defense request to the existing review path.
        defense_actions += r"|axer|orienter|organiser|batir"
    return [
        facet for facet, pattern in (
            ("DEFINITION", r"\b(?:c est quoi|qu est ce que|que signifie|definition|que veut dire|ca veut dire quoi)\b"),
            ("DROIT_OU_OBLIGATION", r"\b(?:ai je le droit|est ce (?:legal|licite|autorise|permis)|dois je|peut (?:il|elle|on)|peuvent (?:ils|elles)|puis je|oblig(?:e|ee|ation)|(?:a|ont|avez|as|avons) (?:t |il |elle |ils |elles |vous |tu |nous ){0,2}le droit|(?:est|sont) (?:il |elle |ils |elles )?(?:en droit|autorise(?:e|es|s)?|legal(?:e|es|s)?)|(?:quelles?|quels?) conditions (?:faut il|dois je|pour|d attribution|d obtention|d eligibilite))\b"),
            ("MONTANT_OU_CALCUL", r"\b(?:combien (?:d euros|de points)|montant|calcul\w*|decompt\w*)\b"),
            ("DELAI", r"\b(?:delais?|jusqu a quand|combien de temps|prescri\w*|sous combien de jours)\b"),
            ("PREUVE", r"\b(?:preuves?|prouv\w*|justificatifs?|comment justifier|quoi garder|que dois je conserver|quelles pieces (?:faut il |(?:dois je|doit on|devrais je|devrions nous|devons nous) )?(?:reunir|joindre|fournir|rassembler|conserver))\b"),
            ("DEMARCHE", r"\b(?:que faire(?: maintenant| ensuite| dans ce cas)?$|que (?:puis je|peux je|dois je) faire(?: maintenant| ensuite| dans ce cas)?$|comment (?:l |la |le |les |en )?(?:obtenir|demander|faire|declarer|signal\w*|proceder|beneficier)|demarches?|a qui (?:ecrire|m adresser|s adresser|adresser|transmettre|envoyer|remettre)|(?:quelles?|quels?) (?:formalites|etapes) (?:faut il|dois je|pour|a suivre))\b"),
            ("RECOURS", r"\b(?:recours|contest\w*|saisir|faire appel|comment (?:me|se|nous|le|la|les) defendre|(?:il|elle) (?:nous|me) (?:a demande|demande) de (?:le|la) defendre|(?:que|qu est ce que) (?:puis je|peux je|je peux|faire) (?:faire )?(?:contre|face a)|comment (?:faire annuler|faire revoir|reagir a|repondre aux griefs)|"
                        rf"(?:{defense_actions}) (?:ma|sa|notre|la) defense|"
                        rf"(?:{defense_actions}) un argumentaire (?:de defense|pour defendre|pour contester)|"
                        r"(?:quels? arguments? (?:puis je|peut on|pouvons nous|peut il|peut elle) (?:opposer|invoquer|faire valoir)))\b"),
        )
        if re.search(pattern, text)
    ]


def _current_turn_request_text(question: str) -> str:
    """Keep the live request separate from labeled background and quoted material."""
    request_lines = []
    in_background = False
    fence = None
    for line in question[:5000].splitlines():
        stripped = line.lstrip()
        if stripped.startswith((">", "|")):
            continue
        if stripped.startswith(("```", "~~~")):
            marker = stripped[0]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if fence is not None:
            continue
        heading, separator, content = stripped.partition(":")
        if separator:
            label = _fold(heading)
            if label in {"question", "questions", "ma question", "mes questions", "demande", "ma demande"}:
                in_background = False
                stripped = content
            elif label in {"contexte", "contexte anterieur de la situation", "historique", "extrait", "citation"}:
                in_background = True
                continue
        if not in_background:
            request_lines.append(stripped)
    return "\n".join(request_lines)


_REQUEST_CLAUSE_START = re.compile(
    r"^(?:et\s+)?(?:quels?|quelles?|comment|combien|pourquoi|quand|où|quid|que|"
    r"est-ce|(?:puis|dois|peux|peut|doit)[ -](?:je|on|il|elle)|expliquez?|précisez?|"
    r"(?:je (?:souhaite|veux|voudrais)|j['’]aimerais) savoir\s+(?:si|comment|quand|où|pourquoi|quel(?:le)?s?)|"
    r"(?:pouvez|pourriez)[ -]vous (?:me )?(?:dire|expliquer|préciser))\b",
    re.IGNORECASE,
)
_REQUEST_CLAUSE_BREAK = re.compile(
    r"(?<=\?)\s*|(?<=[.!])\s+|\n+|\s+et\s+(?=(?:quels?|quelles?|comment|combien|quand)\b)",
    re.IGNORECASE,
)


def question_request_clauses(question: str) -> list[str]:
    """Keep actual requests apart from declarations, quoted text and earlier turns."""
    text = _current_turn_request_text(question).split("PIÈCES JOINTES TRANSMISES", 1)[0]
    clauses = (" ".join(part.split()) for part in _REQUEST_CLAUSE_BREAK.split(text))
    return list(dict.fromkeys(
        clause.rstrip(" ?") + "?" for clause in clauses
        if 8 <= len(clause) <= 240 and (clause.endswith("?") or _REQUEST_CLAUSE_START.match(clause))
    ))


def describes_personal_document_dispute(question: str) -> bool:
    """Identify a person's dispute over a record without inferring the procedure."""
    text = _fold(_current_turn_request_text(question).split("PIÈCES JOINTES TRANSMISES", 1)[0])
    record = re.search(r"\b(?:comptes? rendus?|proces verbaux|proces verbal|rapports?|signalements?|notes? internes?)\b", text)
    dispute = re.search(
        r"\b(?:je conteste|je demens|je refute|je nie|il conteste|elle conteste|"
        r"mes observations sur|me sont attribues?|m est reproche|me reproche|"
        r"lui (?:est|sont) reproches?)\b", text,
    )
    return bool(record and dispute)


def fpt_response_mode(question: str, aspects: list[str], *, personal_case: bool) -> str:
    """Choose the work the user is asking for, using the current request only."""
    text = _fold(_current_turn_request_text(question).split("PIÈCES JOINTES TRANSMISES", 1)[0])
    if re.search(r"\b(?:analys\w*|compar\w*|confront\w*|relis|relire|examin\w*)\b.{0,80}"
                 r"\b(?:pieces?|documents?|courriers?|rapports?|comptes? rendus?)\b", text):
        return "DOCUMENT_ANALYSIS"
    if re.search(r"\b(?:prepar\w*|ordre du jour|seance|questions? a poser)\b", text) and re.search(
        r"\b(?:cst|cap|ccp|f3sct|comite social territorial|formation specialisee|commission administrative paritaire|"
        r"commission consultative paritaire)\b", text,
    ):
        return "INSTANCE_PREPARATION"
    if "RECOURS" in aspects:
        if re.search(r"\b(?:defendre|defense|argumentaire|griefs?|objections?)\b", text):
            return "DEFENSE_PREPARATION"
        return "ADMINISTRATIVE_CHALLENGE"
    if personal_case:
        return "INDIVIDUAL_ASSESSMENT"
    return "LEGAL_EXPLANATION"


_SUBJECTLESS_WORDS = {
    "combien", "de", "du", "des", "la", "le", "les", "un", "une",
    "jour", "jours", "mois", "an", "ans", "annee", "annees",
    "alors", "donc", "ensuite", "apres", "exactement", "encore",
    "quel", "quelle", "quels", "quelles", "duree", "delai", "delais",
    "montant", "conditions", "procedure", "pourquoi", "comment",
    "est", "ce", "que", "et", "dans", "ce", "cas", "cela", "ca",
    "possible", "applicable", "concernant", "meme", "idem", "pareil",
}


def _is_context_dependent_short_question(question: str) -> bool:
    folded = _fold(str(question or ""))
    words = re.findall(r"[a-z0-9]+", folded)
    return (
        bool(words)
        and len(str(question or "")) <= 90
        and len(words) <= 12
        and all(word in _SUBJECTLESS_WORDS for word in words)
    )


def build_contextual_research_context(
    current_question: str,
    prior_user_questions: list[str] | None = None,
    prior_assistant_messages: list[str] | None = None,
    *, conversational: bool = False,
) -> ContextualResearchContext:
    """Resolve short follow-ups while exposing the classification explicitly."""
    current = " ".join(str(current_question or "").split())
    if not current:
        return ContextualResearchContext(question="", is_followup=False)
    prior_questions = [
        str(item).strip()
        for item in (prior_user_questions or [])
        if str(item).strip()
    ]
    if conversational and prior_questions and _conversational_reference(current):
        recent_followups = []
        prior = prior_questions[-1]
        for earlier in reversed(prior_questions):
            prior = earlier
            if not (_conversational_reference(earlier) or _CONTEXTUAL_FOLLOWUP.match(earlier)
                    or _is_context_dependent_short_question(earlier)
                    or (len(earlier) <= 120 and _CLARIFICATION_REPLY.match(earlier)
                        and not _matched_question_topics(earlier))):
                break
            recent_followups.append(earlier)
        current_topics = _matched_question_topics(current)
        prior_topics = _matched_question_topics(prior)
        if not (current_topics and prior_topics and current_topics.isdisjoint(prior_topics)):
            related = [prior, *(turn for turn in reversed(recent_followups[:3]) if turn != prior)]
            context = "\n".join(turn[:450] for turn in related)
            return ContextualResearchContext(
                question=f"{current[:5000]}\nÉléments déclarés aux tours précédents :\n{context}"[:6800],
                is_followup=True,
            )
        return ContextualResearchContext(question=current[:5000], is_followup=False)
    if len(current) >= 220:
        if _LONG_CONTEXTUAL_FOLLOWUP.match(current) and prior_questions:
            prior = next(
                (
                    item for item in reversed(prior_questions)
                    if not _CONTEXTUAL_FOLLOWUP.match(item)
                    and not _is_context_dependent_short_question(item)
                ),
                prior_questions[-1],
            )
            assistants = [
                str(item).strip()
                for item in (prior_assistant_messages or [])
                if str(item).strip()
            ]
            contextual = f"{current[:5000]}\nContexte antérieur de la situation : {prior[:1200]}"
            if not _declared_status(current):
                for earlier_question in reversed(prior_questions):
                    declaration = _declared_status(earlier_question)
                    if declaration:
                        contextual += (
                            "\nContexte de statut déclaré précédemment : "
                            + declaration.group(0)
                        )
                        break
            if not _explicit_working_time_declaration(current):
                for earlier_question in reversed(prior_questions):
                    working_time = _explicit_working_time_declaration(earlier_question)
                    if working_time:
                        contextual += (
                            "\nContexte de temps de travail déclaré précédemment : "
                            + working_time
                        )
                        break
            return ContextualResearchContext(
                question=contextual[:6800],
                is_followup=True,
                assistant_context=assistants[-1][-1800:] if assistants else None,
            )
        return ContextualResearchContext(question=current[:5000], is_followup=False)

    if _ASSISTANT_REFERENTIAL_FOLLOWUP.match(current):
        assistants = [
            str(item).strip()
            for item in (prior_assistant_messages or [])
            if str(item).strip()
        ]
        if not prior_questions or not assistants:
            return ContextualResearchContext(question=current[:5000], is_followup=False)
        prior = next(
            (
                item for item in reversed(prior_questions)
                if not _CONTEXTUAL_FOLLOWUP.match(item)
                and not _is_context_dependent_short_question(item)
            ),
            prior_questions[-1],
        )
        current_topics = _matched_question_topics(current)
        prior_topics = _matched_question_topics(prior)
        if current_topics and prior_topics and current_topics.isdisjoint(prior_topics):
            return ContextualResearchContext(question=current[:5000], is_followup=False)
        contextual = f"{current[:5000]}\n{prior[:1200]}"
        if not _declared_status(current):
            for earlier_question in reversed(prior_questions):
                declaration = _declared_status(earlier_question)
                if declaration:
                    contextual += (
                        "\nContexte de statut déclaré précédemment : "
                        + declaration.group(0)
                    )
                    break
        if not _explicit_working_time_declaration(current):
            for earlier_question in reversed(prior_questions):
                working_time = _explicit_working_time_declaration(earlier_question)
                if working_time:
                    contextual += (
                        "\nContexte de temps de travail déclaré précédemment : "
                        + working_time
                    )
                    break
        return ContextualResearchContext(
            question=contextual[:6800],
            is_followup=True,
            assistant_context=assistants[-1][-1800:],
        )

    if _CONTEXTUAL_FOLLOWUP.match(current) or _is_context_dependent_short_question(current):
        if not prior_questions:
            return ContextualResearchContext(question=current[:5000], is_followup=True)
        # A new legal subject named after "même question pour" is independent;
        # only explicit population/status modifiers inherit the prior legal issue.
        if (
            re.match(r"^meme question\s+(?:pour|sur|concernant)\b", _fold(current))
            and not _CONTEXTUAL_SCOPE_MODIFIER.match(_fold(current))
        ):
            return ContextualResearchContext(question=current[:5000], is_followup=False)
        # A chain of short follow-ups keeps the last substantive user subject.
        prior = next(
            (
                item for item in reversed(prior_questions)
                if not _CONTEXTUAL_FOLLOWUP.match(item)
                and not _is_context_dependent_short_question(item)
            ),
            prior_questions[-1],
        )
        current_topics = _matched_question_topics(current)
        prior_topics = _matched_question_topics(prior)
        if (
            prior_topics
            and not current_topics
            and _fold(current).startswith("et pour ")
            and not _CONTEXTUAL_SCOPE_MODIFIER.match(_fold(current))
        ):
            # Unknown named subjects are safer as independent questions than
            # as accidental continuations of an unrelated legal topic.
            return ContextualResearchContext(question=current[:5000], is_followup=False)
        if current_topics and prior_topics and current_topics.isdisjoint(prior_topics):
            # A short "Et pour ..." that names a different legal family is a
            # new question, not a continuation of the previous legal issue.
            return ContextualResearchContext(question=current[:5000], is_followup=False)
        contextual = f"{current[:5000]}\n{prior[:1200]}"
        # Retain a first-person status declared in an earlier user turn across
        # a genuine follow-up, unless the current turn declares a new status.
        if not _declared_status(current):
            for earlier_question in reversed(prior_questions):
                declaration = _declared_status(earlier_question)
                if declaration:
                    contextual += (
                        "\nContexte de statut déclaré précédemment : "
                        + declaration.group(0)
                    )
                    break
        if not _explicit_working_time_declaration(current):
            for earlier_question in reversed(prior_questions):
                working_time = _explicit_working_time_declaration(earlier_question)
                if working_time:
                    contextual += (
                        "\nContexte de temps de travail déclaré précédemment : "
                        + working_time
                    )
                    break
        contextual = contextual[:6800]
        return ContextualResearchContext(question=contextual, is_followup=True)

    # A short answer such as "oui" or "contractuel" is contextual only when
    # the assistant's immediately preceding turn actually asked a question.
    if _CLARIFICATION_REPLY.match(current) and prior_questions:
        assistants = [
            str(item).strip()
            for item in (prior_assistant_messages or [])
            if str(item).strip()
        ]
        if assistants:
            fragments = re.findall(r"[^?]{1,260}\?", assistants[-1][-1200:])
            if fragments:
                prior = next(
                    (
                        item for item in reversed(prior_questions)
                        if not _CONTEXTUAL_FOLLOWUP.match(item)
                    ),
                    prior_questions[-1],
                )
                current_topics = _matched_question_topics(current)
                prior_topics = _matched_question_topics(prior)
                if current_topics and prior_topics and current_topics.isdisjoint(prior_topics):
                    # A substantive new legal topic must not be mistaken for
                    # an answer merely because it starts with "Je suis".
                    return ContextualResearchContext(question=current[:5000], is_followup=False)
                clarification = " ".join(fragments[-1].split())[-200:]
                contextual = (
                    f"{current[:100]}\n{prior[:160]}\n"
                    f"Question de clarification précédente : {clarification}"
                )[:500]
                return ContextualResearchContext(question=contextual, is_followup=True)

    # Independent questions never inherit unrelated facts or topics.
    return ContextualResearchContext(question=current[:5000], is_followup=False)


def build_contextual_research_question(
    current_question: str,
    prior_user_questions: list[str] | None = None,
    prior_assistant_messages: list[str] | None = None,
) -> str:
    """Backward-compatible text-only wrapper for contextual research."""
    return build_contextual_research_context(
        current_question,
        prior_user_questions=prior_user_questions,
        prior_assistant_messages=prior_assistant_messages,
    ).question


_EXPLICIT_SELF_VERSANT_PATTERNS = {
    "FPT": (
        r"\bje suis (?:un |une )?(?:agent|fonctionnaire) territorial\b",
        r"\bje releve de la fonction publique territoriale\b",
        r"\bmon employeur est (?:(?:la|une) )?(?:mairie|commune|collectivite territoriale)\b",
    ),
    "FPE": (
        r"\bje suis (?:un |une )?(?:agent|fonctionnaire) (?:public )?de l etat\b",
        r"\bje releve de la fonction publique de l etat\b",
        r"\bje travaille (?:au|dans un|pour un) ministere\b",
        r"\bmon employeur est (?:un )?ministere\b",
    ),
    "FPH": (
        r"\bje suis (?:un |une )?(?:agent|fonctionnaire) hospitalier\b",
        r"\bje releve de la fonction publique hospitaliere\b",
        r"\bje travaille (?:dans un|au sein d un) etablissement public de sante\b",
        r"\bmon employeur est (?:un )?etablissement public de sante\b",
    ),
}


def _explicit_self_versant(question: str) -> str | None:
    """Return a branch only when the user explicitly describes their own employer/status."""
    question_lines = str(question or "").splitlines()
    folded = _fold(question_lines[0] if question_lines else "")
    for versant, patterns in _EXPLICIT_SELF_VERSANT_PATTERNS.items():
        if any(re.search(pattern, folded) for pattern in patterns):
            return versant
    return None


_TOPIC_MARKERS = (
    ("UNION_RIGHTS", ("droit syndical", "droits syndicaux", "syndicat", "representant du personnel",
                      "representants du personnel", "representant syndical", "representants syndicaux",
                      "decharge d activite", "decharge syndicale", "credit de temps syndical",
                      "credit d heures syndical", "asa syndicale", "autorisation speciale d absence syndicale",
                      "local syndical", "locaux syndicaux", "reunion d information syndicale",
                      "formation syndicale", "comite social territorial", "cst", "formation specialisee")),
    ("TERMINATION_OF_TITULAR", ("peut me virer", "me virer", "me mettre dehors",
                                "mettre dehors", "me licencier", "peut me licencier",
                                "mettre fin a mes fonctions", "fin de mes fonctions",
                                "licenciement fonctionnaire", "radiation des cadres",
                                "perte de la qualite de fonctionnaire", "insuffisance professionnelle")),
    ("STAFFING_AND_WORK_CONDITIONS", ("manque de personnel", "manque d effectifs",
                                      "pas assez d agents", "pas suffisamment d agents",
                                      "on manque d agents", "on est pas assez nombreux",
                                      "on n est pas assez nombreux", "sous effectif",
                                      "effectif reduit", "effectifs insuffisants",
                                      "equipe en sous effectif", "equipes en sous effectif",
                                      "mon service est en sous effectif", "surcharge de travail",
                                      "ne renforce pas les equipes", "ne recrute pas",
                                      "charge de travail", "conditions de travail",
                                      "risques psychosociaux", "risques professionnels",
                                      "sante et securite au travail")),
    ("REPORT_HIERARCHICAL_CONTESTATION", (
        "rapport hierarchique", "rapport contre moi", "rapport fait contre moi",
        "mon chef m a fait un rapport", "mon chef m as fait un rapport", "mon superieur m a fait un rapport", "mon superieur m as fait un rapport", "mon superieur m a redige un rapport", "mon superieur m as redige un rapport", "mon superieur m a transmis un rapport", "mon superieur m as transmis un rapport", "mon chef m a redige un rapport", "mon chef m as redige un rapport", "mon chef m a transmis un rapport", "mon chef m as transmis un rapport", "mon chef a fait un rapport", "mon superieur a fait un rapport",
        "rapport a charge", "rapport defavorable", "rapport circonstancie",
        "contester un rapport de mon chef", "contester le rapport de mon superieur",
    )),
    ("DISCIPLINE", ("sanction disciplinaire", "procedure disciplinaire", "conseil de discipline",
                    "avertissement", "blame", "exclusion temporaire", "revocation",
                    "on me sanctionne", "je suis sanctionne", "sanctionne par ma collectivite")),
    # Status is classified independently below: the word "contractuel" must not mask the actual topic.
    ("CONTRACTUAL_EMPLOYMENT", ("renouvellement de contrat", "fin de contrat",
                                "licenciement contractuel", "recrutement contractuel",
                                "terme du contrat", "contrat arrive a son terme",
                                "mon contrat arrive a son terme", "non renouvellement", "refuse le renouvellement",
                                "refus de renouvellement", "refus du renouvellement")),
    ("WORKING_TIME", ("temps de travail", "duree du travail", "temps partiel",
                      "temps non complet", "heures supplementaires", "heures sup",
                      "ihts", "astreinte", "annualisation", "repos compensateur",
                      "travail de nuit", "travail le dimanche", "venir le dimanche",
                      "travailler le dimanche", "venir travailler le dimanche")),
    ("WORKPLACE_INCIDENT_AND_AGENT_PROTECTION", (
        "agresse par un usager", "agressee par un usager", "agression par un usager",
        "agression d un usager", "agression au travail", "agent victime d une agression",
        "violence d un usager", "menace d un usager", "usager m a frappe",
        "refuse que je fasse un rapport", "refuse de faire un rapport",
    )),
    ("SICK_LEAVE_AND_SERVICE_INJURY", ("conge maladie", "arret maladie", "arrets maladie", "citis", "accident de service",
                                       "maladie professionnelle", "conge longue maladie",
                                       "conge longue duree")),
    ("HARASSMENT_AND_PROTECTION", ("harcelement moral", "harcelement sexuel",
                                   "agissement sexiste", "protection fonctionnelle")),
    ("REMUNERATION", ("remuneration", "traitement indiciaire", "regime indemnitaire",
                      "rifseep", "ifse", "nbi", "prime", "indemnite")),
    ("LEAVE", ("conges annuels", "conge annuel", "poser des conges", "prendre des conges",
               "compte epargne temps", "autorisation speciale d absence")),
    ("RETIREMENT", ("retraite", "pension", "liquidation des droits", "age legal de depart",
                    "depart a la retraite", "retraite progressive", "carriere longue")),
    ("TELEWORK", ("teletravail", "tele travailler", "jours de teletravail", "autorisation de teletravail")),
    ("PROFESSIONAL_TRAINING", ("formation professionnelle", "formation continue", "conge de formation",
                               "cpf", "compte personnel de formation", "bilan de competences")),
    ("CAREER_AND_PROMOTION", ("avancement de grade", "promotion interne", "avancement d echelon",
                              "entretien professionnel", "evaluation professionnelle", "mobilite interne")),
    ("AVAILABILITY", ("mise en disponibilite", "demande de disponibilite", "disponibilite d office",
                      "disponibilite pour convenances personnelles", "disponibilite")),
)

def _matches_topic_marker(folded_question: str, marker: str) -> bool:
    """Match complete terms, with a conservative French plural variant.

    A topic is a routing hint. Substrings such as 'prime' in 'supprimer'
    must not turn a question into an unrelated remuneration issue.
    """
    tokens = _fold(marker).split()
    if not tokens:
        return False
    # Short acronyms and identifiers are exact tokens, not word stems.
    last = tokens[-1]
    endings = re.escape(last)
    if len(last) >= 5 and last.isalpha() and not last.endswith(("s", "x", "z")):
        endings += "s?"
    prefix = " ".join(re.escape(token) for token in tokens[:-1])
    pattern = (prefix + " " if prefix else "") + endings
    return bool(re.search(r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])", folded_question))


def _matched_question_topics(question: str) -> set[str]:
    folded = _fold(question)
    return {
        candidate for candidate, markers in _TOPIC_MARKERS
        if any(_matches_topic_marker(folded, marker) for marker in markers)
    }


def qualify_legal_question(
    question: str, employer: str | None = None, public_service: str = "FPT",
    *, current_turn: str | None = None, conversation_state: dict | None = None,
    request_grounded: bool = False,
) -> dict:
    """Return conservative pre-research routing hints; never a legal conclusion."""
    folded = _fold(question)
    matched_topics = [
        candidate for candidate, markers in _TOPIC_MARKERS
        if any(_matches_topic_marker(folded, marker) for marker in markers)
    ]
    if str(public_service or "FPT").upper() == "FPT":
        from .legal_search_plan import added_duties_compensation_axes, _is_schedule_consultation_question
        if _is_schedule_consultation_question(question):
            # The legal issue is the employer's work organisation; CST and
            # union assistance describe the procedural/defence dimensions.
            matched_topics = ["WORKING_TIME", *(
                candidate for candidate in matched_topics
                if candidate != "WORKING_TIME"
            )]
        if added_duties_compensation_axes(question):
            matched_topics = ["REMUNERATION", *(
                candidate for candidate in matched_topics
                if candidate not in {"REMUNERATION", "SICK_LEAVE_AND_SERVICE_INJURY"}
            )]
    if request_grounded:
        primary_topics = set().union(*(_matched_question_topics(clause)
                                       for clause in question_request_clauses(current_turn or question)))
        matched_topics.sort(key=lambda candidate: candidate not in primary_topics)
    topic = matched_topics[0] if matched_topics else "UNCLASSIFIED"

    # Status describes the user's own situation, not a third party or a
    # population mentioned in the question. Use only the current turn's first
    # line so prior conversation context cannot overwrite a new status.
    current_lines = str(question or "").splitlines()
    current_line = current_lines[0] if current_lines else ""
    # Only callers with the actual current turn may inspect more than the first
    # line. A contextualized question can include unlabeled historical turns.
    facet_text = _current_turn_request_text(current_turn) if current_turn is not None else current_line
    # Only the contextualizer may add this dedicated line, based on an
    # explicit first-person declaration in a previous user turn.
    # The adjacent-question conversation state knows which short replies
    # were actual declarations. Prefer that bounded state to legacy context
    # text on neutral follow-ups, without overriding hypothetical/comparison turns.
    state = conversation_state if isinstance(conversation_state, dict) else {}
    actual_line = str(current_turn or "").splitlines()[0] if current_turn else current_line
    if request_grounded and current_turn:
        # Only a self-declaration at the start of an unquoted clause can
        # supply the requester's status. A mention within reported speech is
        # insufficient. Leave the source question intact for synthesis.
        statements = _current_turn_request_text(current_turn).split("PIÈCES JOINTES TRANSMISES", 1)[0]
        self_declarations = [
            line.strip() for line in _REQUEST_CLAUSE_BREAK.split(statements)
            if _EXPLICIT_STATUS_DECLARATION.match(line.strip()) and not line.rstrip().endswith("?")
        ]
        if self_declarations:
            actual_line = current_line = self_declarations[-1]
        elif _declared_status(actual_line):
            # For example, "la décision prétend que je suis titulaire" is a
            # statement about the decision, not a declaration of status.
            actual_line = current_line = ""

    use_case_state = (
        current_turn is not None and state.get("continuity") == "FOLLOW_UP"
        and not _hypothetical_turn(actual_line)
        and not _CONTEXTUAL_SCOPE_MODIFIER.match(_fold(actual_line))
    )
    case_status = state.get("agent_status_declare") if use_case_state else None
    if isinstance(case_status, str):
        case_status = case_status.removesuffix(" (réponse explicite à la clarification précédente)")
        if re.fullmatch(r"(?:agent(?:e)?\s+)?(?:contractuel(?:le)?|titulaire|stagiaire|fonctionnaire)", case_status, re.IGNORECASE):
            case_status = "Je suis " + case_status
        if _declared_status(case_status) and not _declared_status(actual_line):
            current_line = case_status
    if not _hypothetical_turn(current_line) and not _declared_status(current_line):
        inherited_status = next((
            line.split(":", 1)[1].strip()
            for line in current_lines[1:]
            if line.startswith("Contexte de statut déclaré précédemment :") and ":" in line
        ), None)
        if inherited_status:
            current_line = inherited_status
    current_folded = _fold(current_line)
    negative_status_match = re.search(
        r"\bje\s+(?:ne\s+)?(?:suis|travaille)\s+(?:pas|plus|jamais)\s+"
        r"(?:comme\s+)?(?:(?:un|une|agent(?:e)?)\s+)?"
        r"(contractuel(?:le)?s?|stagiaires?|titulaires?|fonctionnaires?)\b",
        current_folded,
    )
    negative_status_raw = (
        _fold(negative_status_match.group(1))
        if negative_status_match else None
    )
    negative_status = (
        "contractuel" if negative_status_raw and negative_status_raw.startswith("contractuel")
        else "stagiaire" if negative_status_raw and negative_status_raw.startswith("stagiaire")
        else "titulaire" if negative_status_raw and negative_status_raw.startswith("titulaire")
        else "fonctionnaire" if negative_status_raw and negative_status_raw.startswith("fonctionnaire")
        else None
    )
    negative_titularization = bool(re.search(
        r"\bje\s+(?:ne\s+)?(?:suis|viens\s+d\s+etre|ai\s+ete)\s+"
        r"(?:pas|plus|jamais)\s+(?:agent\s+)?titularise(?:e|s|es)?\b",
        current_folded,
    ))
    short_status_reply = re.fullmatch(
        r"(?:(?:et\s+)?pour\s+les?\s+|et\s+les?\s+)?(?:agent(?:e)?s?\s+)?"
        r"(?:contractuel(?:le)?s?|stagiaires?|titulaires?|fonctionnaires?)\s*\??",
        current_folded,
    )
    if negative_status != "contractuel" and ((
        short_status_reply and re.search(r"contractuel", current_folded)
    ) or re.search(
        r"\b(?:je suis|je travaille (?:comme|en tant qu|en tant que)|mon statut est|^en tant qu(?:e)?)\s+"
        r"(?:(?:un|une)\s+)?(?:(?:agent|agente)\s+)?contractuel(?:le)?s?\b",
        current_folded,
    )):
        status = "CONTRACTUEL_EXPLICIT"
    elif negative_status != "stagiaire" and ((
        short_status_reply and "stagiaire" in current_folded
    ) or re.search(
        r"\b(?:je suis|je travaille (?:comme|en tant qu|en tant que)|mon statut est|^en tant qu(?:e)?)\s+"
        r"(?:(?:un|une)\s+)?(?:fonctionnaire\s+)?stagiaire\b",
        current_folded,
    )):
        status = "STAGIAIRE_EXPLICIT"
    elif negative_status != "titulaire" and not negative_titularization and (
        re.search(
            r"\b(?:je viens d etre|j ai ete|je suis) (?:agent )?titularise(?:e|s|es)?\b",
            current_folded,
        ) or (short_status_reply and "titulaire" in current_folded) or re.search(
        r"\b(?:je suis|je travaille (?:comme|en tant qu|en tant que)|mon statut est|^en tant qu(?:e)?)\s+"
        r"(?:(?:un|une)\s+)?(?:(?:agent|fonctionnaire)\s+(?:territorial(?:e)?\s+)?)?titulaire\b",
        current_folded,
    )):
        status = "TITULAIRE_EXPLICIT"
    elif negative_status != "fonctionnaire" and ((
        short_status_reply and "fonctionnaire" in current_folded
    ) or re.search(r"\bje suis fonctionnaire\b", current_folded)):
        status = "FONCTIONNAIRE_STATUS_UNSPECIFIED"
    elif re.search(r"\b(?:je suis|je travaille) en (?:cdd|cdi)\b", current_folded):
        # A CDD/CDI alone does not establish public-agent contractual status.
        status = "EMPLOYMENT_STATUS_AMBIGUOUS"
    else:
        status = "NOT_SPECIFIED"

    # Versant selection is routing context only; explicit references to another
    # branch are flagged so rules are never transposed across public services.
    public_service = str(public_service or "FPT").upper()
    if public_service not in {"FPT", "FPE", "FPH"}:
        public_service = "FPT"
    branch_markers = {
        "FPT": ("OUT_OF_SCOPE_FPE", (
            "fonction publique de l etat", "fonction publique d etat",
            "agent de l etat", "agents de l etat", "fonctionnaire de l etat",
            "fonctionnaires de l etat",
        ), "OUT_OF_SCOPE_FPH", (
            "fonction publique hospitaliere", "agent hospitalier",
            "agents hospitaliers", "fonctionnaire hospitalier",
            "etablissement public de sante", "personnel hospitalier",
        )),
        "FPE": ("OUT_OF_SCOPE_FPT", (
            "fonction publique territoriale", "agent territorial", "agents territoriaux",
            "fonctionnaire territorial", "collectivite territoriale", "collectivites territoriales",
        ), "OUT_OF_SCOPE_FPH", (
            "fonction publique hospitaliere", "agent hospitalier",
            "agents hospitaliers", "fonctionnaire hospitalier",
            "etablissement public de sante", "personnel hospitalier",
        )),
        "FPH": ("OUT_OF_SCOPE_FPT", (
            "fonction publique territoriale", "agent territorial", "agents territoriaux",
            "fonctionnaire territorial", "collectivite territoriale", "collectivites territoriales",
        ), "OUT_OF_SCOPE_FPE", (
            "fonction publique de l etat", "fonction publique d etat",
            "agent de l etat", "agents de l etat", "fonctionnaire de l etat",
            "fonctionnaires de l etat",
        )),
    }
    first_code, first_markers, second_code, second_markers = branch_markers[public_service]
    scope_status = f"{public_service}_PRODUCT_SCOPE"
    scope_evidence = []
    for candidate, markers in (
        (first_code, first_markers),
        (second_code, second_markers),
        ("OUT_OF_SCOPE_PRIVATE", (
            "salarie du prive", "salarie dans le prive", "secteur prive",
            "entreprise privee", "employeur prive", "droit prive",
        )),
    ):
        matched = [marker for marker in markers if _fold(marker) in folded]
        if matched:
            scope_status = candidate
            scope_evidence = matched[:3]
            break

    working_time = _explicit_working_time_declaration(current_lines[0] if current_lines else "")
    if working_time is None and use_case_state:
        declared_time = state.get("temps_travail_declare")
        if isinstance(declared_time, str):
            working_time = _explicit_working_time_declaration(declared_time)
    if working_time is None and not _hypothetical_turn(current_lines[0] if current_lines else ""):
        working_time = next((
            line.split(":", 1)[1].strip()
            for line in current_lines[1:]
            if line.startswith("Contexte de temps de travail déclaré précédemment :")
        ), None)
    agent_working_time_status = {
        "temps non complet": "NON_COMPLETE_EXPLICIT",
        "temps complet": "FULL_TIME_EXPLICIT",
    }.get(working_time, "NOT_SPECIFIED")

    hypothetical = _hypothetical_turn(current_line)
    explicit_self_versant = None if hypothetical else _explicit_self_versant(question)
    scope_mismatch_versant = (
        explicit_self_versant
        if explicit_self_versant and explicit_self_versant != public_service
        else None
    )

    local_employer_selected = bool(employer and employer != "NATIONAL")
    priorities = [
        "CODE_GENERAL_FONCTION_PUBLIQUE",
        f"{public_service}_IMPLEMENTING_LAWS_DECREES_AND_ORDERS",
        "RELEVANT_ADMINISTRATIVE_CASE_LAW",
    ]
    if public_service == "FPT" and local_employer_selected:
        priorities.append("VALIDATED_LOCAL_COLLECTIVITY_ACTS_AND_DOCUMENTS")

    return {
        "target_legal_field": {"FPT": "FRENCH_TERRITORIAL_PUBLIC_SERVICE", "FPE": "FRENCH_STATE_PUBLIC_SERVICE", "FPH": "FRENCH_HOSPITAL_PUBLIC_SERVICE"}[public_service],
        "scope_status": scope_status,
        "scope_evidence": scope_evidence,
        "explicit_self_versant_mismatch": scope_mismatch_versant,
        "topic": topic,
        "topics": matched_topics,
        "agent_status": "NOT_SPECIFIED" if hypothetical else status,
        **({"hypothetical_agent_status": status} if hypothetical and status != "NOT_SPECIFIED" else {}),
        "agent_working_time_status": "NOT_SPECIFIED" if hypothetical else agent_working_time_status,
        "temps_partiel_declare": not hypothetical and working_time == "temps partiel",
        "aspects_demandes": _requested_answer_facets(facet_text),
        "entites_agent_declarees": _declared_agent_entities(current_lines[0] if current_lines else ""),
        "public_service": public_service,
        "employer_document_scope": (
            "LOCAL_EMPLOYER_SELECTED" if public_service == "FPT" and local_employer_selected else "NATIONAL_CORPUS_ONLY"
        ),
        "research_priorities": priorities,
        "code_du_travail_rule": "DO_NOT_APPLY_WITHOUT_VERIFIED_EXPRESS_LEGAL_BASIS_OR_REFERRAL",
        "qualification_limits": [
            "Routing hints only; not a determination of legal applicability.",
            "Do not infer agent status, facts, dates, or local rules when not stated.",
            "Do not transpose rules between FPT, FPE, FPH or the private sector.",
        ],
    }


def _last_clarification(answer: str) -> str | None:
    questions = re.findall(r"[^?]{1,260}\?", str(answer or "").strip()[-1600:])
    return " ".join(questions[-1].split())[-260:] if questions else None


def _short_case_clarification(reply: str, clarification: str | None) -> dict:
    """A short declaration is meaningful only next to the relevant question."""
    if not clarification:
        return {}
    reply = " ".join(str(reply or "").split()).rstrip(".!").rstrip()
    result = {}
    if (
        re.search(r"statut|titulaire|contractuel|fonctionnaire", clarification, re.IGNORECASE)
        and re.fullmatch(r"(?:agent(?:e)?\s+)?(?:contractuel(?:le)?|titulaire|stagiaire|fonctionnaire)", reply, re.IGNORECASE)
    ):
        result["status"] = reply[:120] + " (réponse explicite à la clarification précédente)"
        result["supersedes_contract"] = bool(re.fullmatch(
            r"(?:agent(?:e)?\s+)?(?:titulaire|stagiaire)", reply, re.IGNORECASE,
        ))
    if (
        re.search(r"\bCDD\b|\bCDI\b", clarification, re.IGNORECASE)
        and re.fullmatch(r"(?:en\s+)?(?:CDD|CDI)", reply, re.IGNORECASE)
    ):
        result["contract"] = re.sub(r"^en\s+", "", reply, flags=re.IGNORECASE).upper()
    if (
        re.search(r"temps\s+(?:partiel|complet|non complet)", clarification, re.IGNORECASE)
        and re.fullmatch(r"(?:(?:à|a)\s+)?temps\s+(?:partiel|complet|non complet)", reply, re.IGNORECASE)
    ):
        result["working_time"] = reply[:120]
    return result


def build_legal_conversation_state(
    current_question: str,
    conversation_history: list[dict] | None = None,
    is_followup: bool = False,
    current_turn_metadata: dict | None = None,
    *, conversational: bool = False,
) -> dict:
    """Build a bounded legal case context from user-declared facts only.

    Assistant prose is never promoted to fact or legal authority. Historical
    metadata is inherited only for a classified follow-up; current-turn values
    take precedence over older declarations.
    """
    state = {
        "continuity": "FOLLOW_UP" if is_followup else "NEW_TOPIC",
        "facts_origin": "USER_DECLARATIONS_ONLY",
        "agent_status_declare": None,
        "temps_travail_declare": None,
        "type_contrat_declare": None,
        "employeur_selectionne": None,
        "periode_faits_declaree": None,
        "messages_utilisateur_pertinents": [],
        "question_clarification_precedente": None,
        "limits": [
            "Les déclarations utilisateur ne sont pas des faits matériellement vérifiés.",
            "Les réponses antérieures de l'assistant ne constituent jamais une preuve juridique.",
            "Un nouveau sujet ne récupère pas les faits personnels d'un dossier antérieur.",
        ],
    }
    history = [
        item for item in (conversation_history or [])
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"}
    ]
    user_records = [item for item in history if item.get("role") == "user"]
    # Keep the actual adjacent assistant question, not an independently
    # filtered list of assistant messages. Assistant content is a routing hint
    # only; the declaration always comes from the user's own reply.
    historical_replies = {}
    if is_followup:
        for index, record in enumerate(history):
            if (index and record.get("role") == "user"
                    and history[index - 1].get("role") == "assistant"):
                reply = _short_case_clarification(
                    record.get("content"), _last_clarification(history[index - 1].get("content")),
                )
                if reply:
                    historical_replies[id(record)] = reply
    # Restrict inherited facts to the latest substantive user topic and its
    # short follow-ups. Older independent topics are not part of this case.
    relevant_user_records = []
    if is_followup:
        for record in reversed(user_records):
            content = str(record.get("content") or "").strip()
            if not content:
                continue
            relevant_user_records.append(record)
            if (not _CONTEXTUAL_FOLLOWUP.match(content)
                    and not _CLARIFICATION_REPLY.match(content)
                    and id(record) not in historical_replies
                    and not (conversational and _conversational_reference(content))):
                break
        relevant_user_records.reverse()
    current = " ".join(str(current_question or "").split())

    def metadata_of(record: dict) -> dict:
        value = record.get("metadata")
        if isinstance(value, dict):
            return value
        return {}

    current_meta = current_turn_metadata if isinstance(current_turn_metadata, dict) else {}
    records = relevant_user_records + [{"role": "user", "content": current, "metadata": current_meta}]

    status_declaration = None
    working_time_declaration = None
    contract_declaration = None
    contract_superseded = False
    for record in reversed(records):
        content = str(record.get("content") or "")
        if _hypothetical_turn(content):
            continue
        reply = historical_replies.get(id(record), {})
        if status_declaration is None and reply.get("status"):
            status_declaration = reply["status"]
            if reply.get("supersedes_contract") and contract_declaration is None:
                contract_superseded = True
        if working_time_declaration is None and reply.get("working_time"):
            working_time_declaration = reply["working_time"]
        if contract_declaration is None and not contract_superseded and reply.get("contract"):
            contract_declaration = reply["contract"]
        if status_declaration is None:
            match = re.search(
                r"\bje ne suis (?:plus|pas|jamais) "
                r"(?:(?:un|une|agent(?:e)?)\s+)?(?:contractuel(?:le)?s?|"
                r"stagiaires?|titulaires?|fonctionnaires?)\b",
                content,
                re.IGNORECASE,
            ) or _declared_status(content)
            if match:
                status_declaration = match.group(0)[:180]
                if (contract_declaration is None and re.fullmatch(
                    r"(?:(?:je suis|mon statut est|je travaille (?:comme|en tant que))\s+"
                    r"(?:(?:un|une)\s+)?(?:(?:agent|agente|fonctionnaire)\s+)?"
                    r"(?:titulaire|stagiaire)|"
                    r"(?:je viens d['’]être|j['’]ai été|je suis)\s+"
                    r"(?:(?:un|une|agent(?:e)?)\s+)?titularisé(?:e|s|es)?)",
                    status_declaration, re.IGNORECASE,
                )):
                    contract_superseded = True
        if working_time_declaration is None:
            match = re.search(
                r"\bje ne suis (?:plus|pas) (?:à|a) temps "
                r"(?:partiel|complet|non complet)\b",
                content,
                re.IGNORECASE,
            ) or re.search(
                r"\b(?:je suis|je travaille)\s+(?:à|a)\s+temps\s+"
                r"(?:partiel|complet|non complet)\b",
                content,
                re.IGNORECASE,
            )
            if match:
                declaration = match.group(0)[:120].strip()
                working_time_declaration = declaration
            else:
                # Reuse the canonical explicit-declaration parser for statements
                # such as "mon poste est à temps complet" or "je travaille à
                # temps plein". A bare reply needs a matching clarification.
                if not re.fullmatch(
                    r"(?:à\s+|a\s+)?temps\s+(?:partiel|complet|non complet|plein)[.!]?",
                    content.strip(), re.IGNORECASE,
                ):
                    working_time_declaration = _explicit_working_time_declaration(content)
        if contract_declaration is None and not contract_superseded:
            match = re.search(
                r"\bje ne suis plus en (CDD|CDI)\b",
                content,
                re.IGNORECASE,
            )
            if match:
                contract_declaration = "NON_CONTRACTUEL"
            else:
                match = re.search(
                    r"\bje suis (?:un\s+)?agent\s+contractuel(?:le)?\s+en\s+(CDD|CDI)\b",
                    content,
                    re.IGNORECASE,
                ) or re.search(
                    r"\b(?:je suis en|mon contrat est un)\s+(CDD|CDI)\b",
                    content,
                    re.IGNORECASE,
                )
                if match:
                    contract_declaration = match.group(1).upper()
    if (
        status_declaration
        and re.search(r"\bje ne suis (?:plus|pas|jamais) "
                      r"(?:(?:un|une|agent(?:e)?)\s+)?contractuel(?:le)?s?\b",
                      status_declaration, re.IGNORECASE)
        and not re.search(r"\b(?:je suis en|mon contrat est un)\s+(?:CDD|CDI)\b",
                          current, re.IGNORECASE)
    ):
        contract_declaration = "NON_CONTRACTUEL"
    previous_clarification = (
        _last_clarification(history[-1].get("content"))
        if is_followup and history and history[-1].get("role") == "assistant" else None
    )
    current_reply = _short_case_clarification(current, previous_clarification)
    if current_reply.get("status"):
        status_declaration = current_reply["status"]
        if current_reply.get("supersedes_contract"):
            contract_declaration = None
    if current_reply.get("contract"):
        contract_declaration = current_reply["contract"]
    if current_reply.get("working_time"):
        working_time_declaration = current_reply["working_time"]

    state["agent_status_declare"] = status_declaration
    state["temps_travail_declare"] = working_time_declaration
    state["type_contrat_declare"] = contract_declaration

    employer = current_meta.get("employer")
    if not employer or employer == "NATIONAL":
        for record in reversed(relevant_user_records):
            previous_employer = metadata_of(record).get("employer")
            if previous_employer and previous_employer != "NATIONAL":
                employer = previous_employer
                break
    state["employeur_selectionne"] = employer if employer and employer != "NATIONAL" else None

    period_keys = ("facts_date", "facts_start_date", "facts_end_date", "situation_ongoing")
    current_period = {key: current_meta.get(key) for key in period_keys}
    if not any(current_period.get(key) for key in period_keys):
        for record in reversed(relevant_user_records):
            candidate = {key: metadata_of(record).get(key) for key in period_keys}
            if any(candidate.get(key) for key in period_keys):
                current_period = candidate
                break
    if any(current_period.get(key) for key in period_keys):
        state["periode_faits_declaree"] = {
            "date_exacte": current_period.get("facts_date"),
            "debut": current_period.get("facts_start_date"),
            "fin": current_period.get("facts_end_date"),
            "situation_en_cours": bool(current_period.get("situation_ongoing")),
            "origine": "déclaration utilisateur dans cette conversation",
        }

    relevant_user_messages = [
        str(record.get("content") or "").strip()[:1200]
        for record in relevant_user_records[-6:]
        if str(record.get("content") or "").strip()
    ]
    state["messages_utilisateur_pertinents"] = relevant_user_messages
    state["question_clarification_precedente"] = previous_clarification
    return state
