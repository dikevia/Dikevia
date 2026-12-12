"""Focused FPT framework discovery. Questions to investigate, not legal rules."""
import re
import unicodedata

from .evidence_text import build_legal_evidence_text
from .legal_assurance import _rerank_tokens
from .legal_qualification import _requested_answer_facets, question_request_clauses
from .legal_search_plan import select_required_research_axes
from .semantic_first import semantic_synthesis_issues


_FACET_QUESTIONS = {
    "DEFINITION": "Définition du mécanisme demandé",
    "DROIT_OU_OBLIGATION": "Droit ou obligation dans la situation décrite",
    "DROITS_EXPLICITES": "Droits demandés",
    "OBLIGATIONS_EXPLICITES": "Obligations demandées",
    "MONTANT_OU_CALCUL": "Montant ou mode de calcul demandé",
    "DELAI": "Délai demandé et point de départ",
    "PREUVE": "Éléments de preuve demandés",
    "DEMARCHE": "Démarche demandée",
    "RECOURS": "Recours demandé",
}
_OPERATIVE_WORDING = re.compile(
    r"\b(?:doit|doivent|peut|peuvent|est de|sont de|a droit|ont droit|ouvre droit|"
    r"est tenu|sont tenus|est obligatoire|est interdit|a compter de|au plus tard|"
    r"est accorde|est attribue|est soumis|est fixe|prend effet)\b"
)
_GENERIC_TERMS = _rerank_tokens("droit obligation règle cadre condition modalités régime disposition "
                               "demande situation conséquence fonction publique territoriale agent applicable "
                               "quel quelle quels quelles comment demander délai preuve démarche recours")


def follow_requested_points(axes, question, facets, plan, *, request_grounded=False,
                            preserve_explicit_dimensions=False):
    """Preserve deterministic axes and anchor additions to the current request."""
    points = list(axes)
    requests = question_request_clauses(question) if request_grounded else [question]
    if request_grounded:
        explicit_points = []
        for request in requests:
            request_facets = _requested_answer_facets(request)
            if preserve_explicit_dimensions:
                # The shared right/obligation facet misses nominal coordinated
                # requests. Distinguish only dimensions literally requested;
                # retain the whole clause so its shared object is not lost.
                wording = _fold(request)
                explicit_roles = [
                    facet for facet, pattern in (
                        ("DROITS_EXPLICITES", r"\b(?:mes|nos|vos|ses|leurs|les) droits\b"),
                        ("OBLIGATIONS_EXPLICITES", r"\b(?:mes|nos|vos|ses|leurs|les) obligations\b"),
                    ) if re.search(pattern, wording)
                ]
                if explicit_roles:
                    request_facets = [*explicit_roles, *(facet for facet in request_facets
                                      if facet != "DROIT_OU_OBLIGATION")]
            for facet in request_facets or [None]:
                label = _FACET_QUESTIONS.get(facet)
                point = f"{label} — {request}" if label else request
                explicit_points.append(point)
        # Explicit user requests precede inferred axes within the ten-axis cap.
        points = explicit_points + points if preserve_explicit_dimensions else points + explicit_points
    request_tokens = [_rerank_tokens(request) - _GENERIC_TERMS for request in requests]
    for issue in semantic_synthesis_issues(plan):
        issue_terms = _rerank_tokens(issue) - _GENERIC_TERMS
        if not issue_terms:
            continue
        if not any(issue_terms.issubset(terms) for terms in request_tokens):
            continue
        if request_grounded and any(
            (_rerank_tokens(point.partition(" — ")[2] or point) - _GENERIC_TERMS) == issue_terms
            for point in points
        ):
            continue
        if not set(_requested_answer_facets(issue)).issubset(facets):
            continue
        points.append(issue)
    if request_grounded:
        return select_required_research_axes(points)
    represented = {facet for point in points for facet in _requested_answer_facets(point)}
    for facet in facets:
        if facet in _FACET_QUESTIONS and facet not in represented:
            points.append(f"{_FACET_QUESTIONS[facet]} — {question}")
    return select_required_research_axes(points)


def point_subject(point):
    label, _, subject = point.partition(" — ")
    return subject if subject and label in _FACET_QUESTIONS.values() else point


def requested_search_leads(points):
    """Use a request as a standalone query only when it names a searchable subject."""
    return [
        (f"{point.partition(' — ')[0]} : {subject}" if point_facets(point, request_grounded=True)
         in (["DROITS_EXPLICITES"], ["OBLIGATIONS_EXPLICITES"]) else subject)
        for point in points for subject in [point_subject(point)]
        if len(_rerank_tokens(subject) - _GENERIC_TERMS) >= 2
    ]


def point_facets(point, *, request_grounded=False):
    label, separator, _ = point.partition(" — ")
    for facet, wording in _FACET_QUESTIONS.items():
        if separator and wording == label:
            return [facet]
    return [] if separator and not request_grounded else _requested_answer_facets(point)


def passage_addresses_point(point, passage, *, request_grounded=False):
    """Require substantive wording from the provision itself to screen documentary gaps."""
    subject = point_subject(point) if request_grounded else (point.partition(" — ")[2] or point)
    terms = _rerank_tokens(subject) - _GENERIC_TERMS
    common = terms & _rerank_tokens(passage)
    return (
        bool(terms)
        and len(common) >= min(2, len(terms))
        and len(common) * 2 >= len(terms)
        and bool(_OPERATIVE_WORDING.search(_fold(passage)))
    )



def _fold(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(
        char for char in unicodedata.normalize("NFKD", str(value).casefold())
        if not unicodedata.combining(char)
    )).split())


# Whole-question matching protects narrow or compound questions from generic expansion.
_BROAD_PREFIX = r"(?:quelles? sont les regles|quelles? sont les conditions generales|comment fonctionne|quel est le regime|quel est le role|quelles sont les missions|quelles sont les competences|explique(?: moi)?)"
_BROAD_SUFFIX = r"(?: (?:dans la fonction publique territoriale|en fpt|dans la fpt|pour les agents territoriaux|territoriale))?"
_ARTICLE = r"(?:du |de la |des |de l |de |d |le |la |les |l )?"

_FRAMEWORKS = (
    (r"temps partiel", (
        ("temps partiel sur autorisation", "décret 2004-777 temps partiel sur autorisation fonctionnaire contractuel conditions quotités"),
        ("temps partiel de droit", "CGFP décret 2004-777 temps partiel de droit conditions bénéficiaires quotités"),
        ("demande, refus et recours", "temps partiel demande autorisation refus motivation entretien recours durée renouvellement décret 2004-777"),
    )),
    (r"procedure disciplinaire|sanctions? disciplinaires?|discipline", (
        ("sanctions et statut de l'agent", "CGFP sanctions disciplinaires fonctionnaires stagiaires contractuels groupes sanctions"),
        ("garanties de défense et procédure", "CGFP décret 89-677 décret 88-145 procédure disciplinaire dossier assistance défense conseil de discipline"),
        ("décision et contestation", "sanction disciplinaire motivation proportionnalité décision notification recours jurisprudence administrative"),
    )),
    (r"cst|comite social territorial", (
        ("compétences et consultations du CST", "CGFP comité social territorial compétences consultation organisation services avis"),
        ("fonctionnement et information des représentants", "CGFP comité social territorial fonctionnement ordre du jour documents délais réunion règlement intérieur"),
        ("avis et suites", "CGFP comité social territorial avis vote suites consultation nouvelle délibération"),
    )),
    (r"formation specialisee(?: du cst)?", (
        ("attributions en santé et sécurité", "CGFP formation spécialisée santé sécurité conditions travail compétences consultation prévention risques"),
        ("fonctionnement et moyens", "CGFP formation spécialisée représentants personnel documents réunions visites enquêtes moyens"),
        ("signalement et suites", "CGFP formation spécialisée danger grave imminent signalement enquête avis suivi mesures"),
    )),
    (r"cap|commission administrative paritaire", (
        ("compétences de la CAP", "CGFP commission administrative paritaire fonctionnaires compétences décisions individuelles consultation"),
        ("fonctionnement et garanties", "CGFP commission administrative paritaire composition fonctionnement saisine dossier représentants"),
        ("avis et suites", "CGFP commission administrative paritaire avis décision contestation voies recours"),
    )),
    (r"ccp|commission consultative paritaire", (
        ("compétences de la CCP", "CGFP commission consultative paritaire agents contractuels compétences consultation décisions individuelles"),
        ("fonctionnement et garanties", "CGFP commission consultative paritaire composition fonctionnement saisine dossier représentants"),
        ("avis et suites", "CGFP commission consultative paritaire avis décision contestation voies recours"),
    )),
    (r"droit syndical|droits syndicaux", (
        ("exercice et garanties du droit syndical", "CGFP droit syndical agents territoriaux liberté exercice mandat représentants garanties"),
        ("moyens et temps syndical", "CGFP droits syndicaux autorisations absence décharges activité crédit temps locaux information formation"),
        ("démarches et contestation", "CGFP exercice droit syndical demande autorisation refus nécessités service recours"),
    )),
)


def framework_aspects(question, *, public_service, question_intent, followup=False):
    """Only broad, standalone framework requests; don't extrapolate personal facts."""
    if public_service != "FPT" or question_intent != "GENERAL_INFORMATION" or followup:
        return ()
    q = _fold(question)
    if len(q.split()) > 22:
        return ()
    for subject, aspects in _FRAMEWORKS:
        pattern = _BROAD_PREFIX + " " + _ARTICLE + "(?:" + subject + ")" + _BROAD_SUFFIX
        if re.fullmatch(pattern, q) or (
            subject == r"droit syndical|droits syndicaux"
            and re.fullmatch(r"quels sont les droits syndicaux" + _BROAD_SUFFIX, q)
        ):
            return tuple((label, "fonction publique territoriale " + query) for label, query in aspects)
    return ()


def framework_queries(original, aspects, *, limit=5):
    """Keep the original lead and reserve distinct framework aspects, no added fan-out."""
    if not aspects:
        return list(original)[:limit]
    values = [*original[:1], *(query for _, query in aspects), *original[1:]]
    return list(dict.fromkeys(values))[:limit]


def coverage_guidance(aspects):
    if not aspects:
        return ""
    return (
        "\nCOUVERTURE DU CADRE JURIDIQUE : examiner séparément " +
        " ; ".join(label for label, _ in aspects) +
        ". Ces rubriques sont des pistes de recherche et non des règles ni des conditions "
        "obligatoires de validation. Distingue les régimes, ne généralise pas une disposition "
        "à un autre statut. Réponds avec les preuves disponibles et signale les rubriques "
        "non documentées, sans inventer ni rejeter les propositions indépendantes étayées."
    )



# Optional documentary coverage markers, not entailment or legal applicability.
# Each match must occur in the same bounded text actually prepared for synthesis.
_EVIDENCE_MARKERS = {
    "temps partiel sur autorisation": (
        r"\btemps partiel sur autorisation\b", r"\btemps partiel\b.{0,220}\bnecessites du service\b",
        r"\bnecessites du service\b.{0,220}\btemps partiel\b",
    ),
    "temps partiel de droit": (
        r"\btemps partiel de droit\b", r"\btemps partiel\b.{0,160}\b(?:de plein droit|accorde de droit)\b",
        r"\b(?:de plein droit|accorde de droit)\b.{0,160}\btemps partiel\b",
    ),
    "demande, refus et recours": (
        r"\brefus\b.{0,200}\b(?:motivation|motive|entretien|recours|temps partiel)\b",
        r"\btemps partiel\b.{0,180}\b(?:renouvellement|refus|reintegre|reintegration)\b",
        r"\b(?:renouvellement|refus|reintegre|reintegration)\b.{0,180}\btemps partiel\b",
    ),
    "sanctions et statut de l'agent": (
        r"\b(?:sanctions? disciplinaires?|sanctions? du premier groupe)\b.{0,240}\b(?:avertissement|blame|exclusion|revocation|licenciement)\b",
        r"\b(?:avertissement|blame|exclusion|revocation)\b.{0,200}\b(?:fonctionnaire|stagiaire|contractuel|sanction)\b",
    ),
    "garanties de défense et procédure": (
        r"\b(?:communication|consultation|integralite)\b.{0,100}\bdossier\b",
        r"\b(?:assiste|assistance)\b.{0,90}\bdefenseur\b", r"\bconseil de discipline\b.{0,160}\b(?:convocation|audition|dossier|observations)\b",
    ),
    "décision et contestation": (
        r"\bsanction\b.{0,160}\b(?:motivee|motivation|proportionnalite|recours|notification)\b",
        r"\b(?:annulation|contestation|notification)\b.{0,160}\bsanction\b",
    ),
    "compétences et consultations du CST": (
        r"\b(?:comite social territorial|cst)\b.{0,220}\b(?:consulte|consultation|competences|attributions)\b",
    ),
    "fonctionnement et information des représentants": (
        r"\b(?:ordre du jour|documents)\b.{0,140}\b(?:reunion|membres|delai|adresse|transmis|communication)\b",
        r"\b(?:membres|reunion)\b.{0,140}\b(?:ordre du jour|documents)\b",
    ),
    "avis et suites": (
        r"\bavis\b.{0,160}\b(?:vote|unanimite|reexamen|nouvelle deliberation|nouvelle consultation)\b",
        r"\b(?:vote|unanimite|reexamen)\b.{0,160}\bavis\b",
    ),
    "attributions en santé et sécurité": (
        r"\bformation specialisee\b.{0,220}\b(?:prevention|risques|sante|securite|conditions de travail)\b",
    ),
    "fonctionnement et moyens": (
        r"\b(?:visites?|enquetes?)\b.{0,160}\b(?:formation specialisee|representants|delegation|services)\b",
        r"\bformation specialisee\b.{0,160}\b(?:visites?|enquetes?|moyens|reunions?)\b",
    ),
    "signalement et suites": (
        r"\bdanger grave et imminent\b.{0,220}\b(?:signal|enquete|registre|alerte)\w*\b",
        r"\b(?:signal|enquete|registre|alerte)\w*\b.{0,220}\bdanger grave et imminent\b",
    ),
    "compétences de la CAP": (
        r"\b(?:commission administrative paritaire|cap)\b.{0,220}\b(?:consulte|consultation|competences|saisie|attributions)\b",
    ),
    "compétences de la CCP": (
        r"\b(?:commission consultative paritaire|ccp)\b.{0,220}\b(?:consulte|consultation|competences|saisie|attributions)\b",
    ),
    "fonctionnement et garanties": (
        r"\b(?:commission|representants)\b.{0,160}\b(?:composition|quorum|convocation|dossier|saisine)\b",
        r"\b(?:composition|quorum|convocation|dossier|saisine)\b.{0,160}\b(?:commission|representants)\b",
    ),
    "exercice et garanties du droit syndical": (
        r"\b(?:droit syndical|liberte syndicale|mandat syndical|activite syndicale)\b.{0,200}\b(?:garanti|libre|discrimination|liberte|exercice)\w*\b",
    ),
    "moyens et temps syndical": (
        r"\b(?:decharges? d activite de service|credit de temps syndical|locaux? syndicaux?|autorisation speciale d absence syndicale|reunion d information syndicale)\b",
    ),
    "démarches et contestation": (
        r"\b(?:refus|autorisation|demande)\b.{0,180}\b(?:syndical|syndicale|necessites du service|recours)\b",
    ),
}


def framework_evidence_labels(source, aspects):
    """Match only optional aspects in the text sent to synthesis; no new authority."""
    if not aspects or source.get("claim_eligible") is not True:
        return frozenset()
    integrity = source.get("citation_integrity")
    if not isinstance(integrity, dict) or integrity.get("valid") is not True:
        return frozenset()
    if source.get("analysis_eligible") is False or source.get("research_axis_relevant") is False:
        return frozenset()
    if source.get("content_kind") == "METADATA":
        return frozenset()
    metadata = source.get("raw_metadata")
    if source.get("private_test_only") or (isinstance(metadata, dict) and metadata.get("private_test_only")):
        return frozenset()
    if source.get("source_type") in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT", "PERSONAL_DOCUMENT"}:
        return frozenset()
    passage = _fold(build_legal_evidence_text(
        source.get("full_text") or source.get("text") or "",
        source.get("analysis_excerpt") or source.get("excerpt"),
        max_chars=8500,
        prioritize_excerpt=source.get("source_type") == "LEGIFRANCE_LODA",
    ))
    return frozenset(
        label for label, _ in aspects
        if any(re.search(pattern, passage) for pattern in _EVIDENCE_MARKERS.get(label, ()))
    )


def reserve_framework_sources(sources, aspects, eligible, chosen, limit):
    """Return additional indices; preserve existing required choices and rank ties."""
    if not aspects or len(chosen) >= limit:
        return ()
    uncovered = {label for label, _ in aspects}
    matches = {index: framework_evidence_labels(sources[index], aspects) for index in eligible}
    for index in chosen:
        uncovered.difference_update(matches.get(index, ()))
    extra = []
    remaining = [index for index in eligible if index not in chosen]
    while remaining and uncovered and len(chosen) + len(extra) < limit:
        index = max(remaining, key=lambda i: (len(matches[i] & uncovered), -i))
        covered = matches[index] & uncovered
        if not covered:
            break
        extra.append(index)
        uncovered.difference_update(covered)
        remaining.remove(index)
    return tuple(extra)
