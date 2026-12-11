"""Exact-reference safeguards for direct CGFP article lookups."""

import re
import unicodedata

from .legal_corpus import is_verified_stored_normative_text, is_verified_stored_normative_version


_ARTICLE_REFERENCE = re.compile(r"\b([LRD])\.?\s*(\d+(?:-\d+)*)\b", re.IGNORECASE)
_DIRECT_LOOKUP_INTENT = re.compile(
    r"\b(?:"
    r"que\s+(?:prevoit|dit|dispose)\s+(?:l['’]\s*)?article"
    r"|(?:texte|contenu|teneur)\s+(?:integral\s+)?(?:de\s+)?(?:l['’]\s*)?article"
    r"|(?:donne|fournis|reproduis)\s+(?:moi\s+)?(?:le\s+)?texte\s+(?:de\s+)?(?:l['’]\s*)?article"
    r"|article\s+[lrd]\.?\s*\d+(?:-\d+)*.{0,100}\b(?:texte|contenu|teneur|prevoit|dispose)"
    r")\b",
    re.IGNORECASE,
)


def _fold(value: object) -> str:
    raw = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(char for char in raw if not unicodedata.combining(char)).casefold()


def _normalise_reference(value: object) -> str:
    match = _ARTICLE_REFERENCE.search(str(value or ""))
    return (match.group(1) + match.group(2)).upper() if match else ""


def direct_article_references(question: str) -> tuple[str, ...]:
    """Return exact requested references only for direct article lookup intent."""
    question_text = str(question or "").strip()
    if not _DIRECT_LOOKUP_INTENT.search(_fold(question_text)):
        return ()
    return tuple(dict.fromkeys(
        (match.group(1) + match.group(2)).upper()
        for match in _ARTICLE_REFERENCE.finditer(question_text)
    ))


def verified_direct_article_reference(source: dict) -> str:
    """Identify a direct-lookup candidate using the existing citation guard."""
    if not isinstance(source, dict):
        return ""
    stored_cgfp_article = (
        source.get("source_type") == "LEGIFRANCE_LEGI"
        and _fold(source.get("title")).startswith("code general de la fonction publique")
        and is_verified_stored_normative_version(source)
    )
    if not stored_cgfp_article and source.get("source_type") not in {
        "LEGIFRANCE_API", "CGFP_SNAPSHOT",
    }:
        return ""
    integrity = source.get("citation_integrity")
    if not isinstance(integrity, dict) or integrity.get("valid") is not True:
        return ""
    if source.get("content_kind") == "METADATA":
        return ""
    return (
        _normalise_reference(source.get("article"))
        or _normalise_reference(source.get("requested_reference"))
        or _normalise_reference(source.get("official_number"))
    )


def missing_direct_article_reference(question: str, sources: list[dict]) -> str | None:
    """Return a requested CGFP article ref when a direct lookup has no exact verified source.

    This deliberately does not activate for ordinary case-specific questions that merely
    cite an article. Related decrees and case law remain available when the exact article
    itself has been retrieved and validated.
    """
    requested_refs = direct_article_references(question)
    if not requested_refs:
        return None
    source_records = sources if isinstance(sources, (list, tuple)) else []
    verified_refs = {verified_direct_article_reference(source) for source in source_records}
    return next((reference for reference in requested_refs if reference not in verified_refs), None)


def exact_temporal_cgfp_candidates(question: str, sources: list[dict], missing_reference: str) -> list[dict]:
    """Permit only documentary consultation of an explicitly identified CGFP article.

    A single explicit reference is required: do not infer which code an article
    belongs to in a compound or ambiguous request. Temporal and relevance
    screening plus literal passage recovery remain the caller's responsibility.
    """
    folded = _fold(question)
    refs = {
        (match.group(1) + match.group(2)).upper()
        for match in _ARTICLE_REFERENCE.finditer(folded)
    }
    if refs != {missing_reference} or not _DIRECT_LOOKUP_INTENT.search(folded):
        return []
    # Bind the requested identifier directly to the name of the code, not
    # merely to a CGFP mention elsewhere in the question.
    if not re.search(
        r"\barticle\s+[lrd]\.?\s*\d+(?:-\d+)*\s+(?:du\s+|dans\s+le\s+)"
        r"(?:cgfp|code\s+general\s+de\s+la\s+fonction\s+publique)\b", folded,
    ):
        return []
    candidates = []
    for source in sources if isinstance(sources, (list, tuple)) else ():
        if not isinstance(source, dict):
            continue
        article = str(source.get("article") or "").strip()
        match = _ARTICLE_REFERENCE.fullmatch(article)
        if not match or (match.group(1) + match.group(2)).upper() != missing_reference:
            continue
        if (
            source.get("source_type") == "LEGIFRANCE_LEGI"
            and source.get("document_kind") == "CODE"
            and _fold(source.get("title")).startswith("code general de la fonction publique")
            and source.get("temporal_status") == "TEMPORAL_SCOPE_INCOMPLETE"
            and source.get("version_status") in {"IN_FORCE", "UNKNOWN"}
            and is_verified_stored_normative_text(source)
        ):
            candidates.append(source)
    return candidates
