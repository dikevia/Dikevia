"""Semantic-first research policy for the authenticated founder path.

No fixed vocabulary or legal mechanisms here. Model queries are retrieval leads,
not legal conclusions. Legacy behavior is unchanged outside the opted-in path.
"""
from .legal_search_plan import unique_research_queries


def semantic_research_queries(plan):
    """Use a bounded, model-produced plan without injecting lexical templates."""
    if plan is None:
        return []
    return unique_research_queries(getattr(plan, "queries", []) or [])[:5]


def semantic_relevance_priority(source, verdict):
    """Apply a semantic judgment to relevance only, not legal eligibility."""
    if verdict in {"DIRECT", "CONTEXTUAL", "IRRELEVANT"}:
        source["research_axis_relevant"] = verdict != "IRRELEVANT"
        source["semantic_relevance"] = verdict
    elif verdict == "UNCERTAIN":
        source["semantic_relevance"] = verdict


def semantic_synthesis_issues(plan):
    """Bound advisory questions; never turn them into required evidence axes."""
    issues = getattr(plan, "legal_issues", None)
    if not isinstance(issues, (list, tuple)):
        return []
    selected = []
    seen = set()
    for issue in issues:
        if not isinstance(issue, str):
            continue
        label = " ".join(issue.split())[:300]
        if not label or label.casefold() in seen:
            continue
        seen.add(label.casefold())
        selected.append(label)
        if len(selected) == 5:
            break
    return selected
