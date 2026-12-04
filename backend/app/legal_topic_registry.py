"""Shared, deterministic legal-topic vocabulary used across Juris retrieval stages.

This registry supplies retrieval terms only. It never establishes legal scope,
applicability, a person's status, or the validity of a source.
"""
from __future__ import annotations

import re


_ADMINISTRATIVE_ACRONYMS = (
    "ASA", "CAP", "CCP", "CDI", "CDD", "CET", "CGFP", "CITIS", "CLM",
    "CLD", "CMO", "CST", "FPH", "FPE", "FPT", "IFSE", "IHTS", "NBI",
    "RIFSEEP", "RQTH", "TPT",
)
_DOTTED_ACRONYM = re.compile(
    r"(?<!\w)(?:" + "|".join(r"\.\s*".join(acronym) for acronym in _ADMINISTRATIVE_ACRONYMS)
    + r")(?:\.(?!\w))?(?!\w)", re.IGNORECASE,
)


def normalize_administrative_acronyms(value: str) -> str:
    """Unify dotted spellings only for established administrative acronyms."""
    return _DOTTED_ACRONYM.sub(
        lambda match: re.sub(r"[.\s]", "", match[0]).upper(), value,
    )

DISABILITY_WORKPLACE_TOPIC = {
    "key": "handicap_amenagement_poste",
    "scope_key": "DISABILITY_WORKPLACE_ADJUSTMENT",
    "triggers": (
        "rqth",
        "reconnaissance de la qualite de travailleur handicape",
        "reconnaissance qualite travailleur handicape",
        "travailleur handicape",
        "travailleuse handicapee",
        "personne en situation de handicap",
        "personnes en situation de handicap",
        "handicap",
        "amenagement de poste",
        "amenagement du poste",
        "adaptation du poste",
        "adaptation de mon poste",
        "adaptation de son poste",
        "adapter mon poste",
        "poste adapte",
        "amenagement des conditions de travail",
        "adaptation des conditions de travail",
        "maintien dans l emploi avec handicap",
    ),
    "search_expansion": (
        "fonction publique territoriale agent public travailleur handicapé RQTH "
        "CGFP article L131-8 mesures appropriées handicap aménagement raisonnable "
        "adaptation du poste maintien dans l'emploi décret 85-603 du 10 juin 1985 "
        "article 24 médecin de prévention aménagement des conditions de travail "
        "jurisprudence administrative discrimination handicap"
    ),
    "search_axes": (
        "CGFP article L131-8 fonction publique territoriale handicap personnes en situation de handicap mesures appropriées aménagement raisonnable maintien dans l'emploi",
        "fonction publique territoriale décret 85-603 du 10 juin 1985 article 24 médecin de prévention aménagement du poste adaptation des conditions de travail handicap",
        "jurisprudence administrative fonction publique territoriale RQTH handicap refus aménagement raisonnable poste discrimination maintien dans l'emploi",
    ),
    "corpus_expansion": (
        "CGFP article L131-8 mesures appropriées personnes en situation de handicap "
        "aménagement raisonnable adaptation du poste maintien dans l'emploi "
        "décret 85-603 article 24 médecin de prévention"
    ),
    "cgfp_expansion": (
        "CGFP L131-8 L131-10 handicap travailleurs handicapés personnes en situation "
        "de handicap mesures appropriées aménagement poste adaptation conditions "
        "travail maintien emploi"
    ),
    "cgfp_anchors": (
        "personnes en situation de handicap",
        "personnes handicapees",
        "travailleurs handicapes",
        "travailleur handicape",
        "handicap",
        "mesures appropriees",
        "amenagement raisonnable",
        "amenagement de poste",
        "adaptation du poste",
        "maintien dans l emploi",
    ),
    "scope_markers": (
        "rqth",
        "reconnaissance de la qualite de travailleur handicape",
        "travailleur handicape",
        "personne en situation de handicap",
        "personnes en situation de handicap",
        "handicap",
        "mesures appropriees",
        "amenagement raisonnable",
        "amenagement de poste",
        "amenagements de poste",
        "amenagement de poste de travail",
        "amenagements de poste de travail",
        "amenagement du poste",
        "adaptation du poste",
        "adaptation de mon poste",
        "adaptation de son poste",
        "amenagement des conditions de travail",
        "conditions d exercice des fonctions",
        "etat de sante",
        "maintien dans l emploi",
        "medecin de prevention",
        "medecin du service de medecine preventive",
        "service de medecine preventive",
    ),
}
