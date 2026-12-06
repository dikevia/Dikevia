"""Content-free isolation diagnostics and hash-bound public evidence extraction."""
import hashlib
import hmac
import re


def isolation_failures(*, national, fpt, no_history, no_facts_period,
                       same_question, no_collectivity, no_document_ids,
                       no_transfer, no_additional_sources, no_personal_sources):
    checks = (
        (national, "EMPLOYER"), (fpt, "VERSANT"), (no_history, "HISTORY"),
        (no_facts_period, "FACTS_PERIOD"), (same_question, "CONTEXT_CHANGED"),
        (no_collectivity, "COLLECTIVITY"), (no_document_ids, "DOCUMENT_IDS"),
        (no_transfer, "TRANSFER_CONSENT"), (no_additional_sources, "ADDITIONAL_LOCAL"),
        (no_personal_sources, "PERSONAL_SOURCES"),
    )
    return tuple(label for passed, label in checks if not passed)


def stored_public_passage(source, verifier):
    """Only return a selected substring of independently hash-checked public text."""
    if not isinstance(source, dict) or source.get("source_type") not in {
        "LEGIFRANCE_LEGI", "LEGIFRANCE_LODA",
    }:
        return None
    metadata = source.get("raw_metadata")
    if not isinstance(metadata, dict) or any(
        item.get("private_test_only") not in (None, False, "false")
        for item in (source, metadata)
    ):
        return None
    if source.get("transfer_status") or source.get("reference_role") in {
        "PERSONAL_CONTEXT_ONLY", "FACTUAL_CONTEXT_ONLY",
    }:
        return None
    if not verifier(source):
        return None
    full_text = source.get("full_text")
    expected = source.get("text_sha256")
    if not isinstance(full_text, str) or not full_text.strip():
        return None
    if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected.strip()):
        return None
    if not hmac.compare_digest(hashlib.sha256(full_text.encode("utf-8")).hexdigest(), expected.strip()):
        return None
    public = " ".join(full_text.split())
    for key in ("analysis_excerpt", "excerpt", "text"):
        raw = source.get(key)
        if not isinstance(raw, str):
            continue
        candidate = " ".join(raw.strip().strip("…").split())
        if not candidate or (len(candidate) < 80 and candidate != public):
            continue
        index = public.find(candidate)
        if index >= 0:
            return public[index:index + min(len(candidate), 1200)]
    return None
