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


def project_terms(question):
    folded = unicodedata.normalize("NFKD", str(question or "").casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = re.sub(r"[^a-z0-9]+", " ", folded).strip()
    matched = []
    for term in PUBLIC_TERMS:
        ending = "s?" if len(term.split()[-1]) >= 5 and not term.endswith(("s", "x", "z")) else ""
        match = re.search(r"(?<![a-z0-9])" + re.escape(term) + ending + r"(?![a-z0-9])", folded)
        if match:
            matched.append((match.start(), -len(term), term))
    return tuple(term for _, _, term in sorted(matched)[:16])


def project_query(question):
    return public_query_from_terms(project_terms(question))
