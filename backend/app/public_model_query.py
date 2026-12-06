"""Project chat text into a bounded, public legal vocabulary, never raw text."""
import re
import unicodedata

PUBLIC_TERMS = (
    "temps de travail",
    "temps partiel",
    "temps partiel therapeutique",
    "temps non complet",
    "heures supplementaires",
    "heures sup",
    "ihts",
    "astreinte",
    "annualisation",
    "repos compensateur",
    "travail de nuit",
    "travail le dimanche",
    "sanction",
    "discipline",
    "conseil de discipline",
    "avertissement",
    "blame",
    "revocation",
    "exclusion temporaire",
    "dossier individuel",
    "rapport hierarchique",
    "insuffisance professionnelle",
    "radiation des cadres",
    "licenciement",
    "fin de contrat",
    "renouvellement",
    "non renouvellement",
    "recrutement",
    "periode d essai",
    "titularisation",
    "stagiaire",
    "fonctionnaire",
    "contractuel",
    "cdd",
    "cdi",
    "syndicat",
    "droit syndical",
    "cst",
    "cap",
    "ccp",
    "formation specialisee",
    "credit d heures",
    "decharge syndicale",
    "autorisation speciale d absence",
    "asa",
    "greve",
    "droit de retrait",
    "charge de travail",
    "sous effectif",
    "risques professionnels",
    "risques psychosociaux",
    "sante et securite",
    "accident de service",
    "maladie professionnelle",
    "citis",
    "conge maladie",
    "clm",
    "cld",
    "cmo",
    "inaptitude",
    "reclassement",
    "handicap",
    "rqth",
    "amenagement du poste",
    "medecine preventive",
    "harcelement",
    "agression",
    "protection fonctionnelle",
    "discrimination",
    "remuneration",
    "traitement indiciaire",
    "regime indemnitaire",
    "rifseep",
    "ifse",
    "nbi",
    "qpv",
    "prime",
    "indemnite",
    "conges annuels",
    "conge annuel",
    "conge parental",
    "conge maternite",
    "conge paternite",
    "compte epargne temps",
    "cet",
    "retraite",
    "pension",
    "teletravail",
    "formation professionnelle",
    "cpf",
    "avancement",
    "promotion interne",
    "entretien professionnel",
    "mobilite",
    "mutation",
    "detachement",
    "disponibilite",
    "demission",
    "droit a la formation",
    "deontologie",
    "cumul d activites",
    "obligation de reserve",
    "secret professionnel",
    "lanceur d alerte",
    "recours",
    "contestation",
    "delai",
    "prescription",
    "preuve",
    "demande",
    "refus",
    "eligibilite",
    "calcul",
    "motivation",
    "procedure",
    "jurisprudence",
    "competence",
    "egalite",
    "conditions",
    "obligation",
)
PUBLIC_PREFIX = "fonction publique territoriale"


def public_query_from_terms(terms):
    if (not isinstance(terms, (list, tuple)) or len(terms) > 16
            or any(type(term) is not str or term not in PUBLIC_TERMS for term in terms)
            or len(set(terms)) != len(terms)):
        raise ValueError("Invalid public legal vocabulary")
    result = PUBLIC_PREFIX
    for term in terms:
        if len(result) + len(term) + 3 > 500:
            break
        result += " ; " + term
    return result


# Common spoken French, acronyms and paraphrases are normalized to known
# public concepts. No user-provided token is copied into the worker payload.
_PUBLIC_ALIASES = {
    "accident du travail": "accident de service",
    "accident de travail": "accident de service",
    "arret maladie": "conge maladie",
    "arret de travail": "conge maladie",
    "mi temps therapeutique": "temps partiel therapeutique",
    "temps partiel therapeutique tpt": "temps partiel therapeutique",
    "tpt": "temps partiel therapeutique",
    "heures supp": "heures supplementaires",
    "heures sup payees": "heures supplementaires",
    "demi traitement": "traitement indiciaire",
    "mise en dispo": "disponibilite",
    "rapport de mon chef": "rapport hierarchique",
    "rapport de mon superieur": "rapport hierarchique",
    "entretien annuel": "entretien professionnel",
    "fin de cdd": "fin de contrat",
    "contrat non renouvele": "non renouvellement",
    "virer": "licenciement",
    "licencie": "licenciement",
    "tele travailler": "teletravail",
    "comite social territorial": "cst",
    "commission administrative paritaire": "cap",
    "commission consultative paritaire": "ccp",
    "chsct": "formation specialisee",
    "conge de longue maladie": "clm",
    "conge de longue duree": "cld",
    "conge de maladie ordinaire": "cmo",
    "quartier prioritaire": "qpv",
    "nouvelle bonification indiciaire": "nbi",
    "temps non complet": "temps non complet",
}


def _term_pattern(term):
    ending = "s?" if len(term.split()[-1]) >= 5 and not term.endswith(("s", "x", "z")) else ""
    return re.compile(r"(?<![a-z0-9])" + re.escape(term) + ending + r"(?![a-z0-9])")


_PUBLIC_PATTERNS = tuple(
    (_term_pattern(term), term, len(term)) for term in PUBLIC_TERMS
) + tuple(
    (_term_pattern(alias), term, len(alias)) for alias, term in _PUBLIC_ALIASES.items()
)


def project_terms(question):
    from .legal_topic_registry import normalize_administrative_acronyms
    normalized = normalize_administrative_acronyms(str(question or ""))
    folded = unicodedata.normalize("NFKD", normalized.casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = re.sub(r"[^a-z0-9]+", " ", folded).strip()
    matched = []
    for pattern, term, length in _PUBLIC_PATTERNS:
        match = pattern.search(folded)
        if match:
            matched.append((match.start(), -length, term))
    return tuple(dict.fromkeys(term for _, _, term in sorted(matched)))[:16]


def project_query(question):
    return public_query_from_terms(project_terms(question))
