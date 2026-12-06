"""Explicit national, public-only founder benchmark; no implicit profile changes."""

PREFIXES = {"SOLON ON: ": "ON", "SOLON OFF: ": "OFF"}


def parse_benchmark(question, allowed):
    for prefix, mode in PREFIXES.items():
        if question.startswith(prefix):
            canonical = question[len(prefix):]
            if canonical not in allowed:
                raise ValueError("Question hors benchmark public.")
            return mode, canonical
    return None, question


def public_scope_allowed(payload):
    return (payload.public_service == "FPT" and not payload.collectivity_id
            and not payload.conversation_id and not payload.local_document_ids
            and not payload.confirm_local_document_ai_transfer
            and not payload.facts_date and not payload.facts_start_date
            and not payload.facts_end_date and not payload.situation_ongoing)
