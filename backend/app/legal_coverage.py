"""Focused FPT framework discovery. Questions to investigate, not legal rules."""
import re
import unicodedata


def _fold(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(
        char for char in unicodedata.normalize("NFKD", str(value).casefold())
        if not unicodedata.combining(char)
    )).split())


def framework_aspects(question, *, public_service, question_intent, followup=False):
    """Only broad, standalone framework requests; don't extrapolate personal facts."""
    q = _fold(question)
    if public_service != "FPT" or question_intent != "GENERAL_INFORMATION" or followup:
        return ()
    if len(q.split()) > 22 or not re.match(
        r"^(?:quelles? sont les regles|quelles? sont les conditions generales|comment fonctionne|quel est le regime|explique(?: moi)? (?:le|la|les))\b", q
    ):
        return ()
    if re.search(r"\b(?:therapeutique|tpt|ihts|heures supplementaires|temps non complet|refus|recours|remuneration|quotite|handicap|enfant|maladie|contractuel|contractuels|fonctionnaire|fonctionnaires|de droit|sur autorisation)\b", q):
        return ()
    if re.search(r"\btemps partiel\b", q):
        return (
            ("temps partiel sur autorisation", "fonction publique territoriale décret 2004-777 temps partiel sur autorisation fonctionnaire contractuel conditions quotités"),
            ("temps partiel de droit", "fonction publique territoriale CGFP décret 2004-777 temps partiel de droit conditions bénéficiaires quotités"),
            ("demande, refus et recours", "fonction publique territoriale temps partiel demande autorisation refus motivation entretien recours durée renouvellement décret 2004-777"),
        )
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
