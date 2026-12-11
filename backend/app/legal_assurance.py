"""Deterministic legal-source classification and cautious comparison helpers.

This module ranks source families for review workflows; it does not decide
legality or resolve conflicts without a complete legal analysis.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from datetime import date
from typing import Any

from .config import settings
from .evidence_text import build_legal_evidence_text, normalize_evidence_text, unsupported_day_ordinals
from .legal_corpus import is_verified_stored_normative_version

# This is a review order, not a universal rule for resolving every conflict.
_SOURCE_CLASS = {
    "ADMIN_GUIDANCE": (25, "Information administrative officielle — non normative"),
    "PROFESSIONAL_GUIDANCE": (20, "Ressource professionnelle ou syndicale — non normative"),
    "CONSTITUTIONAL": (100, "Norme constitutionnelle"),
    "EUROPEAN_TREATY": (95, "Droit de l'Union / convention internationale"),
    "LAW": (80, "Loi / ordonnance ratifiée selon son régime"),
    "CODE": (80, "Disposition codifiée (valeur à déterminer selon le texte)"),
    "ORDONNANCE": (78, "Ordonnance (régime à vérifier)"),
    "DECREE": (65, "Décret"),
    "ORDER": (60, "Arrêté"),
    "ADMIN_CASELAW": (55, "Jurisprudence administrative"),
    "CIRCULAR": (30, "Circulaire / instruction"),
    "LOCAL_DELIBERATION": (20, "Délibération locale"),
    "LOCAL_REGULATION": (15, "Règlement / document local"),
    "LOCAL_PROTOCOL": (10, "Protocole / accord local"),
    "OTHER": (0, "Nature juridique à qualifier"),
}


_VERSIONED_RULE_SOURCE_TYPES = {"LEGIFRANCE_API", "LEGIFRANCE_LODA"}
_VERSIONED_RULE_KINDS = {
    "CONSTITUTIONAL", "EUROPEAN_TREATY", "LAW", "CODE",
    "ORDONNANCE", "DECREE", "ORDER",
}


def _source_iso_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def assess_temporal_applicability(source: dict[str, Any]) -> dict[str, Any]:
    """Assess dated PISTE versions without confusing retrieval with legal applicability.

    A version is date-qualified only by an explicit bounded interval or by the
    connector's exact DATE_VERSION round-trip (requested date + matching text ID).
    Missing dates and a bare retrieval status remain unproven.
    """
    source_type = str(source.get("source_type") or "").upper()
    kind = str(source.get("document_kind") or ("CODE" if source_type == "LEGIFRANCE_API" else "")).upper()
    if source_type not in _VERSIONED_RULE_SOURCE_TYPES or kind not in _VERSIONED_RULE_KINDS:
        return {"required": False, "applicable": None, "reason": None}

    raw_payload = source.get("raw_version_payload")
    if not isinstance(raw_payload, dict):
        raw_payload = {}
    temporal_status = str(source.get("temporal_status") or source.get("validation_status") or "").upper()
    has_dated_version_evidence = (
        temporal_status == "VERSION_RETRIEVED_AT_REQUESTED_DATE"
        or bool(source.get("requested_effective_date") or source.get("effective_date_requested"))
        or source.get("version_endpoint") in {"START", "END"}
        or bool(raw_payload)
    )
    if not has_dated_version_evidence:
        # Legacy verified records without dated-version metadata keep their
        # existing validation path; this guard targets explicit dated retrieval.
        return {"required": False, "applicable": None, "reason": None}

    requested = (
        _source_iso_date(source.get("requested_effective_date"))
        or _source_iso_date(source.get("effective_date_requested"))
        or _source_iso_date(raw_payload.get("requested_date"))
    )
    valid_from = _source_iso_date(source.get("valid_from") or source.get("effective_from"))
    valid_to = _source_iso_date(source.get("valid_to") or source.get("effective_to"))

    if requested is None:
        return {
            "required": True, "applicable": False,
            "reason": "Date de référence absente : la version du texte ne peut pas être rattachée à la période examinée.",
        }

    independently_verified_status = (
        temporal_status in {
            "IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE",
            "VERIFIED_APPLICABLE",
        }
        or source.get("applicability_verified_for_date") is True
        or source.get("version_status") == "IN_FORCE"
    )
    if valid_from is not None and valid_to is not None:
        if not (valid_from <= requested <= valid_to):
            return {
                "required": True, "applicable": False,
                "reason": "La date de référence est extérieure à l'intervalle de validité renseigné.",
                "requested_date": requested.isoformat(),
            }
        if independently_verified_status:
            return {
                "required": True, "applicable": True,
                "reason": "La période de validité officielle couvre la date de référence et le statut d'entrée en vigueur est vérifié indépendamment de la seule sélection de version.",
                "requested_date": requested.isoformat(),
            }

    # DATE_VERSION plus an identical consulted identifier proves only which
    # version PISTE returned. It does not independently establish legal effect,
    # transitional provisions, territorial/personal scope or applicability.
    if independently_verified_status:
        return {
            "required": True, "applicable": True,
            "reason": "Le statut d'entrée en vigueur à la date de référence a été vérifié indépendamment de la seule récupération de version.",
            "requested_date": requested.isoformat(),
        }

    return {
        "required": True, "applicable": False,
        "reason": "La version a été retrouvée, mais la sélection DATE_VERSION et la concordance de l'identifiant ne prouvent pas à elles seules son entrée en vigueur ni son applicabilité. Le statut juridique et les éventuelles dispositions transitoires ou de champ d'application restent à vérifier.",
        "requested_date": requested.isoformat(),
    }


def classify_legal_source(source: dict[str, Any]) -> dict[str, Any]:
    kind = str(source.get("document_kind") or source.get("source_type") or "OTHER").upper()
    source_type = str(source.get("source_type") or "").upper()
    if source_type == "SERVICE_PUBLIC_PART" or kind == "ADMIN_GUIDANCE":
        kind = "ADMIN_GUIDANCE"
    elif source_type == "INSTITUTIONAL_GUIDANCE":
        # This source_type is reserved for non-normative professional,
        # institutional and union material; document_kind must not promote it.
        kind = "PROFESSIONAL_GUIDANCE"
    elif kind == "CGFP_SNAPSHOT":
        kind = "CODE"
    elif kind in {"LEGIFRANCE_CETAT_SEARCH", "LEGIFRANCE_CETAT_FULL_TEXT"}:
        kind = "ADMIN_CASELAW"
    elif kind == "DILA_CIRCULAIRES":
        kind = "CIRCULAR"
    elif kind == "LEGIFRANCE_API":
        kind = str(source.get("document_kind") or "CODE").upper()
    elif kind.startswith("LEGIFRANCE_"):
        kind = str(source.get("document_kind") or "OTHER").upper()
    # Normalize French API vocabulary to the canonical families used for
    # source ranking; authority and review priority must tell the same story.
    kind = {"DECRET": "DECREE", "ARRETE": "ORDER", "LOI": "LAW"}.get(kind, kind)
    if kind in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}:
        doc_type = str(source.get("local_document_type") or "").upper()
        if "DELIB" in doc_type:
            kind = "LOCAL_DELIBERATION"
        elif "PROTOCOLE" in doc_type or "ACCORD" in doc_type:
            kind = "LOCAL_PROTOCOL"
        else:
            kind = "LOCAL_REGULATION"
    rank, label = _SOURCE_CLASS.get(kind, _SOURCE_CLASS["OTHER"])
    raw_metadata = source.get("raw_metadata")
    if isinstance(raw_metadata, str):
        try:
            import json
            raw_metadata = json.loads(raw_metadata)
        except (TypeError, ValueError):
            raw_metadata = {}
    if not isinstance(raw_metadata, dict):
        raw_metadata = {}
    publisher = str(source.get("publisher") or raw_metadata.get("source_name") or "").strip()[:240] or None
    publisher_type = str(source.get("publisher_type") or raw_metadata.get("publisher_type") or "").upper() or None
    # Authority is derived from the normalized document family and trusted
    # connector provenance. Raw source metadata is descriptive only: it must
    # never promote guidance or an unknown document to binding law.
    authority_level = {
        "ADMIN_GUIDANCE": "OFFICIAL_ADMIN_GUIDANCE",
        "PROFESSIONAL_GUIDANCE": "PROFESSIONAL_GUIDANCE",
        "ADMIN_CASELAW": "JURISPRUDENCE",
        "CIRCULAR": "OFFICIAL_INTERPRETIVE",
        "CONSTITUTIONAL": "PRIMARY_LEGAL",
        "EUROPEAN_TREATY": "PRIMARY_LEGAL",
        "LAW": "PRIMARY_LEGAL",
        "CODE": "PRIMARY_LEGAL",
        "ORDONNANCE": "PRIMARY_LEGAL",
        "DECREE": "PRIMARY_LEGAL",
        "ORDER": "PRIMARY_LEGAL",
        "LOCAL_DELIBERATION": "LOCAL_NORMATIVE",
        "LOCAL_REGULATION": "LOCAL_NORMATIVE",
        "LOCAL_PROTOCOL": "LOCAL_NORMATIVE",
    }.get(kind, "UNCLASSIFIED")
    if publisher_type is None:
        source_key = str(raw_metadata.get("source_id") or "").casefold()
        if any(name in source_key for name in ("cfdt", "cgt", "fo-", "cftc", "unsa", "solidaires")):
            publisher_type = "TRADE_UNION"
        elif kind == "ADMIN_GUIDANCE" or authority_level == "OFFICIAL_ADMIN_GUIDANCE":
            publisher_type = "PUBLIC_ADMINISTRATION"
        elif (
            kind == "PROFESSIONAL_GUIDANCE"
            and (
                source_key in {"dgafp", "dgcl"}
                or "direction générale de l'administration et de la fonction publique" in (publisher or "").casefold()
            )
        ):
            publisher_type = "PUBLIC_ADMINISTRATION"
        elif kind == "PROFESSIONAL_GUIDANCE":
            publisher_type = "PROFESSIONAL_BODY"
    # Source provenance is stronger than an untrusted or stale raw metadata
    # authority label: guidance corpora must never be promoted to primary law.
    if source_type == "SERVICE_PUBLIC_PART":
        authority_level = "OFFICIAL_ADMIN_GUIDANCE"
    elif source_type == "INSTITUTIONAL_GUIDANCE":
        authority_level = (
            "OFFICIAL_ADMIN_GUIDANCE"
            if publisher_type == "PUBLIC_ADMINISTRATION"
            else "PROFESSIONAL_GUIDANCE"
        )
    elif source_type in {"LEGIFRANCE_CETAT_SEARCH", "LEGIFRANCE_CETAT_FULL_TEXT"}:
        # A court decision remains jurisprudence even if imported metadata
        # carries a stale or contradictory PRIMARY_LEGAL label.
        authority_level = "JURISPRUDENCE"
    elif source_type == "DILA_CIRCULAIRES":
        authority_level = "OFFICIAL_INTERPRETIVE"
    elif source_type in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}:
        authority_level = (
            "LOCAL_NORMATIVE"
            if kind in {"LOCAL_DELIBERATION", "LOCAL_REGULATION", "LOCAL_PROTOCOL"}
            else "UNCLASSIFIED"
        )
    elif source_type in {"LEGIFRANCE_API", "LEGIFRANCE_LODA"}:
        authority_level = (
            "PRIMARY_LEGAL"
            if kind in {
                "CONSTITUTIONAL", "EUROPEAN_TREATY", "LAW", "CODE",
                "ORDONNANCE", "DECREE", "ORDER",
            }
            else "UNCLASSIFIED"
        )
    if publisher_type == "TRADE_UNION":
        label = "Doctrine syndicale — non normative"
    elif authority_level == "OFFICIAL_ADMIN_GUIDANCE":
        label = "Information administrative officielle — non normative"
    elif kind == "PROFESSIONAL_GUIDANCE":
        label = "Ressource institutionnelle ou professionnelle — non normative"
    non_normative = kind in {"ADMIN_GUIDANCE", "PROFESSIONAL_GUIDANCE"}
    status = str(source.get("temporal_status") or source.get("validation_status") or "UNKNOWN")
    temporal_applicability = assess_temporal_applicability(source)
    usable_status = status in {
        "IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE", "DECISION_AVAILABLE_BY_REQUESTED_DATE",
        "VERSION_RETRIEVED_AT_REQUESTED_DATE",
        "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
        "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
        "VERIFIED_APPLICABLE",
    }
    usable = usable_status and (
        temporal_applicability.get("applicable") is True
        if temporal_applicability.get("required") is True
        else True
    )
    # Missing validity dates no longer block current-law general information
    # when the caller explicitly marks the source eligible and no repeal is known.
    # This is deliberately distinct from a verified, date-specific conclusion.
    general_information_only = (
        status == "TEMPORAL_SCOPE_INCOMPLETE"
        and source.get("general_info_eligible") is True
        and source.get("version_status") not in {"REPEALED", "NOT_IN_FORCE"}
    )
    # A decision issued after the facts may help interpret the law, but it
    # cannot by itself establish which rule was applicable on the facts date.
    # Keep these two uses separate instead of exposing one ambiguous boolean.
    post_facts_decision = status == "DECISION_POSTERIOR_TO_FACTS" and kind == "ADMIN_CASELAW"
    temporal_limit = None
    if status == "VERSION_RETRIEVED_AT_REQUESTED_DATE":
        temporal_limit = temporal_applicability.get("reason")
    elif post_facts_decision:
        temporal_limit = (
            "Décision postérieure aux faits : utilisable comme éclairage interprétatif, "
            "mais pas comme preuve autonome de la règle applicable à la date des faits."
        )
    return {
        "source_family": kind,
        "source_family_label": label,
        "authority_level": authority_level,
        "authority_label": {
            "PRIMARY_LEGAL": "Texte juridique primaire",
            "JURISPRUDENCE": "Jurisprudence administrative",
            "OFFICIAL_ADMIN_GUIDANCE": "Information administrative officielle, non normative",
            "PROFESSIONAL_GUIDANCE": "Ressource professionnelle ou syndicale, non normative",
            "OFFICIAL_INTERPRETIVE": "Circulaire ou instruction administrative, portée à vérifier",
            "UNCLASSIFIED": "Nature et autorité de la source à qualifier",
            "LOCAL_NORMATIVE": "Acte ou accord local — portée et opposabilité à vérifier",
        }.get(authority_level, "Niveau d'autorité à qualifier"),
        "publisher": publisher,
        "publisher_type": publisher_type,
        "review_priority": rank,
        "temporal_or_validation_status": status,
        "normative": authority_level in {"PRIMARY_LEGAL", "LOCAL_NORMATIVE"},
        "claim_eligible": (
            not non_normative
            and authority_level != "UNCLASSIFIED"
            and source.get("claim_eligible", True) is not False
            and (
                temporal_applicability.get("required") is not True
                or temporal_applicability.get("applicable") is True
            )
        ),
        "reference_role": "NON_NORMATIVE_CONTEXT_ONLY" if non_normative else source.get("reference_role"),
        "usable_for_conclusion": usable and not post_facts_decision and not non_normative,
        "usable_for_general_information": general_information_only,
        "usable_for_interpretation": non_normative or ((usable or post_facts_decision) and kind == "ADMIN_CASELAW"),
        "usable_for_facts_date_conclusion": usable and not post_facts_decision and not non_normative,
        "temporal_limit": temporal_limit,
        "temporal_applicability": temporal_applicability,
        "limitation": "Classement indicatif pour organiser la vérification ; ne tranche ni la hiérarchie complète ni la légalité du document.",
    }


def assess_source_set(sources: list[dict[str, Any]]) -> dict[str, Any]:
    # Connector payloads are untrusted input: malformed records are ignored
    # rather than crashing the whole answer pipeline.
    valid_collection = isinstance(sources, (list, tuple))
    raw_sources = sources if valid_collection else []
    source_records = [source for source in raw_sources if isinstance(source, dict)]
    malformed_count = len(raw_sources) - len(source_records)
    invalid_collection = sources is not None and not valid_collection
    classified = [{**source, "legal_assurance": classify_legal_source(source)} for source in source_records]
    local = [s for s in classified if s["legal_assurance"]["source_family"].startswith("LOCAL_")]
    national = [s for s in classified if not s["legal_assurance"]["source_family"].startswith("LOCAL_")]
    warnings: list[str] = []
    if invalid_collection:
        warnings.append(
            "La collection de sources reçue n'a pas le format attendu ; "
            "la vérification documentaire est incomplète."
        )
    if malformed_count:
        warnings.append(
            f"{malformed_count} enregistrement(s) de source mal formé(s) ont été écartés ; "
            "la vérification documentaire est incomplète."
        )
    if local and national:
        warnings.append("Des sources nationales et locales sont présentes : comparer leur champ d'application, leur date d'effet et leur compatibilité. Leur coexistence ne prouve pas une contradiction.")
    if any(
        not s["legal_assurance"]["usable_for_conclusion"]
        and not s["legal_assurance"].get("usable_for_general_information")
        and not s["legal_assurance"]["usable_for_interpretation"]
        for s in classified
    ):
        warnings.append("Au moins une source a un statut temporel ou de validation incomplet : ne pas l'utiliser seule pour établir une règle applicable.")
    if any(s["legal_assurance"]["source_family"] in {"CIRCULAR", "ADMIN_CASELAW"} for s in classified):
        warnings.append("Les circulaires et décisions juridictionnelles exigent une analyse de leur portée, de leur contexte et de leur état jurisprudentiel ; le rang indicatif ne suffit pas.")
    return {
        "sources": classified,
        "comparison_required": bool(local and national),
        "warnings": warnings,
        "status": "A_COMPARER" if local and national else ("VERIFICATION_INCOMPLETE" if warnings else "SOURCES_A_EXAMINER"),
    }

_RERANK_STOPWORDS = {
    "avec", "dans", "pour", "sans", "sous", "entre", "chez", "elle", "elles",
    "vous", "nous", "cela", "cette", "ces", "leur", "leurs", "etre", "avoir",
    "fait", "faits", "faire", "agent", "agents", "fonction", "publique",
    "territoriale", "territorial", "publique", "question", "droit", "droits",
    "article", "articles", "code", "general", "generale", "quelle", "quels",
    "quelles", "comment", "pourquoi", "quand", "est", "sont", "peut", "doit",
    "doivent", "peuvent", "mon", "ma", "mes", "son", "sa", "ses", "un", "une",
    "des", "les", "aux", "du", "de", "la", "le", "et", "ou", "en", "au",
}


_RERANK_INVARIANT_WORDS = {
    "apres", "assez", "aussi", "bas", "bois", "bras", "cas", "corps",
    "cours", "dehors", "dessous", "dessus", "faux", "fois", "frais",
    "gros", "jus", "moins", "plus", "prix", "propos", "sens", "temps",
    "tous", "taux", "vers", "choix", "voix", "croix", "paix", "virus",
}


def _normalize_french_rerank_token(token: str) -> str:
    """Normalize common French plural inflections without stemming invariants."""
    if token in _RERANK_INVARIANT_WORDS:
        return token
    if token == "travaux":
        return "travail"
    if len(token) > 5 and token.endswith("eaux"):
        return token[:-1]
    if len(token) > 4 and token.endswith("aux"):
        return token[:-3] + "al"
    if len(token) > 4 and token.endswith("s"):
        return token[:-1]
    return token


def _rerank_terms(value: object) -> list[str]:
    folded = unicodedata.normalize("NFKD", str(value or "").casefold())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    tokens = re.findall(r"[a-z0-9]{3,}", folded)
    return [
        normalized
        for token in tokens
        if token not in _RERANK_STOPWORDS
        for normalized in [_normalize_french_rerank_token(token)]
        if normalized and normalized not in _RERANK_STOPWORDS
    ]


def _rerank_tokens(value: object) -> set[str]:
    return set(_rerank_terms(value))


def _rerank_phrases(terms: list[str]) -> set[tuple[str, ...]]:
    return set(zip(terms, terms[1:])) | set(zip(terms, terms[1:], terms[2:]))


def rerank_legal_evidence_sources(
    sources: list[dict[str, Any]],
    *,
    question: str,
    research_axes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Order already-admissible evidence by topical fit, then temporal and source quality.

    This is a deterministic ordering pass only: it never adds, removes, validates,
    or upgrades a source, and it does not treat the source-family review priority
    as a universal legal hierarchy.
    """
    if not isinstance(sources, (list, tuple)):
        return []
    records = [source for source in sources if isinstance(source, dict)]
    if len(records) < 2:
        return list(records)

    question_terms = _rerank_terms(question)
    question_tokens = set(question_terms)
    query_tokens = set(question_tokens)
    query_phrases = _rerank_phrases(question_terms)
    for axis in research_axes or []:
        if isinstance(axis, str):
            axis_terms = _rerank_terms(axis)
            query_tokens.update(axis_terms)
            query_phrases.update(_rerank_phrases(axis_terms))

    def score(source: dict[str, Any]) -> tuple[float, float, int, int, int, int]:
        title_terms = _rerank_terms(" ".join(str(source.get(key) or "") for key in (
            "title", "article", "article_id", "official_number",
        )))
        excerpt = " ".join(str(source.get(key) or "") for key in (
            "analysis_excerpt", "excerpt",
        ))
        if not excerpt.strip():
            excerpt = str(source.get("text") or source.get("full_text") or "")[:5000]
        excerpt_terms = _rerank_terms(excerpt[:12000])
        excerpt_tokens = set(excerpt_terms)
        title_match = len(set(title_terms) & query_tokens) / max(1, len(query_tokens))
        excerpt_match = len(excerpt_tokens & query_tokens) / max(1, len(query_tokens))
        question_match = len(excerpt_tokens & question_tokens) / max(1, len(question_tokens))
        topical_fit = (title_match * 2.0) + excerpt_match + (question_match * 0.5)
        phrase_match = 2 * len(query_phrases & _rerank_phrases(title_terms))
        phrase_match += len(query_phrases & _rerank_phrases(excerpt_terms))

        temporal = str(source.get("temporal_status") or "")
        if source.get("version_matches_facts_date") is True:
            temporal_score = 5
        elif temporal in {
            "IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE",
            "VERSION_RETRIEVED_AT_REQUESTED_DATE", "VERIFIED_APPLICABLE",
            "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
            "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
        }:
            temporal_score = 4
        elif temporal == "DECISION_POSTERIOR_TO_FACTS":
            temporal_score = 2
        elif source.get("general_info_eligible") is True:
            temporal_score = 1
        else:
            temporal_score = 0

        integrity = source.get("citation_integrity")
        integrity_score = 1 if isinstance(integrity, dict) and integrity.get("valid") is True else 0
        content_score = 1 if source.get("content_kind") == "FULL_TEXT" else 0
        assurance = source.get("legal_assurance")
        assurance = assurance if isinstance(assurance, dict) else {}
        # A small tie-breaker only; never let abstract source rank outrun topical fit.
        try:
            authority_score = min(100, max(0, int(assurance.get("review_priority") or 0)))
        except (TypeError, ValueError):
            authority_score = 0
        return (topical_fit, question_match, temporal_score, integrity_score + content_score,
                phrase_match, authority_score)

    indexed = list(enumerate(records))
    indexed.sort(key=lambda pair: score(pair[1]), reverse=True)
    return [source for _, source in indexed]


def _normalize_citation_reference(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


ARTICLE_NUMBER_PATTERN = r"\d+[A-Z]*(?:-\d+[A-Z]*)*"
_CODE_ARTICLE_PATTERN = rf"[LDR]\.?\s*{ARTICLE_NUMBER_PATTERN}"
_ARTICLE_CITATION_RE = re.compile(
    rf"\b(?:articles?|art\.?)\s+({_CODE_ARTICLE_PATTERN}|{ARTICLE_NUMBER_PATTERN})\b",
    re.IGNORECASE,
)
CODE_ARTICLE_CITATION_RE = re.compile(
    rf"\b({_CODE_ARTICLE_PATTERN})\b", re.IGNORECASE
)
_ARTICLE_IN_SOURCE_RE = re.compile(
    rf"\b(?:articles?|art\.?)\s*({_CODE_ARTICLE_PATTERN}|{ARTICLE_NUMBER_PATTERN})\b",
    re.IGNORECASE,
)
_AUTHORITY_CITATION_RE = re.compile(
    r"\b(?:décret|decret|loi|arrêté|arrete|ordonnance|circulaire)\s+"
    r"(?:n[°o]\s*)?((?:19|20)\d{2}[-/]\d+[A-Za-z0-9./-]*|\d{2,3}[-/]\d+[A-Za-z0-9./-]*)",
    re.IGNORECASE,
)
_CASE_CITATION_RE = re.compile(
    r"\b(?:CE|CAA|TA|Conseil\s+d['’]État|Cour\s+administrative\s+d['’]appel|"
    r"Tribunal\s+administratif)\b[^;\n]{0,180}?\b(?:n[°o]\s*|numéro\s+)"
    r"([A-Z0-9][A-Z0-9./-]{3,})",
    re.IGNORECASE,
)
_OFFICIAL_ID_RE = re.compile(r"\b(?:CETATEXT|LEGIARTI|LEGITEXT)\d{12}\b", re.IGNORECASE)
_SOURCE_ID_CITATION_RE = re.compile(r"\[source:([A-Za-z0-9:_-]{6,128})\]", re.IGNORECASE)
_NUMERIC_FACT_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|jours?|mois|ans?|heures?|minutes?|euros?|€)(?!\w)", re.IGNORECASE)
_DATE_FACT_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}(?:er)?\s+(?:janvier|f[eé]vrier|mars|avril|mai|juin|juillet|a[oô]ut|septembre|octobre|novembre|d[eé]cembre)\s+\d{4})\b", re.IGNORECASE)

_FRENCH_MONTHS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}


def _parse_legal_date(value: object) -> date | None:
    """Parse unambiguous ISO or French day-first dates for endpoint comparison."""
    candidate = str(value or "").strip()
    if not candidate:
        return None
    try:
        return date.fromisoformat(candidate)
    except ValueError:
        pass
    numeric = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", candidate)
    if numeric:
        day, month, year = (int(part) for part in numeric.groups())
        try:
            return date(year, month, day)
        except ValueError:
            return None
    french = re.fullmatch(
        r"(\d{1,2})(?:er)?\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})",
        candidate,
        re.IGNORECASE,
    )
    if french:
        day = int(french.group(1))
        month = _FRENCH_MONTHS.get(french.group(2).casefold())
        year = int(french.group(3))
        if month is not None:
            try:
                return date(year, month, day)
            except ValueError:
                return None
    return None


def _same_legal_date(value: object, expected: object) -> bool:
    actual_date = _parse_legal_date(value)
    expected_date = _parse_legal_date(expected)
    return actual_date is not None and expected_date is not None and actual_date == expected_date
_WHOLE_PERIOD_ASSERTION_RE = re.compile(
    r"\b(?:sur|pendant|durant|pour|au cours de)\s+"
    r"(?:toute\s+)?(?:(?:la|l['’])\s*)?(?:période|année)\b|"
    r"\b(?:sur|pendant|durant|pour)\s+l['’]ensemble\s+de\s+la\s+(?:période|année)\b|"
    r"\bdu\s+\d{4}-\d{2}-\d{2}\s+au\s+\d{4}-\d{2}-\d{2}\b",
    re.IGNORECASE,
)
_EVIDENCE_STOPWORDS = {
    "article", "code", "general", "fonction", "publique", "territoriale", "territorial",
    "agent", "agents", "doit", "doivent", "peut", "peuvent", "est", "sont", "etre",
    "avoir", "dans", "pour", "avec", "selon", "une", "des", "les", "du", "de", "la",
    "le", "aux", "au", "sur", "par", "sous", "qui", "que", "dont", "ainsi", "toute",
    "toutes", "tous", "leur", "leurs", "ses", "son", "sa", "cette", "celui", "celle",
    "ceux", "notamment", "relatif", "relative", "relatifs", "relatives", "faits",
    "situation", "regard", "exposee", "expose", "numero",
}
_LEGAL_CLAIM_RE = re.compile(
    r"\b(?:doit|doivent|peut|peuvent|ne peut pas|obligation|interdit|délai|droit|"
    r"prévoit|impose|autorise|permet|applicable|illégal|licite|est tenu|sont tenus|jurisprudence|juridiction|conformément|en vertu|"
    r"ouvre droit|est soumis|s'applique|s’applique)\b",
    re.IGNORECASE,
)


def validate_answer_citations(
    answer: str,
    sources: list[dict[str, Any]],
    *,
    require_explicit_citation: bool = True,
) -> dict[str, Any]:
    """Validate every machine-detectable legal reference against model input sources.

    This is a fail-closed citation check, not a legal opinion or proof that the
    source itself is authentic/current. Only source records marked citation-valid
    are admitted to the reference registry.
    """
    allowed_articles: set[str] = set()
    allowed_authorities: set[str] = set()
    allowed_case_numbers: set[str] = set()
    allowed_ids: set[str] = set()
    source_records = sources if isinstance(sources, (list, tuple)) else []

    for source in source_records:
        if not isinstance(source, dict):
            continue
        integrity = source.get("citation_integrity")
        if not isinstance(integrity, dict) or integrity.get("valid") is not True:
            continue
        article = source.get("article")
        if article:
            allowed_articles.add(_normalize_citation_reference(article))
        official_number = source.get("official_number")
        if official_number:
            allowed_authorities.add(_normalize_citation_reference(official_number))
        case_number = source.get("case_number")
        if case_number:
            allowed_case_numbers.add(_normalize_citation_reference(case_number))
        source_id = source.get("source_id")
        if source_id:
            allowed_ids.add(_normalize_citation_reference(source_id))

        source_text = " ".join(
            str(source.get(key) or "")
            for key in ("title", "article", "official_number", "case_number", "official_source_id", "source_version_id", "excerpt", "text")
        )
        for match in _ARTICLE_IN_SOURCE_RE.finditer(source_text):
            allowed_articles.add(_normalize_citation_reference(match.group(1)))
        for match in _AUTHORITY_CITATION_RE.finditer(source_text):
            allowed_authorities.add(_normalize_citation_reference(match.group(1)))
        for match in _CASE_CITATION_RE.finditer(source_text):
            allowed_case_numbers.add(_normalize_citation_reference(match.group(1)))
        for match in _OFFICIAL_ID_RE.finditer(source_text):
            allowed_ids.add(_normalize_citation_reference(match.group(0)))

    detected: list[tuple[str, str]] = []
    for match in _ARTICLE_CITATION_RE.finditer(answer or ""):
        detected.append(("article", match.group(1)))
    for match in CODE_ARTICLE_CITATION_RE.finditer(answer or ""):
        detected.append(("article", match.group(1)))
    for match in _AUTHORITY_CITATION_RE.finditer(answer or ""):
        detected.append(("authority", match.group(1)))
    for match in _CASE_CITATION_RE.finditer(answer or ""):
        detected.append(("case", match.group(1)))
    for match in _OFFICIAL_ID_RE.finditer(answer or ""):
        detected.append(("id", match.group(0)))
    for match in _SOURCE_ID_CITATION_RE.finditer(answer or ""):
        detected.append(("id", match.group(1)))

    invalid: list[str] = []
    for kind, value in detected:
        normalized = _normalize_citation_reference(value)
        allowed = (
            allowed_articles if kind == "article" else
            allowed_authorities if kind == "authority" else
            allowed_case_numbers if kind == "case" else allowed_ids
        )
        if normalized not in allowed:
            invalid.append(f"{kind}:{value}")

    has_explicit_citation = bool(detected)
    if require_explicit_citation and not has_explicit_citation:
        invalid.append("missing_explicit_source_citation")

    # Every line that makes a legal/operative assertion must carry a reference
    # on that same line; a citation elsewhere in the answer cannot validate it.
    citation_patterns = (
        _ARTICLE_CITATION_RE, CODE_ARTICLE_CITATION_RE,
        _AUTHORITY_CITATION_RE, _CASE_CITATION_RE, _OFFICIAL_ID_RE,
        _SOURCE_ID_CITATION_RE,
    )
    for line_number, line in enumerate((answer or "").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _LEGAL_CLAIM_RE.search(stripped) and not any(
            pattern.search(stripped) for pattern in citation_patterns
        ):
            invalid.append(f"uncited_legal_claim_line:{line_number}")

    return {
        "valid": not invalid,
        "has_explicit_citation": has_explicit_citation,
        "detected_references": [f"{kind}:{value}" for kind, value in detected],
        "invalid_references": invalid,
        "registry_counts": {
            "articles": len(allowed_articles),
            "authorities": len(allowed_authorities),
            "case_numbers": len(allowed_case_numbers),
            "official_ids": len(allowed_ids),
        },
        "verification_scope": "EXACT_REFERENCE_MATCH_AGAINST_INJECTED_VALID_SOURCES_ONLY",
    }



def _normalized_evidence_text(value: Any) -> str:
    return normalize_evidence_text(value)


def _versioned_excerpt_matches_full_text(full_text: str, excerpt: Any) -> bool:
    """Require every retrieved passage fragment to occur in the hash-verified version."""
    if not isinstance(full_text, str) or not full_text.strip():
        return False
    if not isinstance(excerpt, str) or not excerpt.strip():
        return False
    normalized_full = normalize_evidence_text(full_text)
    fragments = [
        normalize_evidence_text(fragment)
        for fragment in re.split(r"\n\s*\n", excerpt)
        if isinstance(fragment, str) and fragment.strip()
    ]
    return bool(fragments) and all(fragment in normalized_full for fragment in fragments)


def _evidence_tokens(value: Any) -> set[str]:
    decomposed = unicodedata.normalize("NFKD", str(value or "").casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    tokens = set(re.findall(r"[a-z]{4,}", plain))
    return tokens - _EVIDENCE_STOPWORDS


# --- Observabilité de l'admission documentaire (étape 0) ------------------------------
# Aucune décision n'en dépend : ces constantes et fonctions ne servent qu'à compter et à
# classer. Un code est une constante [a-z_]+ ; jamais de titre, d'extrait, de question ni
# de libellé d'axe.
#   GARDE              contrôle substantiel attendu (périmètre, nature de la source, chiffre
#                      ou date non étayé) : le rejet est le comportement voulu.
#   PREUVE_INCOMPLETE  métadonnée ou preuve absente : perte potentielle à examiner.
#   DEFAUT_MECANIQUE   défaut de forme (enregistrement ou sortie du modèle) : perte
#                      potentielle à examiner.
# La classe est un tri pour la revue humaine, pas un jugement juridique.
REJECTION_CLASS_BY_CODE: dict[str, str] = {
    # Admission d'une source (prepare_claim_sources), dans l'ordre des contrôles.
    "source_not_a_record": "DEFAUT_MECANIQUE",
    "source_id_missing": "DEFAUT_MECANIQUE",
    "citation_integrity_invalid": "PREUVE_INCOMPLETE",
    "version_hash_malformed": "PREUVE_INCOMPLETE",
    "version_full_text_missing": "PREUVE_INCOMPLETE",
    "version_hash_mismatch": "GARDE",
    "version_hash_flag_not_set": "PREUVE_INCOMPLETE",
    "version_excerpt_not_in_full_text": "GARDE",
    "version_binding_unverified": "PREUVE_INCOMPLETE",
    "normative_version_not_verified": "PREUVE_INCOMPLETE",
    "search_result_not_full_text": "GARDE",
    "snapshot_not_fallback_evidence": "GARDE",
    "metadata_only": "GARDE",
    "context_only_not_citable": "GARDE",
    "analysis_excluded": "GARDE",
    "analysis_eligibility_unconfirmed": "PREUVE_INCOMPLETE",
    "public_service_scope_missing": "PREUVE_INCOMPLETE",
    "public_service_scope_unconfirmed": "PREUVE_INCOMPLETE",
    "public_service_scope_excluded": "GARDE",
    "temporal_applicability_unproven": "PREUVE_INCOMPLETE",
    "decision_posterior_to_facts": "GARDE",
    "temporal_scope_incomplete": "PREUVE_INCOMPLETE",
    "temporal_status_not_eligible": "PREUVE_INCOMPLETE",
    "local_document_not_validated": "GARDE",
    "official_source_not_registered": "GARDE",
    "source_not_official": "GARDE",
    "evidence_text_too_short": "PREUVE_INCOMPLETE",
    # Validation des propositions (validate_claim_evidence).
    "not_an_object": "DEFAUT_MECANIQUE",
    "missing_or_unknown_research_axis": "DEFAUT_MECANIQUE",
    "invalid_text": "DEFAUT_MECANIQUE",
    "invalid_condition": "DEFAUT_MECANIQUE",
    "invalid_source_id": "DEFAUT_MECANIQUE",
    "invalid_quote": "DEFAUT_MECANIQUE",
    "source_missing_ineligible_or_ambiguous": "GARDE",
    "source_not_matched_to_research_axis": "PREUVE_INCOMPLETE",
    "quote_not_in_transmitted_excerpt": "GARDE",
    "quote_not_exactly_found_in_source": "DEFAUT_MECANIQUE",
    "quote_not_relevantly_aligned": "DEFAUT_MECANIQUE",
    "state_reference_scope_not_stated": "GARDE",
    "period_endpoint_not_date_scoped": "GARDE",
    "unsupported_whole_period_assertion": "GARDE",
    "unsupported_numeric_or_date_detail": "GARDE",
    "invalid_evidence_dependencies": "DEFAUT_MECANIQUE",
    "missing_or_incompatible_evidence_dependency": "DEFAUT_MECANIQUE",
    "missing_explicit_source_citation": "GARDE",
    "structured_claims_missing_or_invalid": "DEFAUT_MECANIQUE",
    "invalid_uncovered_research_axes": "DEFAUT_MECANIQUE",
    "unknown_or_invalid_uncovered_research_axis": "DEFAUT_MECANIQUE",
    "duplicate_uncovered_research_axis": "DEFAUT_MECANIQUE",
    "research_axis_marked_both_covered_and_uncovered": "DEFAUT_MECANIQUE",
    "claims_beyond_limit_ignored": "GARDE",
}
POTENTIAL_LOSS_CLASSES = frozenset({"PREUVE_INCOMPLETE", "DEFAUT_MECANIQUE"})
_SCOPE_UNCONFIRMED = frozenset({
    "SCOPE_TO_VERIFY", "GENERAL_PUBLIC_SERVICE",
    "OUT_OF_SCOPE_OR_UNCONFIRMED", "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE",
})


def classify_rejection(code: str) -> str:
    """Classe d'un code ; un code absent du tableau reste visible (INCONNU)."""
    return REJECTION_CLASS_BY_CODE.get(code, "INCONNU")


def rejection_code(raw: Any) -> str | None:
    """Code machine d'un motif ``claim_N:code`` ou ``code[:suffixe]``.

    Le suffixe d'un motif global peut contenir un libellé d'axe : il n'est jamais renvoyé.
    """
    prefix, _, suffix = str(raw).partition(":")
    code = suffix if re.fullmatch(r"claim_\d+", prefix) else prefix
    return code if re.fullmatch(r"[a-z_]+", code) else None


def summarize_rejection_codes(counts: Any) -> dict[str, Any]:
    """Agrège des compteurs {code: n} par classe ; ne lit que des codes et des entiers."""
    by_class: Counter = Counter()
    for code, number in dict(counts or {}).items():
        if isinstance(code, str) and type(number) is int and number > 0:
            by_class[classify_rejection(code)] += number
    return {
        "by_class": dict(sorted(by_class.items())),
        "potential_loss": sum(n for cls, n in by_class.items() if cls in POTENTIAL_LOSS_CLASSES),
    }


def _has_relevance_signal(source: dict[str, Any]) -> bool:
    """Signal de pertinence déjà calculé en amont ; n'influence aucune décision."""
    matches = source.get("research_axis_matches")
    return source.get("research_axis_relevant") is True or (
        isinstance(matches, (list, tuple, set)) and bool(matches)
    )


def _version_binding_failure(source: dict[str, Any], integrity: dict[str, Any]) -> str:
    """Premier contrôle de version en échec, dans l'ordre de prepare_claim_sources."""
    stored_hash = source.get("text_sha256")
    full_text = source.get("full_text")
    if not isinstance(stored_hash, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", stored_hash):
        return "version_hash_malformed"
    if not isinstance(full_text, str) or not full_text:
        return "version_full_text_missing"
    if hashlib.sha256(full_text.encode("utf-8")).hexdigest() != stored_hash.casefold():
        return "version_hash_mismatch"
    if integrity.get("text_hash_verified") is not True:
        return "version_hash_flag_not_set"
    if not _versioned_excerpt_matches_full_text(
        full_text, source.get("excerpt") or source.get("analysis_excerpt")
    ):
        return "version_excerpt_not_in_full_text"
    return "version_binding_unverified"


def _admission_summary(trace: dict[str, Any]) -> dict[str, Any]:
    rejections = dict(sorted(trace.get("rejections", {}).items()))
    relevant = dict(sorted(trace.get("relevant_rejections", {}).items()))
    return {
        "offered": int(trace.get("offered", 0)),
        "eligible": int(trace.get("eligible", 0)),
        "rejections": rejections,
        "by_class": summarize_rejection_codes(rejections)["by_class"],
        "relevant_rejections": relevant,
        "relevant_potential_loss": sum(relevant.values()),
    }


def prepare_claim_sources(source_records, public_service: str, trace: dict[str, Any] | None = None):
    """Apply the same admissibility checks for generation and claim validation.

    ``trace`` est facultatif et purement observationnel : lorsqu'il est fourni, il reçoit
    ``offered``, ``eligible``, ``rejections`` et ``relevant_rejections`` (codes de
    REJECTION_CLASS_BY_CODE). Chaque source offerte est comptée exactement une fois :
    offered == eligible + somme(rejections). Il ne modifie aucune décision.
    """
    if trace is not None:
        trace.update(offered=0, eligible=0, rejections=Counter(), relevant_rejections=Counter())

    def reject(code: str, source: Any = None) -> None:
        if trace is None:
            return
        trace["rejections"][code] += 1
        if (
            REJECTION_CLASS_BY_CODE.get(code) in POTENTIAL_LOSS_CLASSES
            and isinstance(source, dict) and _has_relevance_signal(source)
        ):
            trace["relevant_rejections"][code] += 1

    selected_versant = str(public_service or "FPT").upper()
    if selected_versant not in {"FPT", "FPE", "FPH"}:
        selected_versant = "FPT"
    eligible_statuses = {
        "IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE",
        "DECISION_AVAILABLE_BY_REQUESTED_DATE",
        "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
        "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
        "VERIFIED_APPLICABLE",
    }
    eligible_by_id: dict[str, list[dict[str, Any]]] = {}
    temporal_reservations: list[dict[str, str]] = []
    for source in source_records:
        if trace is not None:
            trace["offered"] += 1
        if not isinstance(source, dict):
            reject("source_not_a_record")
            continue
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not source_id:
            reject("source_id_missing", source)
            continue
        source_type = str(source.get("source_type") or "")
        integrity = source.get("citation_integrity")
        temporal_status = source.get("temporal_status")
        if not isinstance(integrity, dict) or integrity.get("valid") is not True:
            reject("citation_integrity_invalid", source)
            continue
        # Versioned corpus evidence must independently match its stored full-text
        # digest at the claim-validation boundary. A caller-provided "valid" flag
        # alone must never authorize a quote from a different or stale version.
        if source.get("version_id") is not None:
            stored_hash = source.get("text_sha256")
            full_text = source.get("full_text")
            if (
                not isinstance(stored_hash, str)
                or not re.fullmatch(r"[0-9a-fA-F]{64}", stored_hash)
                or not isinstance(full_text, str)
                or not full_text
                or hashlib.sha256(full_text.encode("utf-8")).hexdigest() != stored_hash.casefold()
                or integrity.get("text_hash_verified") is not True
                or not _versioned_excerpt_matches_full_text(
                    full_text, source.get("excerpt") or source.get("analysis_excerpt")
                )
            ):
                if trace is not None:
                    reject(_version_binding_failure(source, integrity), source)
                continue
        snapshot_fallback_evidence = (
            source_type == "CGFP_SNAPSHOT"
            and source.get("reference_role") == "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
            and bool(source.get("snapshot_modified_at"))
            and source.get("general_info_eligible") is True
            and (
                source.get("source_status") == "SNAPSHOT_NOT_LIVE_VERIFIED"
                or (
                    source.get("source_status") == "IMPORTED_UNVERIFIED"
                    and source.get("snapshot_verification_status") == "SNAPSHOT_NOT_LIVE_VERIFIED"
                )
            )
        )
        if source_type == "LEGIFRANCE_LEGI" and not is_verified_stored_normative_version(source):
            reject("normative_version_not_verified", source)
            continue
        if source_type == "LEGIFRANCE_CETAT_SEARCH":
            reject("search_result_not_full_text", source)
            continue
        if source_type == "CGFP_SNAPSHOT" and not snapshot_fallback_evidence:
            reject("snapshot_not_fallback_evidence", source)
            continue
        if source.get("content_kind") == "METADATA":
            reject("metadata_only", source)
            continue
        if source.get("reference_role") in {
            "BASELINE_CONTEXT_ONLY", "INTERPRETIVE_CONTEXT_ONLY",
            "GENERAL_PUBLIC_SERVICE_CONTEXT_ONLY",
        } or source.get("reference_role") == "NON_NORMATIVE_CONTEXT_ONLY" or source.get("claim_eligible") is False:
            reject("context_only_not_citable", source)
            continue
        source_scope = str(source.get("public_service_scope") or "").upper()
        is_local_document = source_type in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}
        allowed_scopes = {selected_versant, "COMMON_PUBLIC_SERVICE"}
        if selected_versant == "FPT":
            allowed_scopes.add("FPT_REFERENCE")
        # National legal evidence must carry an explicit, previously qualified
        # public-service scope. A missing scope is not proof of cross-branch
        # applicability. Tenant-scoped local documents are the narrow exception:
        # their employer and validation workflow establish the FPT context.
        missing_national_scope = not is_local_document and source_scope not in allowed_scopes
        if (
            (not is_local_document and not snapshot_fallback_evidence and source.get("analysis_eligible") is not True)
            or source.get("analysis_eligible") is False
            or missing_national_scope
            or source_scope in {
                "SCOPE_TO_VERIFY", "GENERAL_PUBLIC_SERVICE",
                "OUT_OF_SCOPE_OR_UNCONFIRMED", "OUT_OF_SCOPE_EUROPEAN_LAW",
                "MIXED_OR_CONFLICTING_PUBLIC_SERVICE_SCOPE",
            }
            or (source_scope in {"FPT", "FPE", "FPH"} and source_scope != selected_versant)
            or (source_scope == "FPT_REFERENCE" and selected_versant != "FPT")
        ):
            if source.get("analysis_eligible") is False:
                scope_code = "analysis_excluded"
            elif (
                source.get("analysis_eligible") is not True
                and not is_local_document and not snapshot_fallback_evidence
            ):
                scope_code = "analysis_eligibility_unconfirmed"
            elif not source_scope:
                scope_code = "public_service_scope_missing"
            elif source_scope in _SCOPE_UNCONFIRMED:
                scope_code = "public_service_scope_unconfirmed"
            else:
                scope_code = "public_service_scope_excluded"
            reject(scope_code, source)
            continue
        general_information_only = (
            temporal_status == "TEMPORAL_SCOPE_INCOMPLETE"
            and source.get("general_info_eligible") is True
        )
        temporal_applicability = assess_temporal_applicability(source)
        if (
            temporal_applicability.get("required") is True
            and temporal_applicability.get("applicable") is not True
        ):
            temporal_reservations.append({
                "source_title": str(source.get("title") or source_id)[:240],
                "reason": str(temporal_applicability.get("reason") or "Applicabilité temporelle non démontrée.")[:500],
            })
            reject("temporal_applicability_unproven", source)
            continue
        if (
            temporal_status not in eligible_statuses
            and not (
                temporal_status == "VERSION_RETRIEVED_AT_REQUESTED_DATE"
                and (
                    source.get("applicability_verified_for_date") is True
                    or source.get("version_status") == "IN_FORCE"
                )
            )
            and not general_information_only
            and not snapshot_fallback_evidence
        ):
            if temporal_status == "DECISION_POSTERIOR_TO_FACTS":
                reject("decision_posterior_to_facts", source)
            elif temporal_status == "TEMPORAL_SCOPE_INCOMPLETE":
                reject("temporal_scope_incomplete", source)
            else:
                reject("temporal_status_not_eligible", source)
            continue
        if (
            temporal_applicability.get("required") is True
            and temporal_applicability.get("applicable") is not True
        ):
            # Inatteignable : le même contrôle a déjà écarté la source plus haut.
            reject("temporal_applicability_unproven", source)
            continue
        if source_type in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}:
            if source.get("validation_status") not in {"VERIFIED_APPLICABLE", "VERIFIED_HISTORICAL"}:
                reject("local_document_not_validated", source)
                continue
        elif source_type == "OTHER_OFFICIAL":
            # Bulk administrative case-law XML is eligible only through the
            # exact registered, open-licensed and verified ingestion path.
            if not (
                source.get("source_key") == "JUSTICE_ADMIN_OPEN_DATA"
                and source.get("source_registry_status") == "VERIFIED"
                and source.get("source_status") == "OFFICIAL_XML_IMPORTED"
                and source.get("document_kind") == "ADMIN_CASELAW"
                and source.get("official_source") is True
            ):
                reject("official_source_not_registered", source)
                continue
        elif source_type not in {
            "LEGIFRANCE_API", "LEGIFRANCE_LODA", "LEGIFRANCE_CETAT_FULL_TEXT",
            "CGFP_SNAPSHOT",
        } and source.get("official_source") is not True:
            reject("source_not_official", source)
            continue
        evidence_text = build_legal_evidence_text(
            source.get("full_text") or source.get("text") or "",
            source.get("analysis_excerpt") or source.get("excerpt"),
        )
        normalized_evidence = _normalized_evidence_text(evidence_text)
        if len(normalized_evidence) < 20:
            reject("evidence_text_too_short", source)
            continue
        eligible_by_id.setdefault(source_id, []).append({
            "source": source,
            "normalized_evidence": normalized_evidence,
        })

    if trace is not None:
        trace["eligible"] = sum(len(entries) for entries in eligible_by_id.values())
    return eligible_by_id, temporal_reservations


MAX_GENERATED_CLAIMS = 12


def retain_claim_dependencies(claims: list[dict]) -> list[dict]:
    """Keep only conclusions whose earlier premises survived this stage."""
    retained = []
    confirmed_indices = set()
    for claim in claims:
        if set(claim.get("depends_on", ())) <= confirmed_indices:
            retained.append(claim)
            if "claim_index" in claim:
                confirmed_indices.add(claim["claim_index"])
    return retained


def _state_reference_claim_is_scoped(claim_text: str) -> bool:
    """A comparison text can describe the State framework, not ground territorial entitlements."""
    folded = unicodedata.normalize("NFKD", claim_text.casefold())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return bool(re.search(
        r"\b(?:fonction publique (?:de l |d )etat|agents? de l etat|fonctionnaires? de l etat|"
        r"cadre (?:de reference )?de l etat|regime (?:indemnitaire )?de l etat)\b", folded,
    )) and not re.search(
        r"\b(?:territoria\w*|intercommuna\w*|communa\w*|communes?|collectivites?|"
        r"mairies?|fpt|vous|votre|vos)\b", folded,
    )


def validate_claim_evidence(
    payload: Any, sources: list[dict[str, Any]], required_axes: list[str] | None = None,
    facts_period: dict[str, Any] | None = None, public_service: str = "FPT",
    *, transmitted_excerpts: dict[str, str] | None = None, allow_unassigned_axes: bool = False,
    allow_axis_mismatch_as_unassigned: bool = False, audit_sources: bool = False,
) -> dict[str, Any]:
    """Fail closed unless each generated legal claim quotes its own eligible source.

    This verifies exact quote provenance, source identity, date/scope eligibility and
    simple numeric/date consistency. It does not prove semantic entailment; human
    legal review remains necessary for the interpretation of each quoted passage.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("claims"), list):
        return {
            "valid": False, "claims": [],
            "invalid_claims": ["structured_claims_missing_or_invalid"],
            "verification_scope": "EXACT_QUOTE_SOURCE_DATE_SCOPE_NUMERIC_AND_LEXICAL_RELEVANCE_CHECKS",
        }

    required_axes = [
        axis for axis in (required_axes if isinstance(required_axes, (list, tuple)) else [])
        if isinstance(axis, str) and axis.strip()
    ]
    facts_period = facts_period if isinstance(facts_period, dict) else {}
    source_records = sources if isinstance(sources, (list, tuple)) else []
    raw_claims = payload["claims"]
    surplus_claims = max(0, len(raw_claims) - MAX_GENERATED_CLAIMS)
    # Positions are preserved (depends_on refers to them), so only the tail is
    # ignored: an over-long answer no longer discards its valid leading claims.
    raw_claims = raw_claims[:MAX_GENERATED_CLAIMS]

    admission_trace: dict[str, Any] | None = {} if audit_sources else None
    eligible_by_id, temporal_reservations = prepare_claim_sources(source_records, public_service, trace=admission_trace)
    offered_ids = Counter(
        source["source_id"] for source in source_records
        if isinstance(source, dict) and isinstance(source.get("source_id"), str)
    )
    source_binding_rejections = Counter()

    validated: list[dict[str, str]] = []
    invalid: list[str] = []
    for index, item in enumerate(raw_claims):
        if not isinstance(item, dict):
            invalid.append(f"claim_{index}:not_an_object")
            continue
        claim_text = item.get("text")
        source_id = item.get("source_id")
        quote = item.get("quote")
        axis = item.get("axis")
        unassigned = allow_unassigned_axes and axis in (None, "")
        if required_axes and not unassigned and (not isinstance(axis, str) or axis not in required_axes):
            invalid.append(f"claim_{index}:missing_or_unknown_research_axis")
            continue
        if not isinstance(claim_text, str) or not 12 <= len(claim_text.strip()) <= 1500 or "\n" in claim_text or "\r" in claim_text:
            invalid.append(f"claim_{index}:invalid_text")
            continue
        condition = item.get("condition")
        if condition is not None:
            if (
                not isinstance(condition, str)
                or not 6 <= len(condition.strip()) <= 350
                or "\n" in condition or "\r" in condition
                or not condition.strip()[0].isalnum()
                or condition.rstrip().endswith((".", "!", "?", ":", ",", ";"))
                or re.match(r"^si\s", condition.strip(), re.IGNORECASE)
            ):
                invalid.append(f"claim_{index}:invalid_condition")
                continue
            condition = " ".join(condition.split())
            claim_text = f"Si {condition}, {claim_text.strip()}"
            if len(claim_text) > 1500:
                invalid.append(f"claim_{index}:invalid_text")
                continue
        if not isinstance(source_id, str) or not 6 <= len(source_id) <= 128:
            invalid.append(f"claim_{index}:invalid_source_id")
            continue
        if not isinstance(quote, str) or not 20 <= len(quote.strip()) <= 1000:
            invalid.append(f"claim_{index}:invalid_quote")
            continue
        matching_sources = eligible_by_id.get(source_id, [])
        offered_count = offered_ids[source_id]
        if offered_count != 1 or len(matching_sources) != 1:
            source_binding_rejections[
                "unknown_id" if offered_count == 0 else
                "ambiguous_id" if offered_count > 1 else "ineligible_source"
            ] += 1
            invalid.append(f"claim_{index}:source_missing_ineligible_or_ambiguous")
            continue
        # In compound questions, a source must be deterministically associated
        # with the exact axis assigned to the claim. Absence of this field keeps
        # compatibility with standalone validator callers; the orchestrator
        # populates it for every source whenever mandatory axes exist.
        if required_axes and not unassigned:
            source_axis_matches = matching_sources[0]["source"].get("research_axis_matches")
            if isinstance(source_axis_matches, (list, tuple, set)) and axis not in source_axis_matches:
                if not allow_axis_mismatch_as_unassigned:
                    invalid.append(f"claim_{index}:source_not_matched_to_research_axis")
                    continue
                # A retrieval label cannot establish or refute the claim.
                # Preserve the question-level entailment check and withhold axis credit.
                unassigned = True
        normalized_quote = _normalized_evidence_text(quote)
        if transmitted_excerpts is not None and normalized_quote not in _normalized_evidence_text(
            transmitted_excerpts.get(source_id)
        ):
            invalid.append(f"claim_{index}:quote_not_in_transmitted_excerpt")
            continue
        normalized_evidence = matching_sources[0]["normalized_evidence"]
        if normalized_quote not in normalized_evidence:
            invalid.append(f"claim_{index}:quote_not_exactly_found_in_source")
            continue
        claim_tokens = _evidence_tokens(claim_text)
        quote_tokens = _evidence_tokens(normalized_quote)
        lexical_overlap = len(claim_tokens & quote_tokens) / max(1, len(claim_tokens))
        if len(claim_tokens) < 2 or lexical_overlap < 0.10:
            invalid.append(f"claim_{index}:quote_not_relevantly_aligned")
            continue
        # Dates and quantified rules are high-risk hallucination vectors. A
        # requested applicability date may come from the retrieval metadata,
        # rather than being repeated inside the quoted legal provision.
        source = matching_sources[0]["source"]
        if (settings.juris_answer_completeness_enabled and source.get("public_service_scope") == "FPT_REFERENCE"
                and not _state_reference_claim_is_scoped(claim_text)):
            invalid.append(f"claim_{index}:state_reference_scope_not_stated")
            continue
        quote_folded = normalized_quote.casefold()
        period = facts_period or {}
        period_start = period.get("period_start")
        period_end = period.get("period_end")
        if not period_end and period.get("ongoing"):
            period_end = period.get("reference_date_for_retrieval")
        is_multi_date_period = bool(period_start and period_end and period_start != period_end)
        endpoint = str(source.get("version_endpoint") or "").upper()
        endpoint_date = (
            period_start if endpoint == "START"
            else period_end if endpoint == "END"
            else period.get("facts_reference_date")
        )
        if is_multi_date_period and endpoint in {"START", "END"}:
            endpoint_is_stated = any(
                _same_legal_date(value, endpoint_date)
                for value in _DATE_FACT_RE.findall(claim_text)
            )
            if endpoint_date and not endpoint_is_stated:
                invalid.append(f"claim_{index}:period_endpoint_not_date_scoped")
                continue
            if _WHOLE_PERIOD_ASSERTION_RE.search(claim_text):
                invalid.append(f"claim_{index}:unsupported_whole_period_assertion")
                continue
        unsupported_numbers = [
            value for value in _NUMERIC_FACT_RE.findall(claim_text)
            if _normalized_evidence_text(value).casefold() not in quote_folded
        ]
        unsupported_dates = [
            value for value in _DATE_FACT_RE.findall(claim_text)
            if _normalized_evidence_text(value).casefold() not in quote_folded
            and not _same_legal_date(value, endpoint_date)
        ]
        if unsupported_numbers or unsupported_dates or unsupported_day_ordinals(claim_text, normalized_quote):
            invalid.append(f"claim_{index}:unsupported_numeric_or_date_detail")
            continue
        source_title = str(source.get("title") or source_id).strip()
        source_reference = source.get("article") or source.get("official_number") or source.get("case_number")
        if source_reference and str(source_reference).casefold() not in source_title.casefold():
            source_title = f"{source_title} — réf. {source_reference}"
        dependencies = item.get("depends_on", [])
        if not isinstance(dependencies, list) or len(dependencies) > 3 or any(
            type(position) is not int or not 0 <= position < index for position in dependencies
        ) or len(set(dependencies)) != len(dependencies):
            invalid.append(f"claim_{index}:invalid_evidence_dependencies")
            continue
        earlier = {claim["claim_index"]: claim for claim in validated}
        premises = [earlier[position] for position in dependencies if position in earlier]
        if dependencies and (
            len(premises) != len(dependencies)
            or all(premise["source_id"] == source_id for premise in premises)
            or any(premise.get("condition") not in (None, condition) for premise in premises)
        ):
            invalid.append(f"claim_{index}:missing_or_incompatible_evidence_dependency")
            continue
        validated.append({
            "claim_index": index,
            "text": " ".join(claim_text.split()),
            "source_id": source_id,
            "source_title": source_title[:300],
            "quote": " ".join(quote.split()),
            **({"condition": condition} if condition is not None else {}),
            **({"defense_role": item["defense_role"]}
               if isinstance(item.get("defense_role"), str) and item["defense_role"] in (
                   "MOYEN", "OBJECTION_POSSIBLE", "REPONSE_POSSIBLE",
               ) else {}),
            **({"axis": axis} if required_axes and not unassigned else {}),
            **({
                "depends_on": dependencies,
                "premise_source_ids": list(dict.fromkeys(
                    identifier for premise in premises
                    for identifier in (premise["source_id"], *premise.get("premise_source_ids", ()))
                    if identifier != source_id
                )),
            } if dependencies else {}),
        })

    uncovered_axes: list[str] = []
    axis_coverage: list[dict[str, Any]] = []
    if required_axes:
        # Distinguish retrieval coverage from legal proof. A query may have
        # returned documents that are out of scope, temporally uncertain,
        # metadata-only, or otherwise inadmissible; those are not evidence.
        for axis in required_axes:
            matched_sources = [
                source for source in source_records
                if isinstance(source, dict)
                and isinstance(source.get("research_axis_matches"), (list, tuple, set))
                and axis in source.get("research_axis_matches")
            ]
            admissible_source_ids = {
                entry["source"].get("source_id")
                for entries in eligible_by_id.values()
                for entry in entries
                if axis in (
                    entry["source"].get("research_axis_matches")
                    if isinstance(entry["source"].get("research_axis_matches"), (list, tuple, set))
                    else []
                )
            }
            supported_claims = sum(1 for claim in validated if claim.get("axis") == axis)
            matched_count = len(matched_sources)
            admissible_count = len(admissible_source_ids)
            if supported_claims:
                coverage_status = "CLAIM_SUPPORTED"
            elif admissible_count:
                coverage_status = "ADMISSIBLE_SOURCES_NO_VALIDATED_CLAIM"
            elif matched_count:
                coverage_status = "SOURCES_FOUND_BUT_NOT_ADMISSIBLE"
            else:
                coverage_status = "NO_RELEVANT_SOURCE_FOUND"
            axis_coverage.append({
                "axis": axis,
                "status": coverage_status,
                "matched_source_count": matched_count,
                "admissible_source_count": admissible_count,
                "supported_claim_count": supported_claims,
            })
        covered_axes = {claim.get("axis") for claim in validated}
        declared_uncovered = payload.get("uncovered_axes", [])
        if not isinstance(declared_uncovered, list):
            invalid.append("invalid_uncovered_research_axes")
            declared_uncovered = []
        else:
            normalized_uncovered: list[str] = []
            seen_uncovered: set[str] = set()
            for axis in declared_uncovered:
                if not isinstance(axis, str) or axis not in required_axes:
                    invalid.append("unknown_or_invalid_uncovered_research_axis")
                    continue
                if axis in seen_uncovered:
                    invalid.append("duplicate_uncovered_research_axis")
                    continue
                seen_uncovered.add(axis)
                normalized_uncovered.append(axis)
            declared_uncovered = normalized_uncovered
        overlap_axes = covered_axes & set(declared_uncovered)
        if overlap_axes:
            invalid.extend(
                f"research_axis_marked_both_covered_and_uncovered:{axis}"
                for axis in sorted(overlap_axes)
            )
        # Missing axes are a coverage limitation, not a reason to discard
        # independently validated claims from other axes. Compute coverage
        # from the claims that actually survived exact-source validation.
        # Preserve the question's axis order in the response: alphabetical
        # sorting makes missing topics appear in a different, confusing order.
        uncovered_axes = list(dict.fromkeys(
            axis for axis in required_axes if axis not in covered_axes
        ))

    if surplus_claims:
        invalid.append(f"claims_beyond_limit_ignored:{surplus_claims}")
    return {
        # Reject the whole answer only when no claim survives. Each accepted
        # claim has already passed its own source, quote, scope and date checks.
        "valid": bool(validated),
        "partial": bool(invalid or uncovered_axes),
        "claims": validated,
        "invalid_claims": invalid,
        "source_binding_rejections": dict(source_binding_rejections),
        "claim_count": len(validated),
        "uncovered_axes": uncovered_axes,
        "axis_coverage": axis_coverage,
        "temporal_reservations": temporal_reservations,
        **({"source_admission": _admission_summary(admission_trace)} if admission_trace is not None else {}),
        "verification_scope": "PER_CLAIM_EXACT_QUOTE_SOURCE_DATE_SCOPE_NUMERIC_AND_LEXICAL_RELEVANCE_CHECKS_NOT_SEMANTIC_ENTAILMENT",
    }


# ---------------------------------------------------------------------------
# Section « analyse et réserves » : raisonnement ancré, jamais une source.
# ---------------------------------------------------------------------------
REASONING_KINDS = ("APPLICATION", "CONDITION", "RESERVE", "QUESTION")
CONVERSATIONAL_REASONING_KINDS = (*REASONING_KINDS, "EXPLANATION", "ACTION")
_REASONING_MAX_STEPS = 8


def validate_reasoning_section(
    analysis: Any, claims: list[dict[str, Any]], sources: list[dict[str, Any]], *,
    question: str = "", conversational: bool = False,
) -> dict[str, Any]:
    """Keep only reasoning steps that introduce no unverified rule, reference or figure.

    Each step is ``{"kind", "text", "claim_refs"}``. ``claim_refs`` are
    ``claim_index`` values of claims that survived every earlier control, so a
    step whose premise was rejected disappears with it. A step may:
    - confront declared facts with the conditions of the referenced claims;
    - name conditions, reserves or missing facts;
    - never cite a reference, number or date absent from the referenced claims
      (their text/quote/source) or from the user's own question;
    - never state a normative rule without a referenced claim.
    The model's own legal knowledge is therefore never admitted as a rule.
    """
    result: dict[str, Any] = {"steps": [], "dropped": []}
    if not isinstance(analysis, list) or not claims:
        return result
    by_index = {claim.get("claim_index"): claim for claim in claims if "claim_index" in claim}
    source_by_id = {
        source.get("source_id"): source for source in sources
        if isinstance(source, dict) and source.get("source_id")
    }
    question_folded = _normalized_evidence_text(question).casefold()
    seen: set[str] = set()
    for position, step in enumerate(analysis[:_REASONING_MAX_STEPS * 2]):
        if len(result["steps"]) >= _REASONING_MAX_STEPS:
            result["dropped"].append(f"step_{position}:over_step_limit")
            continue
        if not isinstance(step, dict):
            result["dropped"].append(f"step_{position}:not_an_object")
            continue
        kind, text, refs = step.get("kind"), step.get("text"), step.get("claim_refs", [])
        if kind not in (CONVERSATIONAL_REASONING_KINDS if conversational else REASONING_KINDS):
            result["dropped"].append(f"step_{position}:unknown_kind")
            continue
        if not isinstance(text, str) or not 20 <= len(text.strip()) <= 500 or "\n" in text or "\r" in text:
            result["dropped"].append(f"step_{position}:invalid_text")
            continue
        text = " ".join(text.split())
        if (not isinstance(refs, list) or len(refs) > 4
                or any(type(ref) is not int for ref in refs) or len(set(refs)) != len(refs)):
            result["dropped"].append(f"step_{position}:invalid_claim_refs")
            continue
        if any(ref not in by_index for ref in refs):
            result["dropped"].append(f"step_{position}:premise_claim_not_retained")
            continue
        if kind == "APPLICATION" and not refs:
            result["dropped"].append(f"step_{position}:application_without_premise")
            continue
        premises = [by_index[ref] for ref in refs]
        bound_ids = {
            identifier for claim in premises
            for identifier in (claim.get("source_id"), *claim.get("premise_source_ids", ()))
        }
        bound_sources = [source_by_id[i] for i in bound_ids if i in source_by_id]
        if (settings.juris_answer_completeness_enabled and bound_sources
                and all(source.get("public_service_scope") == "FPT_REFERENCE" for source in bound_sources)
                and kind in {"APPLICATION", "ACTION", "EXPLANATION"}
                and not _state_reference_claim_is_scoped(text)):
            result["dropped"].append(f"step_{position}:state_reference_scope_not_stated")
            continue
        premise_text = _normalized_evidence_text(" ".join(
            str(claim.get(key) or "") for claim in premises for key in ("text", "quote")
        )).casefold()
        # 1. Legal references: only those of the premises' own sources.
        issues = [
            issue for issue in validate_answer_citations(
                text, bound_sources, require_explicit_citation=False,
            )["invalid_references"]
            if not issue.startswith("uncited_legal_claim_line")
        ]
        if issues:
            result["dropped"].append(f"step_{position}:reference_not_in_premises")
            continue
        # 2. Figures and dates: present in a premise or in the user's question.
        figures = [*_NUMERIC_FACT_RE.findall(text), *_DATE_FACT_RE.findall(text)]
        if any(
            _normalized_evidence_text(value).casefold() not in premise_text
            and _normalized_evidence_text(value).casefold() not in question_folded
            for value in figures
        ):
            result["dropped"].append(f"step_{position}:unsupported_figure_or_date")
            continue
        # 3. Without premise, no normative language and no reference. Figures are
        #    already limited above to those the user stated in the question.
        if not refs and (
            _LEGAL_CLAIM_RE.search(text)
            or any(p.search(text) for p in (
                _ARTICLE_CITATION_RE, CODE_ARTICLE_CITATION_RE, _AUTHORITY_CITATION_RE,
                _CASE_CITATION_RE, _OFFICIAL_ID_RE, _SOURCE_ID_CITATION_RE,
            ))
        ):
            result["dropped"].append(f"step_{position}:normative_without_premise")
            continue
        fingerprint = text.casefold()
        if fingerprint in seen:
            result["dropped"].append(f"step_{position}:duplicate")
            continue
        seen.add(fingerprint)
        result["steps"].append({
            "kind": kind, "text": text, "claim_refs": list(refs),
            "source_ids": sorted(i for i in bound_ids if i),
        })
    return result


def prepare_reasoning_entailment(analysis: Any, claims: list[dict], sources: list[dict], *,
                                  question: str = "", conversational: bool = False) -> list[tuple[dict, dict]]:
    """Reuse the claim verifier without increasing its existing item ceiling.

    Only mechanically valid, source-bound steps enter the batch. They depend
    on all their named premises, never the reverse. Unbound questions/reserves
    are omitted from this optional section rather than presumed harmless.
    """
    budget = min(4, max(0, MAX_GENERATED_CLAIMS - len(claims)))
    if not budget or not claims:
        return []
    by_index = {claim["claim_index"]: claim for claim in claims
                if type(claim.get("claim_index")) is int}
    if not by_index or len(by_index) != len(claims):
        return []
    next_index = max(by_index) + 1
    allowed_sources = {source.get("source_id") for source in sources}
    checked = validate_reasoning_section(analysis, claims, sources, question=question, conversational=conversational)
    batch = []
    for step in checked["steps"]:
        refs = step["claim_refs"]
        if not refs:
            continue
        if conversational and step["kind"] == "QUESTION":
            text = step["text"]
            if not text.endswith("?") or text.count("?") != 1:
                continue
        premise = by_index[refs[0]]
        source_id, quote = premise.get("source_id"), premise.get("quote")
        if source_id not in allowed_sources or not isinstance(quote, str) or len(quote.strip()) < 20:
            continue
        batch.append((step, {
            "claim_index": next_index + len(batch),
            "text": step["text"],
            "source_id": source_id,
            "quote": quote,
            "depends_on": sorted(refs),
            "reasoning_kind": step["kind"],
        }))
        if len(batch) >= budget:
            break
    return batch


def retain_verified_reasoning(batch: list[tuple[dict, dict]], supported_indices: list[int],
                             primary_count: int, final_claims: list[dict]) -> list[dict]:
    """Require an explicit positive verdict and every finally retained premise."""
    confirmed = {claim.get("claim_index") for claim in final_claims}
    supported = {index for index in supported_indices if type(index) is int}
    return [step for offset, (step, _) in enumerate(batch)
            if primary_count + offset in supported
            and set(step["claim_refs"]) <= confirmed]


# ---------------------------------------------------------------------------
# Déduplication corpus/PISTE : même article, même version -> un seul enregistrement.
# ---------------------------------------------------------------------------
_ARTICLE_REF_FOLD_RE = re.compile(r"[^a-z0-9]+")


def _fold_ref(value: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return _ARTICLE_REF_FOLD_RE.sub("", folded)


def _instrument_identity(source: dict[str, Any]) -> str:
    code = source.get("official_source_id") or source.get("official_number")
    if code:
        return _fold_ref(code)
    # Titles may carry a consulted-version suffix after " — "; keep the instrument name only.
    title = str(source.get("title") or "").split(" — ")[0]
    title = re.sub(r"\barticles?\b.*$", "", title, flags=re.IGNORECASE)
    return _fold_ref(title)


def _text_fingerprint(source: dict[str, Any]) -> str:
    body = source.get("full_text") or source.get("text") or source.get("excerpt") or ""
    normalized = _normalized_evidence_text(body)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest() if normalized else ""


def _same_version(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_id, right_id = left.get("source_version_id"), right.get("source_version_id")
    if left_id and right_id:
        return str(left_id).strip().casefold() == str(right_id).strip().casefold()
    # A missing identifier may be compared only on text, and only if the
    # declared validity periods do not contradict each other.
    for key in ("valid_from", "valid_to"):
        if left.get(key) and right.get(key) and str(left[key]) != str(right[key]):
            return False
    left_text, right_text = _text_fingerprint(left), _text_fingerprint(right)
    return bool(left_text) and left_text == right_text


def _record_quality(source: dict[str, Any]) -> tuple:
    integrity = source.get("citation_integrity")
    return (
        isinstance(integrity, dict) and integrity.get("valid") is True,
        source.get("applicability_verified_for_date") is True,
        source.get("claim_eligible") is not False,
        source.get("source_type") == "LEGIFRANCE_API",
        len(str(source.get("full_text") or source.get("text") or source.get("excerpt") or "")),
    )


def dedupe_versioned_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop repeated hits for the same article in the same version; keep every other version.

    Two records are duplicates only if they name the same instrument and the
    same article, and are the same version (same version identifier, or no
    identifier on one side, no contradicting validity period and identical
    text). Records without an article reference are never merged. The best
    record (valid citation, verified applicability, official API, fuller text)
    is kept in the position of the first occurrence, with the dropped ids noted.
    """
    kept: list[dict[str, Any]] = []
    groups: dict[tuple[str, str], list[int]] = {}
    for source in sources:
        if not isinstance(source, dict) or source.get("source_type") not in {
            "LEGIFRANCE_API", "LEGIFRANCE_LEGI", "LEGIFRANCE_LODA", "CGFP_SNAPSHOT",
        }:
            kept.append(source)
            continue
        article = _fold_ref(source.get("article"))
        instrument = _instrument_identity(source)
        if not article or not instrument:
            kept.append(source)
            continue
        key = (instrument, article)
        duplicate_at = next(
            (index for index in groups.get(key, ()) if _same_version(kept[index], source)), None,
        )
        if duplicate_at is None:
            groups.setdefault(key, []).append(len(kept))
            kept.append(source)
            continue
        current = kept[duplicate_at]
        winner, loser = (source, current) if _record_quality(source) > _record_quality(current) else (current, source)
        dropped = [*winner.get("deduplicated_source_ids", []), *loser.get("deduplicated_source_ids", [])]
        if loser.get("source_id") and loser.get("source_id") != winner.get("source_id"):
            dropped.append(loser["source_id"])
        kept[duplicate_at] = {**winner, "deduplicated_source_ids": list(dict.fromkeys(dropped))} if dropped else winner
    return kept
