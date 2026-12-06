"""Focused FPT framework discovery. Questions to investigate, not legal rules."""
import re
import unicodedata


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
