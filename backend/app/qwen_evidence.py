"""Request-local Qwen evidence adapter; not mounted in production.

Consumes already-selected public evidence, never bypasses Juris admission.
Short IDs resolve to the original passage, not a model-generated citation.
No network, persistence, provider calls or changes to the existing pipeline.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass

from .legal_assurance import prepare_claim_sources, validate_claim_evidence

PUBLIC_TYPES = frozenset({
    "LEGIFRANCE_API", "LEGIFRANCE_LODA", "LEGIFRANCE_LEGI",
    "LEGIFRANCE_CETAT_FULL_TEXT", "CGFP_SNAPSHOT", "OTHER_OFFICIAL",
})
CONTEXT_ROLES = frozenset({
    "PERSONAL_CONTEXT_ONLY", "FACTUAL_CONTEXT_ONLY",
    "BASELINE_CONTEXT_ONLY", "INTERPRETIVE_CONTEXT_ONLY",
    "GENERAL_PUBLIC_SERVICE_CONTEXT_ONLY", "NON_NORMATIVE_CONTEXT_ONLY",
})
MAX_PASSAGES = 2
MAX_EXCERPT_CHARS = 1000
MAX_TOTAL_CHARS = 1600
MAX_AXES = 6


@dataclass(frozen=True)
class Evidence:
    alias: str
    source: dict
    excerpt: str
    axes: tuple


@dataclass(frozen=True)
class Packet:
    evidence: tuple
    axes: tuple
    public_service: str

    def wire(self):
        # No employer, internal document IDs, metadata or tenant details.
        return [{"id": item.alias, "text": item.excerpt,
                 "axes": ["A" + str(self.axes.index(axis) + 1) for axis in item.axes]}
                for item in self.evidence]


def _public(source):
    metadata = source.get("raw_metadata")
    if metadata is not None and not isinstance(metadata, dict):
        return False
    if any(item.get("private_test_only") or item.get("transfer_status")
           or item.get("organization_id") or item.get("collectivity_id")
           for item in (source, metadata or {})):
        return False
    if (source.get("source_type") not in PUBLIC_TYPES
            or source.get("reference_role") in CONTEXT_ROLES
            or source.get("content_kind") == "METADATA"):
        return False
    if source.get("source_type") == "OTHER_OFFICIAL":
        return (source.get("source_key") == "JUSTICE_ADMIN_OPEN_DATA"
                and source.get("source_registry_status") == "VERIFIED"
                and source.get("source_status") == "OFFICIAL_XML_IMPORTED"
                and source.get("document_kind") == "ADMIN_CASELAW"
                and source.get("official_source") is True
                and source.get("version_id") is not None)
    return True


def _excerpt(source):
    full = source.get("full_text") or source.get("text")
    if not isinstance(full, str) or not full:
        return None
    for key in ("analysis_excerpt", "excerpt", "text"):
        raw = source.get(key)
        if isinstance(raw, str):
            raw = raw.strip()
            if 20 <= len(raw) <= MAX_EXCERPT_CHARS and raw in full:
                return raw
    # No arbitrary truncation of legal conditions.
    return None


def build_packet(sources, axes=(), public_service="FPT"):
    """Build bounded, axis-aware evidence without modifying the source list."""
    if public_service != "FPT" or not isinstance(sources, (list, tuple)):
        return Packet((), (), public_service)
    if not isinstance(axes, (list, tuple)) or len(axes) > MAX_AXES or any(
        not isinstance(a, str) or not a.strip() for a in axes
    ):
        return Packet((), (), public_service)
    axes = tuple(dict.fromkeys(axes))
    counts = Counter(s.get("source_id") for s in sources
                     if isinstance(s, dict) and isinstance(s.get("source_id"), str))
    candidates = [s for s in sources if isinstance(s, dict) and _public(s)
                  and isinstance(s.get("source_id"), str) and counts[s["source_id"]] == 1]
    eligible, _ = prepare_claim_sources(candidates, public_service)
    options = []
    for source in candidates:
        if len(eligible.get(source["source_id"], ())) != 1:
            continue
        excerpt = _excerpt(source)
        if excerpt is None:
            continue
        matches = source.get("research_axis_matches")
        matched = tuple(a for a in axes if isinstance(matches, (list, tuple, set)) and a in matches)
        if axes and not matched:
            continue
        options.append((source, excerpt, matched))
    chosen = []
    remaining = MAX_TOTAL_CHARS
    uncovered = set(axes)
    while options and len(chosen) < MAX_PASSAGES:
        options = [o for o in options if len(o[1]) <= remaining]
        if not options:
            break
        index = max(range(len(options)), key=lambda i: (len(uncovered.intersection(options[i][2])), -i))
        source, excerpt, matched = options.pop(index)
        chosen.append(Evidence("P" + str(len(chosen) + 1), deepcopy(source), excerpt, matched))
        remaining -= len(excerpt)
        uncovered.difference_update(matched)
    return Packet(tuple(chosen), axes, public_service)


def validate_candidate(packet, output, *, facts_period=None):
    """Bind the candidate to its exact transmitted excerpt and existing axis."""
    def rejected(reason):
        return {"valid": False, "claims": [], "invalid_claims": [reason],
                "entailment_status": "NOT_RUN"}
    if not isinstance(output, dict) or set(output) != {"reponse", "preuve", "axe"}:
        return rejected("invalid_qwen_output")
    text, alias, axis_alias = output["reponse"], output["preuve"], output["axe"]
    if (not isinstance(text, str) or not 12 <= len(text.strip()) <= 500
            or "\n" in text or "\r" in text
            or not isinstance(alias, str) or not isinstance(axis_alias, str)):
        return rejected("invalid_qwen_fields")
    if text.strip().lower().rstrip(".") in {"non documente", "non documenté"}:
        return rejected("qwen_abstained")
    matches = [item for item in packet.evidence if item.alias == alias]
    if len(matches) != 1:
        return rejected("unknown_qwen_source_alias")
    item = matches[0]
    axis_map = {"A" + str(i + 1): a for i, a in enumerate(packet.axes)}
    axis = axis_map.get(axis_alias, "")
    if (packet.axes and axis not in item.axes) or (not packet.axes and axis_alias != ""):
        return rejected("unknown_or_unmatched_qwen_axis")
    source_id = item.source["source_id"]
    result = validate_claim_evidence(
        {"claims": [{"text": text.strip(), "source_id": source_id,
                     "quote": item.excerpt, "axis": axis}]},
        [e.source for e in packet.evidence],
        required_axes=list(packet.axes),
        facts_period=facts_period, public_service=packet.public_service,
        transmitted_excerpts={e.source["source_id"]: e.excerpt for e in packet.evidence},
    )
    return {**result, "entailment_status": "NOT_RUN"}
