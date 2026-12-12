"""Conservative typographic normalization for exact evidence matching.

Only typography variants are unified. Words, numbers, punctuation presence,
negations and legal references remain intact.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata


_TYPOGRAPHIC_TRANSLATION = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201b": "'", "\u02bc": "'", "\uff07": "'",
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-",
    "\u00ab": '"', "\u00bb": '"', "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u2026": "...",
    # Invisible formatting controls can split or visually reorder legal evidence.
    **{character: None for character in (
        "\u00ad", "\u034f", "\u061c", "\u180e", "\u200b", "\u200c",
        "\u200d", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c",
        "\u202d", "\u202e", "\u2060", "\u2066", "\u2067", "\u2068",
        "\u2069", "\ufeff",
    )},
})

_DAY_ORDINAL_RE = re.compile(r"\b(\d{1,6})(?:er|e|eme|ème) jour\b", re.I)
_AFTER_COUNTED_DAYS_RE = re.compile(r"\bau-delà de (\d{1,6}) jours?\b", re.I)


def normalize_evidence_text(value: object) -> str:
    """Normalize Unicode composition, selected typography and whitespace."""
    normalized = unicodedata.normalize("NFC", str(value or "")).translate(_TYPOGRAPHIC_TRANSLATION)
    return re.sub(r"\s+", " ", normalized).strip()


def unsupported_day_ordinals(claim: str, exact_quote: str) -> list[str]:
    """Check explicit ordinal days or the first day beyond a stated day count."""
    # NFKC is used only for the numeric check, after exact quote validation.
    # It allows the same ordinal to be written 91e or 91ᵉ.
    claim_days = _DAY_ORDINAL_RE.findall(unicodedata.normalize("NFKC", normalize_evidence_text(claim)))
    if not claim_days:
        return []
    quote = unicodedata.normalize("NFKC", normalize_evidence_text(exact_quote))
    allowed = {int(day) for day in _DAY_ORDINAL_RE.findall(quote)}
    allowed.update(int(day) + 1 for day in _AFTER_COUNTED_DAYS_RE.findall(quote))
    return [day for day in claim_days if int(day) not in allowed]

def bound_evidence_text(value: object, max_chars: int = 12000, head_chars: int = 9000) -> str:
    """Bound evidence sent to a model while retaining both the opening and closing provisions."""
    text = str(value or "").strip()
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    marker = "\n\n[Passage intermédiaire non transmis]\n\n"
    available = max(0, max_chars - len(marker))
    head = min(max(0, head_chars), available)
    tail = available - head
    if tail <= 0:
        return text[:max_chars]
    return text[:head] + marker + text[-tail:]

def selected_legal_evidence_text(full_text: object, selected_excerpt: object) -> str:
    """Use literal retrieved passages and mark breaks before making them citable."""
    full = str(full_text or "").strip()
    excerpt = str(selected_excerpt or "").strip()
    if not full or not excerpt:
        return ""
    if excerpt in full:
        return bound_evidence_text(excerpt, max_chars=8500, head_chars=5600)
    parts = [part.strip() for part in re.split(r"\n\s*\n", excerpt) if part.strip()]
    if not parts or any(part not in full for part in parts):
        return ""
    return bound_evidence_text("\n\n[Passage non contigu]\n\n".join(parts), max_chars=8500, head_chars=5600)


def build_legal_evidence_text(
    full_text: object,
    selected_excerpt: object = None,
    max_chars: int = 12000,
    *,
    prioritize_excerpt: bool = False,
) -> str:
    """Keep retrieved relevant passages and the beginning/end of verified full text."""
    full = str(full_text or "").strip()
    excerpt = str(selected_excerpt or "").strip()
    if not full:
        return bound_evidence_text(excerpt, max_chars=max_chars)
    if not excerpt:
        return bound_evidence_text(full, max_chars=max_chars)
    if prioritize_excerpt and excerpt in full and len(full) <= max_chars:
        before, _, _ = full.partition(excerpt)
        if not before.strip():
            return full
        # Keep the precise passage up front while preserving the original
        # continuous text for a quotation crossing the passage boundary.
        prioritized = excerpt + "\n\n[Texte officiel continu]\n\n" + full
        return prioritized if len(prioritized) <= max_chars else full
    elif excerpt in full and len(full) <= max_chars:
        return full

    marker = "\n\n[Autres passages du texte officiel]\n\n"
    if max_chars <= len(marker):
        return bound_evidence_text(excerpt or full, max_chars=max_chars)
    primary_capacity = max(0, max_chars - len(marker) - 3000)
    excerpt_budget = min(len(excerpt), primary_capacity)
    if excerpt_budget <= 0:
        return bound_evidence_text(full, max_chars=max_chars)
    primary = bound_evidence_text(excerpt, max_chars=excerpt_budget)
    # A long instrument's opening/ending can be far from the retrieved rule.
    # Preserve a bounded, continuous literal window around a uniquely located
    # passage, leaving the existing minimum budget for the other provisions.
    # Never infer a location for combined, normalized or repeated excerpts.
    start = full.find(excerpt)
    if (
        start >= 0 and full.find(excerpt, start + 1) < 0
        and len(excerpt) <= primary_capacity
    ):
        side_budget = min(600, (primary_capacity - len(excerpt)) // 2)
        if side_budget > 0:
            end = start + len(excerpt)
            primary = full[max(0, start - side_budget):min(len(full), end + side_budget)].strip()
    remaining = max_chars - len(primary) - len(marker)
    supplement = bound_evidence_text(
        full,
        max_chars=remaining,
        head_chars=max(1, remaining * 3 // 4),
    )
    return primary + marker + supplement



def locate_literal_evidence(full_text: str, quote: str, *, expected_sha256: str) -> dict:
    """Locate a continuous quotation in one immutable extracted-text version.

    Offsets are Python Unicode code-point offsets (start inclusive, end exclusive),
    not PDF byte offsets or page coordinates. No legal inference, no source
    authorization, and no new normalization policy. A typographic-only match
    deliberately has no offsets until the original passage is reselected.
    """
    if (
        not isinstance(full_text, str) or not 1 <= len(full_text) <= 1_000_000
        or not isinstance(quote, str) or not 12 <= len(quote) <= 2_000
        or len(quote.strip()) < 12
        or not isinstance(expected_sha256, str)
        or not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha256)
    ):
        return {"status": "INVALID_INPUT", "spans": []}
    try:
        actual = hashlib.sha256(full_text.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        return {"status": "INVALID_INPUT", "spans": []}
    if actual != expected_sha256.lower():
        return {"status": "HASH_MISMATCH", "spans": []}
    # Search for at most two occurrences, including overlapping ones. Never
    # choose a convenient occurrence when a quotation is repeated.
    start = full_text.find(quote)
    if start >= 0:
        second = full_text.find(quote, start + 1)
        if second >= 0:
            return {"status": "AMBIGUOUS_LITERAL", "spans": []}
        # A second typographically equivalent occurrence is still ambiguous.
        normalized_quote = normalize_evidence_text(quote)
        normalized_full = normalize_evidence_text(full_text)
        position = normalized_full.find(normalized_quote) if normalized_quote else -1
        if position < 0:
            return {"status": "NORMALIZATION_BOUNDARY_UNCERTAIN", "spans": []}
        if normalized_full.find(normalized_quote, position + 1) >= 0:
            return {"status": "AMBIGUOUS_NORMALIZED", "spans": []}
        return {
            "status": "LITERAL_ANCHOR",
            "spans": [{"start": start, "end": start + len(quote)}],
            "text_sha256": actual,
            "offset_unit": "UNICODE_CODE_POINT",
        }
    normalized_quote = normalize_evidence_text(quote)
    if normalized_quote and normalized_quote in normalize_evidence_text(full_text):
        return {"status": "NORMALIZED_ONLY_RESELECT", "spans": []}
    return {"status": "NOT_FOUND", "spans": []}

# Markers introduced by our own evidence bounding, not by the legal source.
_COMPACT_EVIDENCE_MARKERS = (
    "[Passage intermédiaire non transmis]", "[Passage non contigu]",
    "[Autres passages du texte officiel]", "[Texte officiel continu]",
)


def compact_literal_excerpt(wire_text: str, preferred: str = "") -> str:
    """Keep an existing literal passage whole; never manufacture a shorter rule.

    The upstream retriever is responsible for selecting the relevant span.
    Reject composite windows unless the preferred span is itself contiguous in
    the offered text. This does not certify completeness of the legal rule.
    """
    def usable(value):
        return (isinstance(value, str) and len(value.strip()) >= 20
                and not any(marker in value for marker in _COMPACT_EVIDENCE_MARKERS))

    if not isinstance(wire_text, str):
        return ""
    if usable(preferred) and preferred in wire_text:
        return preferred
    return wire_text if usable(wire_text) else ""


def short_literal_passages(text: str, *, limit: int = 2) -> list[str]:
    """Offer bounded, continuous paragraph/sentence spans, not replacement evidence.

    Keep the surrounding wire excerpt intact. Do not join spans, split a long
    sentence by length, or propose a span crossing a synthetic gap.
    """
    if not isinstance(text, str) or limit <= 0 or any(marker in text for marker in _COMPACT_EVIDENCE_MARKERS):
        return []
    # Paragraph boundaries are preferred. For long flat text, use conservative
    # sentence boundaries: avoid short abbreviations and article initials.
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    candidates = []
    for paragraph in paragraphs:
        if len(paragraph) <= 1000:
            candidates.append(paragraph)
            continue
        start = 0
        for match in re.finditer(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ])", paragraph):
            prefix = paragraph[:match.start()]
            if re.search(r"\b(?:[A-Za-zÀ-ÖØ-öø-ÿ]{1,3}|art|chap|etc)\.$", prefix, re.I):
                continue
            candidates.append(paragraph[start:match.start()].strip())
            start = match.end()
        candidates.append(paragraph[start:].strip())
    # No arbitrary cut to meet the size limit; deduplicate exact spans.
    usable = list(dict.fromkeys(part for part in candidates if 20 <= len(part) <= 1000))
    if len(usable) <= limit:
        return usable
    if limit == 1:
        return usable[:1]
    # Keep both ends available when the number of literal spans is bounded.
    return usable[:limit - 1] + usable[-1:]


def literal_display_window(full_text: str, quote: str, *, excerpt: str = "",
                           max_chars: int = 1000) -> str:
    """Bound a continuous public display passage around a verified quotation.

    Preserve the historic whitespace-only comparison. Never authorize a
    quote from an intermediate excerpt, synthesize text, choose between
    repeated occurrences, or change citation/entailment validation.
    """
    if not isinstance(full_text, str) or not isinstance(quote, str):
        return ""
    full = " ".join(full_text.split())
    if not 20 <= len(quote) <= max_chars or quote != " ".join(quote.split()):
        return ""
    start = full.find(quote)
    if start < 0:
        return ""
    if full.find(quote, start + 1) >= 0:
        return quote
    current = " ".join(excerpt.split()) if isinstance(excerpt, str) else ""
    if quote in current and len(current) <= max_chars and current in full:
        return current
    end = start + len(quote)
    budget = max_chars - len(quote)
    left = min(start, budget // 2)
    right = min(len(full) - end, budget - left)
    left = min(start, budget - right)
    lo, hi = start - left, end + right
    # Cut only surrounding context, never the quotation itself.
    if lo and full[lo - 1] != " ":
        boundary = full.find(" ", lo, start)
        lo = boundary + 1 if boundary >= 0 else start
    if hi < len(full) and full[hi] != " ":
        boundary = full.rfind(" ", end, hi)
        hi = boundary if boundary >= 0 else end
    return full[lo:hi].strip()
