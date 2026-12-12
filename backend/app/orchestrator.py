import asyncio
import hashlib
import json
import inspect
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime
from threading import Lock
from zoneinfo import ZoneInfo
from uuid import uuid4
import logging
import re
import time

from .schemas import AskRequest, AskResponse
from .fast_definitions import answer_short_nbi_definition
from .config import settings
from .cross_encoder_reranker import (
    CrossEncoderUnavailable, rerank_sources_with_cross_encoder, should_run_cross_encoder,
    score_sources_with_cross_encoder, annotate_cross_encoder_scores, order_by_cross_encoder_scores,
)
from .cgfp import get_cgfp_article
from .cgfp_relevance import search_cgfp
from .fpt_scope import disciplinary_question_references_functionary
from .fpt_scope import SourceTopicEvidence, _fold, _matched_topic_families, classify_public_service_scope, is_complementary_working_time_authority, is_ihts_relevant_source, is_ihts_question, is_topic_relevant_source
from .legal_validation import validate_snapshot_citation, parse_facts_date
from .legal_reference_graph import build_reference_graph, graph_queries, linked_reference_sources, second_hop_queries, stored_reference_queries
from .legal_coverage import framework_aspects, framework_queries, reserve_framework_sources, framework_evidence_labels, follow_requested_points, passage_addresses_point, point_facets, requested_search_leads
from .evidence_text import normalize_evidence_text, locate_literal_evidence, literal_display_window
from .documentary_rules import documentary_rule_leads, exact_documentary_rule_passage, documentary_rule_context
from .ai_provider import analyze_question, plan_legal_research, evaluate_source_relevance, verify_claim_entailment, parse_generated_claims, AIAnalysisResult, AIProviderUnavailable, AIProviderQuotaUnavailable, AIProviderInvalidOutput, AIProviderTimeout, gemini_primary_in_cooldown, AIAnalysisRefusedNoSources, answer_references_are_grounded, check_provider_availability
from .ai_provider import answer_reference_issues, AIAnalysisRefusedNoClaimEvidence, groq_public_benchmark_allowed, groq_optional_available, _groq_public_source, groq_standard_allowed, groq_standard_context_safe, _groq_standard_source
from .ai_privacy import redact_direct_identifiers
from .legifrance import connector as legifrance, LegifranceUnavailable
from .jurisprudence import AdministrativeCaseLawConnector, decision_temporal_status, interleave_case_law_results
from .legal_corpus import (
    search_legal_corpus, select_multi_source_chunks, corpus_version_citation_id,
    is_verified_stored_normative_version, is_verified_stored_normative_text, split_text,
)
from .legal_assurance import assess_source_set, classify_legal_source, rerank_legal_evidence_sources, retain_claim_dependencies, validate_answer_citations, validate_claim_evidence, prepare_claim_sources
from .legal_assurance import (
    dedupe_versioned_sources, validate_reasoning_section,
    prepare_reasoning_entailment, retain_verified_reasoning, summarize_rejection_codes, rejection_code,
)
from .local_corpus import (search_local_documents, search_local_document_hits,
                           local_document_temporal_status, count_pending_local_documents)
from .personal_documents import search_personal_document_hits
from .article_lookup import (exact_temporal_cgfp_candidates, missing_direct_article_reference,
                             direct_article_references, verified_direct_article_reference)
from .case_facts import extract_case_facts, institutional_scope_candidate, semantic_plan_should_degrade
from .documentary_fallback import (
    documentary_next_step, render_documentary_evidence, render_defense_documentary_support,
    ambiguous_document_dispute_review,
)
from .mechanism_cards import load_cards, match_validated_cards, render_card_guidance
from .legal_search_plan import (
    PUBLIC_PAY_CLAIM_LAW_QUERY,
    ResearchQualification,
    build_official_search_queries,
    build_official_research_axes,
    is_public_pay_claim_deadline,
    is_annual_leave_report_question,
    is_medical_council_appeal_question,
    is_working_time_balance_question,
    _is_schedule_consultation_question,
    career_decision_dispute_axes,
    added_duties_compensation_axes,
    select_required_research_axes,
    merge_ai_and_fallback_research_queries,
    unique_research_queries,
    clarification_for_union_assistance_summons,
    clarification_for_hierarchical_report,
)
from .legal_qualification import (
    qualify_legal_question, build_contextual_research_context,
    build_legal_conversation_state, CONVERSATION_HISTORY_MESSAGE_LIMIT, _current_turn_request_text,
    describes_personal_document_dispute, fpt_response_mode,
)


def _source_metadata(source: dict) -> dict:
    value = source.get("raw_metadata")
    return value if isinstance(value, dict) else {}


def _is_simple_definition_question(question: str, *, requested_facets: list[str] | None = None) -> bool:
    """Avoid two optional LLM planning calls for short, generic definition requests."""
    if any(facet != "DEFINITION" for facet in requested_facets or ()):
        return False
    normalized = _fold(str(question or ""))
    normalized = re.sub(r"[^a-z0-9 ]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized or len(normalized.split()) > 12:
        return False
    if any(marker in normalized for marker in (
        "mon cas", "ma situation", "dans mon", "ai je droit", "suis je",
        "peut on", "comment", "pourquoi", "quel montant", "combien",
    )):
        return False
    return bool(re.match(
        r"^(?:c est quoi|qu est ce que|qu est ce qu|que signifie|definition de|definis|explique(?: moi)?)\b",
        normalized,
    ))


def _is_general_tpt_framework_question(question: str, question_intent: str) -> bool:
    """Allow a sourced explanation of TPT rules without inventing personal eligibility facts."""
    if question_intent != "GENERAL_INFORMATION":
        return False
    folded = _fold(str(question or ""))
    return any(marker in folded for marker in (
        "temps partiel therapeutique",
        "temps partiel pour raison therapeutique",
        "mi temps therapeutique",
        "mi-temps therapeutique",
        "tpt",
    ))


def _provider_catalog_allows_inference(status: dict, *, allow_public_rescue: bool) -> bool:
    code = status.get("status")
    if code in {"MODEL_CONFIGURED", "AVAILABLE", "UNAVAILABLE"}:
        return True
    transient_http = code == "HTTP_ERROR" and status.get("http_status") in {500, 502, 503, 504}
    if transient_http and settings.ai_public_capacity_failover_enabled:
        # A server error on the read-only catalog does not establish that the
        # configured completion endpoint is down. Its own budget still applies.
        return True
    return allow_public_rescue and (transient_http or code == "QUOTA_OR_RATE_LIMIT")


def _unconfirmed_answer_facets(aspects: list[str], claims: list[dict]) -> list[str]:
    """Advisory lexical coverage check over validated claim text, not legal validation.

    A match is only a signal of coverage, never proof that a facet is answered
    correctly. A missing match must never invalidate a supported proposition.
    Exclude quotes, source titles and user conditions from the coverage scan.
    """
    # The evidence validator prepends the exact structured condition to
    # claim text. Its vocabulary alone does not answer a requested facet.
    parts = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        proposition = " ".join(str(claim.get("text") or "").split())
        condition = claim.get("condition")
        if isinstance(condition, str) and condition.strip():
            prefix = "Si " + " ".join(condition.split()) + ", "
            if proposition.startswith(prefix):
                proposition = proposition[len(prefix):]
        parts.append(_fold(proposition))
    text = " ".join(parts)
    patterns = {
        "DELAI": r"\b(?:\d+|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|quinze|trente) (?:jours?|semaines?|mois|ans?|annees?|heures?)\b|\b(?:sans delai|des reception|a compter de|point de depart|prescription quadriennale)\b",
        "MONTANT_OU_CALCUL": r"\b\d+(?:[.,]\d+)?\s*(?:euros?|points?|pour cent|fois)\b|\b(?:taux|plafond|coefficient|majoration|multipli\w*|calcul\w*)\b",
        "RECOURS": r"\b(?:recours gracieux|recours hierarchique|recours contentieux|tribunal administratif|saisir|demander la revision|demande de revision|contestation devant|faire appel)\b",
        "PREUVE": r"\b(?:justificatif\w*|pointage\w*|piece\w* justificative\w*|attestation\w*|document\w* probant\w*|moyen\w* de preuve|produire|conserver)\b",
        "DEMARCHE": r"\b(?:adress(?:er|e|ee|es|ees|ez)|depos(?:er|e|ee|es|ees|ez)|transmettre|transmis(?:e|es)?|present(?:er|e|ee|es|ees|ez)|formul(?:er|e|ee|es|ees|ez)|introduire|introduit(?:e|es|s)?|sollicit(?:er|e|ee|es|ees|ez)|demander par ecrit|demande ecrite|saisir|saisi(?:e|es|s)?|notifi(?:er|e|ee|es|ees|ez)|remettre|remis(?:e|es)?)\b",
    }
    if settings.juris_explicit_coverage_enabled:
        # "Faire appel à un expert" is not an administrative/judicial remedy.
        # These remain advisory text signals, not legal or entitlement gates.
        patterns["RECOURS"] = (
            r"\b(?:recours gracieux|recours hierarchique|recours contentieux|tribunal administratif|"
            r"saisir (?:le juge|la juridiction|le tribunal|la cour)|demander la revision|"
            r"demande de revision|contestation devant|faire appel (?:du jugement|de la decision|"
            r"de la sanction|devant la cour|contre la decision))\b"
        )
        patterns["DROITS_EXPLICITES"] = (
            r"\b(?:a droit|ont droit|benefici\w*|droit de|droit a|peut|peuvent|"
            r"est autorise|sont autorises|est garanti|sont garantis)\b"
        )
        patterns["OBLIGATIONS_EXPLICITES"] = (
            r"\b(?:doit|doivent|est tenu|sont tenus|est tenue|sont tenues|"
            r"est obligatoire|est interdit|obligation|informe|notifie|communique)\b"
        )
    return [
        facet for facet in dict.fromkeys(aspects or [])
        if facet in patterns and not re.search(patterns[facet], text)
    ]


def _passage_supports_research_point(point: str, passage: str, *, request_grounded: bool = True) -> bool:
    """Rank documentary candidates without granting an assertion legal coverage."""
    return (
        passage_addresses_point(point, passage, request_grounded=request_grounded)
        and not _unconfirmed_answer_facets(point_facets(point, request_grounded=request_grounded), [{"text": passage}])
    )


def _statutory_discovery_coverage(sources: list[dict], *, passage_backed: bool = False) -> set[str]:
    """Routing hint only: thematic matches cannot close a documented retrieval gap."""
    field = "research_axis_evidence_matches" if passage_backed else "research_axis_matches"
    return {axis for source in sources for axis in (source.get(field) or ())}


def _indexed_passage_points(source: dict, points: list[str], target: str) -> frozenset[str]:
    """Use a retrieved passage to prioritize discovery without granting claim coverage."""
    if _is_private_test_source(source) or not _citation_is_valid(source):
        return frozenset()
    passage = source.get("excerpt") or ""
    supported = [point for point in points if _passage_supports_research_point(point, passage)]
    if not supported or _classify_permanent_source_scope(source, target).get("analysis_eligible") is not True:
        return frozenset()
    return frozenset(
        point for point in supported if _source_relevant_for_target([point], source, target)
    )


def _defense_claim_prefix(claim: dict) -> str:
    role = claim.get("defense_role")
    if not isinstance(role, str):
        return ""
    return {
        "MOYEN": "Moyen de défense à examiner — ",
        "OBJECTION_POSSIBLE": "Objection éventuelle (non attribuée à l’administration) — ",
        "REPONSE_POSSIBLE": "Réponse envisageable à une objection — ",
    }.get(role, "")


def _render_integrated_claims(claims: list[dict]) -> tuple[str, dict[str, str]]:
    """Render source-validated propositions as a coherent answer, not a document catalogue."""
    unique_sources: dict[str, str] = {}
    paragraphs: list[str] = []
    current_axis = None
    current_parts: list[str] = []
    for claim in claims:
        source_id = claim["source_id"]
        unique_sources[source_id] = " ".join(
            str(claim.get("source_title") or "").split()
        )[:300]
        axis = str(claim.get("axis") or "")
        if current_parts and axis != current_axis:
            paragraphs.append(" ".join(current_parts))
            current_parts = []
        current_axis = axis
        text = " ".join(str(claim.get("text") or "").split()).strip()
        if text:
            # Label explicit conditional propositions only after both evidence
            # and entailment checks. Keep the existing API verification status
            # for compatibility with installed native clients.
            conditional = bool(re.match(
                r"^(?:si\s|sous réserve que\s|à condition que\s|dans l'hypothèse où\s|dans le cas où\s)",
                text, flags=re.IGNORECASE,
            ))
            prefix = _defense_claim_prefix(claim) + ("Hypothèse conditionnelle — " if conditional else "")
            markers = " ".join(
                f"[source:{identifier}]" for identifier in (source_id, *claim.get("premise_source_ids", ()))
            )
            current_parts.append(f"{prefix}{text} {markers}")
    if current_parts:
        paragraphs.append(" ".join(current_parts))
    return "\n\n".join(paragraphs).strip(), unique_sources


_REASONING_LABELS = {
    "APPLICATION": "Application aux faits déclarés",
    "CONDITION": "Condition ou exception à vérifier",
    "RESERVE": "Réserve",
    "QUESTION": "Information déterminante manquante",
}


def _render_reasoning_section(steps: list[dict]) -> str:
    """Render validated reasoning steps; they are labelled as reasoning, never as a source."""
    lines = [
        "Analyse et réserves (raisonnement de JURIS à partir des propositions ci-dessus ; "
        "ce n'est pas une source juridique) :",
    ]
    for step in steps:
        markers = " ".join(f"[source:{identifier}]" for identifier in step.get("source_ids", ()))
        lines.append(f"• {_REASONING_LABELS.get(step['kind'], 'Réserve')} — {step['text']}"
                     + (f" {markers}" if markers else ""))
    return "\n".join(lines)


def _assemble_conversational_answer(answer: str, claims: list[dict], steps: list[dict]) -> str:
    """Integrate only already verified steps and preserve the exact rendered claims."""
    original, _ = _render_integrated_claims(claims)
    if not original or not answer.startswith(original):
        return answer
    positions = {claim.get("claim_index"): index for index, claim in enumerate(claims)
                 if type(claim.get("claim_index")) is int}
    by_position: dict[int, list[str]] = {}
    followup = None
    seen = {" ".join(claim["text"].split()).casefold() for claim in claims}
    prefixes = {
        "EXPLANATION": "Concrètement — ",
        "APPLICATION": "Si les faits rapportés sont confirmés — ",
        "CONDITION": "Point à vérifier — ",
        "RESERVE": "Limite à garder en tête — ",
        "ACTION": "Démarche possible — ",
    }
    for step in steps:
        refs = step["claim_refs"]
        text = step["text"]
        kind = step["kind"]
        if not refs or not all(ref in positions for ref in refs) or text.casefold() in seen:
            continue
        if settings.juris_explicit_coverage_enabled and kind == "EXPLANATION":
            # Suppress only literal restatements (spacing/case/final punctuation)
            # of a referenced proposition with the same citations. Never use
            # fuzzy similarity to erase a condition, exception or new action.
            def display_key(value: str) -> str:
                return " ".join(value.split()).casefold().rstrip(".!?")

            if any(
                display_key(text) == display_key(claims[positions[ref]]["text"])
                and set(step["source_ids"]) == {
                    claims[positions[ref]]["source_id"],
                    *claims[positions[ref]].get("premise_source_ids", ()),
                }
                for ref in refs
            ):
                continue
        seen.add(text.casefold())
        markers = " ".join(f"[source:{identifier}]" for identifier in step["source_ids"])
        if not markers:
            continue
        line = f"{text} {markers}"
        if kind == "QUESTION":
            if followup is None and text.endswith("?"):
                followup = line
        elif kind in prefixes:
            pos = max(positions[ref] for ref in refs)
            by_position.setdefault(pos, []).append(prefixes[kind] + line)

    paragraphs = []
    for index, claim in enumerate(claims):
        rendered, _ = _render_integrated_claims([claim])
        paragraphs.extend([rendered, *by_position.get(index, ())])
    if followup:
        paragraphs.append(followup)
    return "\n\n".join(paragraphs) + answer[len(original):]


_LODA_NUMBERED_ARTICLE_HEADING = re.compile(
    r"(?m)^[ \t]*Article[ \t]+(\d+(?:-\d+)*[A-Z]*)[ \t]*$"
)
_LODA_NUMBERED_ARTICLE_REFERENCE = re.compile(
    r"\b(?:articles?|art\.?)\s+(\d+(?:-\d+)*[A-Z]*)\b", re.IGNORECASE,
)
_LODA_AUTHORITY_REFERENCE = re.compile(
    r"\b(?:décret|decret|loi|arrêté|arrete|ordonnance|circulaire)\s+"
    r"(?:n[°o]\s*)?(\d{2,4}[-/]\d+[A-Za-z0-9./-]*)", re.IGNORECASE,
)


def _verified_loda_article_metadata(claim: dict, sources: list[dict]) -> list[dict]:
    """Recover a missing numeric article only from its own dated source and exact quote.

    This is internal validation metadata, never a new source or an applicability
    decision. Fail closed on ambiguous headings, cross-instrument references,
    amendment texts and excerpts that do not establish the cited article.
    """
    refs = {m.group(1).upper() for m in _LODA_NUMBERED_ARTICLE_REFERENCE.finditer(
        str(claim.get("text") or "")
    )}
    if len(refs) != 1:
        return []
    ref = next(iter(refs))
    matches = [s for s in sources if s.get("source_id") == claim.get("source_id")]
    if len(matches) != 1:
        return []
    source = matches[0]
    integrity = source.get("citation_integrity") or {}
    if (
        source.get("source_type") != "LEGIFRANCE_LODA"
        or source.get("source_status") != "OFFICIAL_TEXT_ID_VERIFIED"
        or integrity.get("valid") is not True
        or integrity.get("verification_scope") != "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT"
        or not source.get("official_number")
        or re.search(r"\b(?:modifiant|modification|abrogeant|rectificatif)\b",
                     str(source.get("title") or ""), re.IGNORECASE)
    ):
        return []
    authority_refs = {m.group(1) for m in _LODA_AUTHORITY_REFERENCE.finditer(
        str(claim.get("text") or "")
    )}
    if authority_refs - {str(source["official_number"])}:
        return []
    full = str(source.get("full_text") or "")
    quote = normalize_evidence_text(claim.get("quote"))
    if not full or len(quote) < 20:
        return []
    headings = list(_LODA_NUMBERED_ARTICLE_HEADING.finditer(full))
    matching_sections = []
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(full)
        section = full[heading.end():end]
        if quote in normalize_evidence_text(section):
            matching_sections.append(heading.group(1))
    if matching_sections != [ref] or sum(h.group(1) == ref for h in headings) != 1:
        return []
    return [{**source, "article": ref}]


_CITATION_DIAGNOSTIC_CODES = frozenset({
    "article", "authority", "case", "id", "missing_explicit_source_citation",
    "uncited_legal_claim_line", "reference_missing_from_structured_metadata",
    "structured_article_missing", "structured_authority_missing",
})


def _single_answer_citation_issues(
    answer: str, claim_sources: list[dict], *,
    reference_categories: set[str] | None = None,
) -> set[str]:
    """Check both independent registries for exactly this source binding."""
    allowed_refs = {source.get("article") for source in claim_sources if source.get("article")}
    allowed_authorities = {
        value for source in claim_sources
        for value in (source.get("official_number"), source.get("source_id"), source.get("case_number"))
        if value
    }
    issues = {
        issue.partition(":")[0]
        for issue in validate_answer_citations(answer, claim_sources)["invalid_references"]
    }
    if reference_categories is None:
        grounded = answer_references_are_grounded(answer, allowed_refs, allowed_authorities)
    else:
        missing_categories = answer_reference_issues(answer, allowed_refs, allowed_authorities)
        reference_categories.update(missing_categories)
        grounded = not missing_categories
    if not grounded:
        issues.add("reference_missing_from_structured_metadata")
    return issues


def _answer_citation_issues(
    answer: str, claim_sources: list[dict], *, validated_claims: list[dict] | None = None,
    diagnostics: list[tuple[int, tuple[str, ...]]] | None = None,
    reference_categories: set[str] | None = None,
) -> set[str]:
    claim_issues: set[str] = set()
    extra_metadata: list[dict] = []
    if validated_claims:
        # Never let an article recovered for one claim legitimize another.
        for index, claim in enumerate(validated_claims):
            # An unrelated retrieved article must not legitimize a citation
            # in this claim. Only the claim's source and verified dependency
            # sources can establish its explicit references.
            bound_ids = {claim.get("source_id"), *claim.get("premise_source_ids", ())}
            bound_sources = [source for source in claim_sources if source.get("source_id") in bound_ids]
            metadata = _verified_loda_article_metadata(claim, bound_sources)
            categories: set[str] | None = set() if diagnostics is not None else None
            individual = _single_answer_citation_issues(
                _render_integrated_claims([claim])[0], [*bound_sources, *metadata],
                reference_categories=categories,
            )
            claim_issues.update(individual)
            if diagnostics is not None and individual:
                safe = (individual | (categories or set())) & _CITATION_DIAGNOSTIC_CODES
                diagnostics.append((index, tuple(sorted(safe)) or ("other",)))
            extra_metadata.extend(metadata)
    return claim_issues | _single_answer_citation_issues(
        answer, [*claim_sources, *extra_metadata],
        reference_categories=reference_categories,
    )


def _answer_citations_grounded(
    answer: str, claim_sources: list[dict], *, validated_claims: list[dict] | None = None,
) -> bool:
    return not _answer_citation_issues(answer, claim_sources, validated_claims=validated_claims)


def _sources_cited_in_answer(answer: str, sources: list[dict]) -> list[dict]:
    """Return only source records explicitly cited by the validated answer."""
    cited_ids = set(re.findall(r"\[source:([^\]\s]+)\]", str(answer or "")))
    if not cited_ids:
        return []
    return [
        source for source in sources
        if isinstance(source, dict) and str(source.get("source_id") or "") in cited_ids
    ]


def _citation_is_valid(source: dict) -> bool:
    if not isinstance(source, dict):
        return False
    integrity = source.get("citation_integrity")
    return isinstance(integrity, dict) and integrity.get("valid") is True


def _fallback_sources_for_display(sources: list[dict], limit: int = 3) -> list[dict]:
    """Display relevant retrieval leads without promoting them to legal evidence.

    Snapshots, repealed versions and sources with incomplete temporal/citation
    validation may be shown as unverified leads, but remain excluded from AI
    evidence and legal claims. Only explicitly irrelevant sources are suppressed.
    """
    if not isinstance(sources, list) or limit < 1:
        return []
    selected = []
    seen = set()
    # Stable ranking: explicit direct relevance precedes unclassified leads.
    # Never infer legal applicability from relevance alone.
    ranked = sorted(
        (source for source in sources if isinstance(source, dict)),
        key=lambda source: (
            source.get("semantic_relevance") != "DIRECT",
            source.get("research_axis_relevant") is not True,
        ),
    )
    for source in ranked:
        if not isinstance(source, dict):
            continue
        if (
            source.get("public_service_scope") == "OUT_OF_SCOPE_MILITARY"
            or source.get("semantic_relevance") == "IRRELEVANT"
            or source.get("research_axis_relevant") is False
            or source.get("topic_relevant") is False
            or source.get("ihts_relevant") is False
        ):
            continue
        source_id = str(source.get("source_id") or "")
        identity = source_id or str(source.get("title") or "")
        if identity and identity in seen:
            continue
        if identity:
            seen.add(identity)
        selected.append(source)
        if len(selected) >= limit:
            break
    return selected

def _live_code_citation_is_valid(source: dict) -> bool:
    text = source.get("text")
    if not source.get("source_id") or not isinstance(text, str) or not text.strip():
        return False
    if len(text.strip()) >= 80:
        return True
    payload = source.get("raw_version_payload")
    official_id = source.get("official_source_id")
    return (
        source.get("official_source") is True
        and isinstance(official_id, str)
        and bool(re.fullmatch(r"LEGIARTI\d{12}", official_id))
        and isinstance(payload, dict)
        and payload.get("api_method") == "/consult/getArticle"
        and payload.get("matching_consulted_id") == official_id
        and bool(source.get("requested_effective_date"))
        and payload.get("requested_date") == source.get("requested_effective_date")
    )


def _is_private_test_source(source: dict) -> bool:
    return bool(source.get("private_test_only") or _source_metadata(source).get("private_test_only"))


def _private_bip_cards(rows, axes, target, *, authorized=False, question="", agent_status=None,
                       reference_passages=None, passage_priorities=False):
    """Literal founder-only excerpts; optionally retain longer, local-only reference passages."""
    if authorized is not True or target != "FPT":
        return []
    cards = []
    reference_by_card = {}
    # Keep every literal candidate until ranking, not the first hit per document.
    question_topics = _matched_topic_families(question)
    for batch in rows:
        for item in batch:
            metadata = _source_metadata(item)
            identifier = str(item.get("source_id") or "")
            if (
                not identifier.startswith("BIP:")
                or metadata.get("private_test_only") is not True
                or item.get("source_key") != "CIG_PETITE_COURONNE"
                or item.get("content_kind") != "FULL_TEXT"
                or not _citation_is_valid(item)
                or (item.get("citation_integrity") or {}).get("text_hash_verified") is not True
                or not _source_relevant_for_target(axes, item, target)
            ):
                continue
            title = str(item.get("title") or "")
            title_topics = _matched_topic_families(title)
            # A broad search axis must not restore a guide explicitly devoted
            # to another topic or a different declared employment status.
            if question_topics and title_topics and not is_topic_relevant_source(
                question, {"title": title}, target_versant=target,
            ):
                continue
            if (agent_status in {"TITULAIRE_EXPLICIT", "STAGIAIRE_EXPLICIT"}
                    and "CONTRACTUAL_STATUS" in title_topics
                    and "CONTRACTUAL_STATUS" not in question_topics
                    and "fonctionnaire" not in _fold(title)):
                continue
            excerpt = " ".join(str(item.get("excerpt") or "").split())
            full = " ".join(str(item.get("full_text") or "").split())
            # Page labels are generated by retrieval, not part of the PDF text.
            excerpt = re.sub(r"^Page \d+:\s*", "", excerpt)
            page_passage = excerpt.split(" Page ", 1)[0].strip()
            excerpt = page_passage[:400].strip()
            if len(excerpt) < 30 or excerpt not in full:
                continue
            # A broad lexical axis may retrieve a guide with no direct topic
            # evidence. Require overlap in the actual title or displayed passage,
            # not a distant occurrence in the full private PDF. Unknown-topic
            # questions retain the existing recall path.
            if question_topics and not question_topics.intersection(
                title_topics | _matched_topic_families(excerpt)
            ):
                continue
            if passage_priorities and not question_topics.intersection(title_topics) and not any(
                _passage_supports_research_point(point, excerpt) for point in axes
            ):
                continue
            cards.append({
                "_document_identity": identifier,
                "source_type": "INSTITUTIONAL_GUIDANCE",
                "source_id": corpus_version_citation_id(identifier, item.get("version_id")),
                "title": str(item.get("title") or "Fiche BIP")[:200],
                "excerpt": excerpt, "page_start": item.get("page_start"),
                "page_end": item.get("page_start"),
                "reference_role": "FOUNDER_PRIVATE_DOCUMENTARY_ONLY",
                "claim_eligible": False, "analysis_eligible": False,
                "private_test_only": True,
            })
            if reference_passages is not None:
                # The longer passage is used only for public reference extraction.
                # It is never attached to a returned card, log or provider payload.
                longer = page_passage[:1600].strip()
                if len(page_passage) > 1600 and " " in longer:
                    longer = longer.rsplit(" ", 1)[0]
                reference_by_card[id(cards[-1])] = longer if longer in full else excerpt
    ranked = rerank_legal_evidence_sources(cards, question=question or " ".join(axes),
                                         research_axes=axes)
    selected, seen = [], set()
    for card in ranked:
        identity = card.pop("_document_identity")
        if identity in seen:
            continue
        seen.add(identity)
        selected.append(card)
        if reference_passages is not None:
            reference_passages.append(reference_by_card.get(id(card), card["excerpt"]))
        if len(selected) == 3:
            break
    return selected


def _bip_reference_leads(cards: list[dict]) -> tuple[list[str], list[str]]:
    """Extract public legal identifiers locally, never transmit private prose."""
    articles, instruments = [], []
    for card in cards:
        passage = str(card.get("excerpt") or "")
        # Bare L/R/D article references are ambiguous across codes. Require
        # an explicit CGFP marker in the same bounded passage.
        if re.search(r"\bCGFP\b|code général de la fonction publique", passage, re.I):
            for match in re.finditer(r"\b([LRD])\.?\s*(\d{3,4}-\d+(?:-\d+)*)\b", passage, re.I):
                articles.append(f"article {match[1].upper()}{match[2]}")
        for match in re.finditer(
            r"\b(décret|decret|loi|ordonnance|arrêté|arrete)\s+(?:n\s*[°ºo]\s*)?(\d{2,4}-\d{1,5})\b",
            passage, re.I,
        ):
            kind = match[1].lower().replace("decret", "décret").replace("arrete", "arrêté")
            instruments.append(f"{kind} {match[2]}")
    return list(dict.fromkeys(articles))[:3], list(dict.fromkeys(instruments))[:3]


def _private_bip_public_leads(passages: list[str]) -> tuple[list[str], list[str]]:
    """Only explicit public identifiers; never infer a code from a distant marker.

    A guide can mention the CGFP, the labour code and other codes on one page.
    The longer private passage may therefore supply a CGFP lookup only when
    the article is explicitly associated with that code.
    """
    code = r"\b(?:CGFP|code général de la fonction publique)\b"
    article = r"\b([LRD])\.?\s*(\d{3,4}-\d+(?:-\d+)*[A-Z]?)\b"
    before = code + r"[\s,:;–-]*(?:articles?\s+|art\.\s*)?" + article
    after = article + r"\s+(?:du|de ce)\s+" + code
    articles, instruments = [], []
    for passage in passages[:3]:
        bounded = passage[:1600]
        matches = sorted(
            [*re.finditer(before, bounded, re.I), *re.finditer(after, bounded, re.I)],
            key=lambda match: match.start(),
        )
        articles.extend(f"article {match[1].upper()}{match[2].upper()}" for match in matches)
        _, numbered_instruments = _bip_reference_leads([{"excerpt": bounded}])
        instruments.extend(numbered_instruments)
    return list(dict.fromkeys(articles))[:3], list(dict.fromkeys(instruments))[:3]


def _merge_bip_public_leads(public: list[str], private: list[str]) -> list[str]:
    """Reserve one useful BIP lead within the existing three-reference cap."""
    return list(dict.fromkeys([*private[:1], *public, *private[1:]]))[:3]


def _linked_cgfp_queries(rows, axes, target, searched):
    """One local hop from a verified CGFP article. Links are discovery hints."""
    prefix = "Code général de la fonction publique — article "
    seen = set(searched)
    for batch in rows:
        for record in batch:
            seen.add(record.get("title"))
    queries = []
    for batch in rows:
        for record in batch:
            if (not str(record.get("title") or "").startswith(prefix)
                    or _is_private_test_source(record)
                    or not is_verified_stored_normative_version(record)
                    or not _source_relevant_for_target(axes, record, target)):
                continue
            excerpt = str(record.get("excerpt") or "")[:2500]
            # In mixed-code passages only individually attributed CGFP links
            # are safe discovery hints; do not infer ownership of bare links.
            pattern = r"\barticle\s+([LRD])\.?\s*(\d{3}-\d+(?:-\d+)*)\b"
            if re.search(r"\bcode\b", excerpt, re.I):
                pattern += r"\s+du\s+code général de la fonction publique\b"
            for match in re.finditer(pattern, excerpt, re.I):
                query = f"{prefix}{match[1].upper()}{match[2]}"
                if query not in seen:
                    queries.append(query)
                    seen.add(query)
                    if len(queries) == 2:
                        return queries
    return queries


def _is_exact_neon_link(query: str) -> bool:
    """Only identities supported by the exact indexed reader, not topical leads."""
    return isinstance(query, str) and bool(re.fullmatch(
        r"LEGIARTI\d{12}|Code général de la fonction publique — article [LDR]\d+(?:-\d+)*[A-Z]?",
        query.strip(), re.I,
    ))


def _prioritize_neon_links(links: list[str], limit: int = 2) -> list[str]:
    """Stable exact-first order without changing eligibility or the lookup cap."""
    unique = list(dict.fromkeys(links))
    return sorted(unique, key=lambda query: not _is_exact_neon_link(query))[:limit]


def _legal_graph_queries(rows, axes, target, searched=(), *, allow_fragmented=False):
    """Build only from relevant national corpus results; existing RLS is unchanged."""
    candidates = (
        item for batch in rows for item in batch
        if isinstance(item, dict) and not _is_private_test_source(item)
        and _citation_is_valid(item) and _source_relevant_for_target(axes, item, target)
    )
    edges = build_reference_graph(candidates, allow_fragmented=allow_fragmented)
    return graph_queries(edges, searched=searched)


def _corpus_reference_leads(rows, axes, target, private_cards=()):
    """Use relevant, hash-bound passages from all accessible national collections."""
    passages = list(private_cards)
    seen_passages = set()
    for batch in rows:
        for item in batch:
            identifier = item.get("source_id")
            if (
                not identifier or _is_private_test_source(item)
                or item.get("content_kind") != "FULL_TEXT"
                or not _citation_is_valid(item)
                or (item.get("citation_integrity") or {}).get("text_hash_verified") is not True
                or not _source_relevant_for_target(axes, item, target)
            ):
                continue
            excerpt = item.get("excerpt")
            if isinstance(excerpt, str) and excerpt.strip():
                # The same document/version can supply different relevant pages.
                # Deduplicate the bounded literal passage, not the document ID.
                passage = excerpt[:2500]
                key = (identifier, passage)
                if key in seen_passages:
                    continue
                seen_passages.add(key)
                passages.append({"excerpt": passage})
    return _bip_reference_leads(passages)


def _is_public_documentary_source(source: dict) -> bool:
    if _is_private_test_source(source) or source.get("content_kind") == "METADATA":
        return False
    source_type = source.get("source_type")
    if (
        is_verified_stored_normative_version(source)
        or (source.get("temporal_status") == "TEMPORAL_SCOPE_INCOMPLETE"
            and source.get("version_status") in {"IN_FORCE", "UNKNOWN"}
            and is_verified_stored_normative_text(source))
    ) or source_type in {
        "LEGIFRANCE_API", "LEGIFRANCE_LODA", "LEGIFRANCE_CETAT_FULL_TEXT", "CGFP_SNAPSHOT",
    }:
        return True
    # Reuse the already imported open public collections for documentary
    # excerpts, not as a substitute for claim or applicability validation.
    if (
        source.get("content_kind") != "FULL_TEXT"
        or source.get("source_registry_status") != "VERIFIED"
        or source.get("source_full_text_ingestion_allowed") is not True
        or (source.get("citation_integrity") or {}).get("text_hash_verified") is not True
    ):
        return False
    if source_type == "SERVICE_PUBLIC_PART":
        return (
            source.get("source_key") == "SERVICE_PUBLIC_DATA"
            and source.get("source_license_name") == "Licence Ouverte / Open Licence"
            and source.get("reference_role") == "NON_NORMATIVE_CONTEXT_ONLY"
        )
    if source_type == "OTHER_OFFICIAL":
        return (
            source.get("source_key") == "JUSTICE_ADMIN_OPEN_DATA"
            and source.get("source_license_name") == "Licence Ouverte 2.0"
            and source.get("source_status") == "OFFICIAL_XML_IMPORTED"
            and source.get("document_kind") == "ADMIN_CASELAW"
        )
    return False


def _align_public_display_excerpt(source: dict, quote: str) -> None:
    """Display-only alignment; keep anchor/review contracts and full-text proof."""
    if not quote or not _is_public_documentary_source(source):
        return
    full_text = str(source.get("full_text") or source.get("text") or "")
    if quote not in " ".join(full_text.split()):
        return
    # Exact-quote display remains required by the existing anchor and review
    # contracts. Windowing is opt-in with the existing coverage experiment.
    if (settings.juris_explicit_coverage_enabled and _citation_is_valid(source)
            and not settings.juris_public_evidence_anchors_enabled
            and not settings.juris_structured_dossier_review_enabled
            and not settings.juris_union_dossier_workspace_enabled):
        window = literal_display_window(full_text, quote, excerpt=source.get("excerpt") or "")
        if window:
            source["excerpt"] = window
            return
    source["excerpt"] = quote


def _annotate_public_evidence_anchors(sources: list[dict], supporting_quotes: dict[str, str]) -> dict[str, int]:
    """Optional observation on displayed, already-validated public evidence.

    Never affects admissibility, answer status or citations. Only the exact
    displayed excerpt can acquire offsets, and only in its own stored version.
    No private texts, model calls, database access or raw-text telemetry.
    """
    counts: Counter[str] = Counter()
    identities = Counter(source.get("source_id") for source in sources)
    for source in sources:
        identifier = source.get("source_id")
        if not isinstance(identifier, str) or identifier not in supporting_quotes:
            continue
        if identities[identifier] != 1:
            counts["AMBIGUOUS_SOURCE"] += 1
            continue
        if (
            _is_private_test_source(source)
            or source.get("source_key") not in {"DILA_LEGI_OPEN_DATA", "JUSTICE_ADMIN_OPEN_DATA"}
            or not _is_public_documentary_source(source)
            or not _citation_is_valid(source)
            or (source.get("citation_integrity") or {}).get("text_hash_verified") is not True
            or source.get("content_kind") != "FULL_TEXT"
            or not source.get("version_id")
        ):
            continue
        quote = supporting_quotes[identifier]
        if source.get("excerpt") != quote:
            counts["DISPLAYED_QUOTE_DIFFERENT"] += 1
            continue
        result = locate_literal_evidence(
            source.get("full_text"), quote, expected_sha256=source.get("text_sha256"),
        )
        counts[result["status"]] += 1
        if result["status"] == "LITERAL_ANCHOR":
            source["evidence_anchor"] = {
                **result,
                "scope": "DISPLAYED_EXCERPT_IN_STORED_TEXT",
                "version_id": str(source["version_id"]),
            }
    return dict(counts)


def _public_claim_review_links(answer: str, claims: list[dict], sources: list[dict]) -> list[dict]:
    """Record only exact locations of final rendered propositions and public refs.

    The stored answer already contains the proposition. Do not copy its text,
    quotes, user facts or private pieces into this supplementary metadata.
    This is a review index, not a new verification or a legal strategy.
    """
    by_id = {}
    for source in sources:
        identifier = source.get("source_id")
        if isinstance(identifier, str):
            by_id.setdefault(identifier, []).append(source)
    rows = []
    for claim in claims[:12]:
        identifiers = [claim["source_id"], *claim.get("premise_source_ids", ())]
        if not identifiers or len(identifiers) != len(set(identifiers)):
            continue
        records = []
        for identifier in identifiers:
            candidates = by_id.get(identifier, [])
            if len(candidates) != 1:
                break
            source = candidates[0]
            if (
                _is_private_test_source(source)
                or source.get("source_key") not in {"DILA_LEGI_OPEN_DATA", "JUSTICE_ADMIN_OPEN_DATA"}
                or not _is_public_documentary_source(source)
                or not _citation_is_valid(source)
                or source.get("claim_eligible") is False
                or not source.get("version_id")
                or (source.get("citation_integrity") or {}).get("text_hash_verified") is not True
            ):
                break
            records.append(source)
        if len(records) != len(identifiers):
            continue
        rendered, _ = _render_integrated_claims([claim])
        start = answer.find(rendered) if rendered else -1
        if start < 0 or answer.find(rendered, start + 1) >= 0:
            continue
        row = {
            "start": start, "end": start + len(rendered),
            "source_ids": identifiers,
            "displayed_excerpt_matches_quote": records[0].get("excerpt") == claim.get("quote"),
        }
        role = claim.get("defense_role")
        if isinstance(role, str) and role in ("MOYEN", "OBJECTION_POSSIBLE", "REPONSE_POSSIBLE"):
            row["defense_role"] = role
        # Record only offsets into the existing proposition. The condition was
        # preserved by evidence validation; do not infer facts or copy text
        # into metadata. A missing or ambiguous prefix produces no index.
        condition = claim.get("condition")
        if isinstance(condition, str) and 6 <= len(condition) <= 350:
            prefix = _defense_claim_prefix(claim) + "Hypothèse conditionnelle — Si "
            if rendered.startswith(prefix + condition + ", "):
                condition_start = start + len(prefix)
                row["condition_span"] = {
                    "start": condition_start, "end": condition_start + len(condition),
                }
        rows.append(row)
    return rows


def _case_law_relevant_excerpt(
    full_text: str, question: str, research_axes: list[str],
) -> str:
    """Select a continuous passage from a long decision using existing evidence ranking.

    This selects text, not the outcome or legal applicability of the case.
    The full decision remains available for beginning/end context and quotation checks.
    """
    if len(full_text) <= 12000:
        return full_text
    passages = split_text(full_text, size=5000, overlap=600)
    ranked = rerank_legal_evidence_sources(
        [{"excerpt": passage} for passage in passages],
        question=question, research_axes=research_axes,
    )
    return ranked[0]["excerpt"] if ranked else full_text[:5000]


def _documentary_excerpt(source: dict) -> str | None:
    excerpt = source.get("excerpt")
    if (
        _is_public_documentary_source(source)
        and source.get("semantic_relevance") == "DIRECT"
        and _citation_is_valid(source)
        and isinstance(excerpt, str)
        and excerpt.strip()
    ):
        return excerpt[:400]
    return None


def _documentary_source_cards(sources: list[dict], *, limit: int = 3) -> list[dict]:
    selected = _fallback_sources_for_display([
        source for source in sources if not _is_private_test_source(source)
    ], limit=limit)
    cards = []
    for source in selected:
        card = {
            key: value for key, value in source.items()
            if key not in {
                "full_text", "text", "analysis_excerpt", "raw_metadata", "raw_payload",
                "raw_version_payload", "legal_assurance",
            }
        }
        excerpt = _documentary_excerpt(source)
        original_excerpt = source.get("excerpt")
        card.update(
            excerpt=excerpt,
            excerpt_truncated=bool(source.get("excerpt_truncated") or (
                isinstance(original_excerpt, str) and excerpt is not None
                and len(excerpt) < len(original_excerpt)
            )),
            # Preserve the earlier scope/claim gate for diagnosis only. A
            # documentary card never proves that an assertion was validated.
            pre_fallback_claim_eligible=source.get("claim_eligible"),
            pre_fallback_analysis_eligible=source.get("analysis_eligible"),
            reference_role="DOCUMENTARY_LEAD_ONLY",
            analysis_eligible=False,
            claim_eligible=False,
        )
        cards.append(card)
    return cards


def _recover_documentary_passage(source: dict) -> tuple[str, bool]:
    """Recover a continuous quotation, never concatenate separated provisions.

    PISTE joins selected nonadjacent passages with ' … '. Each component must
    match the consulted full text. A single recovered fragment is incomplete
    documentary context, not a new validated legal claim.
    """
    raw_full = str(source.get("full_text") or source.get("text") or "")
    full = " ".join(raw_full.split())
    raw_excerpt = str(source.get("excerpt") or "")
    passage = " ".join(raw_excerpt.split())
    analysis = " ".join(str(source.get("analysis_excerpt") or "").split())
    if len(passage) >= 30 and passage in full:
        if passage in analysis and analysis in full:
            passage = analysis
        if source.get("source_type") == "LEGIFRANCE_LODA":
            # Expand a unique, already grounded passage to its actual article
            # boundaries when the complete article fits the display budget.
            # No inference of article numbers or boundaries from prose.
            headings = list(re.finditer(
                r"(?im)^[ \t]*Article[ \t]+\d+(?:-\d+)*[A-Z]*[ \t]*$", raw_full,
            ))
            articles = [
                " ".join(raw_full[h.start():n.start()].split())
                for h, n in zip(headings, headings[1:])
            ]
            matches = [article for article in articles if passage in article]
            if len(matches) == 1 and len(matches[0]) <= 900:
                return matches[0], False
        return passage, False
    integrity = source.get("citation_integrity") or {}
    if (
        integrity.get("text_hash_verified") is True
        and source.get("source_type") in {"LEGIFRANCE_LEGI", "LEGIFRANCE_LODA", "SERVICE_PUBLIC_PART", "OTHER_OFFICIAL"}
        and "\n\n" in raw_excerpt
    ):
        # Neon may concatenate two ranked, overlapping/non-adjacent chunks
        # with a blank line. Reconstruct the existing chunk boundaries from
        # the hash-checked version and match the actual stored selection.
        # Keep the first ranked chunk only, never glue separate rules together.
        chunks = split_text(raw_full)
        known = set(chunks)
        for chunk in chunks:
            prefix = chunk + "\n\n"
            if raw_excerpt.startswith(prefix) and raw_excerpt[len(prefix):] in known:
                literal = " ".join(chunk.split())
                if len(literal) >= 30 and literal in full:
                    return literal, True
    if source.get("source_type") != "LEGIFRANCE_LODA" or " … " not in passage:
        return "", False
    fragments = [part.strip() for part in passage.split(" … ")]
    if not all(part and part in full for part in fragments):
        return "", False
    # Prefer the complete continuous interval when it is small. Otherwise
    # retain one complete sentence/paragraph, clearly marked incomplete.
    start = full.find(fragments[0])
    end = start + len(fragments[0])
    for fragment in fragments[1:]:
        pos = full.find(fragment, end)
        if pos < 0:
            return "", False
        end = pos + len(fragment)
    if 30 <= end - start <= 1800:
        return full[start:end], True
    complete = [part for part in fragments if len(part) >= 30 and part.endswith((".", ";"))]
    return (max(complete, key=len), True) if complete else ("", False)


def _documentary_passage_relevance(source, passage):
    if settings.juris_targeted_piste_enabled and source.get("public_service_scope") in {"FPT", "FPT_REFERENCE"}:
        # A verified version proves provenance, not that the displayed text answers a need.
        display = passage[:900].rsplit(" ", 1)[0] if len(passage) > 900 else passage
        if source.get("semantic_relevance") == "CONTEXTUAL" or not any(
            _passage_supports_research_point(point, display) for point in source.get("research_axis_matches") or ()
        ):
            return "CONTEXTUAL"
    return "DIRECT"


def _verified_documentary_candidates(sources: list[dict], *, request_id: str | None = None) -> list[dict]:
    """Keep the original normative eligibility gates for literal public evidence."""
    candidates = []
    exclusions: Counter[str] = Counter()
    for source in sources:
        if source.get("source_type") not in {"LEGIFRANCE_API", "LEGIFRANCE_LODA", "LEGIFRANCE_LEGI"} or not _is_public_documentary_source(source):
            exclusions["outside_normative_public_pool"] += 1
            continue
        if (
            (source.get("source_type") == "LEGIFRANCE_LEGI" and not is_verified_stored_normative_version(source))
            or not _citation_is_valid(source)
            or source.get("analysis_eligible") is not True
            or source.get("claim_eligible") is not True
            or source.get("research_axis_relevant") is not True
            or source.get("semantic_relevance") in {"IRRELEVANT", "UNRELATED", "BLOCKED_BY_TOPIC_GUARD"}
            or not (
                is_verified_stored_normative_version(source)
                or source.get("applicability_verified_for_date") is True
                or (
                    source.get("temporal_status") == "VERSION_RETRIEVED_AT_REQUESTED_DATE"
                    and source.get("version_status") == "IN_FORCE"
                    and (source.get("citation_integrity") or {}).get("verification_scope")
                        in {"PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT", "PISTE_ARTICLE_DATE_CONSULT_ID_AND_FULL_TEXT"}
                    and bool(source.get("requested_effective_date"))
                )
            )
            or source.get("temporal_status") == "TEMPORAL_SCOPE_INCOMPLETE"
            or not _ai_source_temporally_eligible(source)
            or not _can_ground_claim(source)
        ):
            reason = _verified_source_exclusion_reason(source) or (
                "research_axis_not_confirmed" if source.get("research_axis_relevant") is not True else
                "claim_not_confirmed" if source.get("claim_eligible") is not True else
                "scope_not_confirmed" if source.get("analysis_eligible") is not True else
                "documentary_applicability_unproven"
            )
            exclusions[reason] += 1
            if request_id:
                _log_source_exclusion(request_id, "documentary_pool", source, reason)
            continue
        passage, recovered = _recover_documentary_passage(source)
        if passage:
            candidates.append({**source, "excerpt": passage, "semantic_relevance": _documentary_passage_relevance(source, passage),
                               "excerpt_truncated": bool(recovered or source.get("excerpt_truncated"))})
        else:
            exclusions["documentary_excerpt_not_contiguous"] += 1
            if request_id:
                _log_source_exclusion(request_id, "documentary_pool", source, "documentary_excerpt_not_contiguous")
    if request_id:
        logger.warning("JURIS_DOCUMENTARY_POOL_DIAGNOSTICS request_id=%s admitted=%d excluded=%s",
                       request_id, len(candidates), dict(exclusions))
    return candidates


def _verified_documentary_excerpts(sources: list[dict], question: str, axes: list[str]) -> list[dict]:
    selected = rerank_legal_evidence_sources(
        _verified_documentary_candidates(sources), question=question, research_axes=axes,
    )
    # Deduplicate before applying the display budget, not after. Repeated
    # retrieval hits for one reference must not consume multiple slots.
    # Keep the best-ranked admitted record without merging unverified axes
    # or excerpts from different retrieval hits.
    unique = []
    seen = set()
    for source in selected:
        identity = str(source.get("source_id") or source.get("title") or "")
        if identity and identity in seen:
            continue
        if identity:
            seen.add(identity)
        unique.append(source)
    # Preserve independent research axes before spending the three display
    # slots on multiple articles covering the same part of a complex question.
    selected = _bound_generation_sources(unique, axes, limit=3)
    cards = _documentary_source_cards(selected)
    by_id = {}
    for source in selected:
        # Match the first retained record, as the display deduplication does.
        by_id.setdefault(source.get("source_id"), source)
    for card in cards:
        original = by_id.get(card.get("source_id"), {})
        passage = original.get("excerpt")
        if isinstance(passage, str) and passage:
            # Unlike a generic discovery lead, this passage has already passed
            # literal matching and version checks. Keep more of its context.
            bounded = passage[:900]
            if len(passage) > 900 and " " in bounded:
                bounded = bounded.rsplit(" ", 1)[0]
            card["excerpt"] = bounded
            card["excerpt_truncated"] = bool(
                original.get("excerpt_truncated") or len(bounded) < len(passage)
            )
    return cards



def _literal_complementary_documentary_cards(
    sources: list[dict], literal_sources: list[dict], question: str, axes: list[str],
    *, limit: int | None = None, passage_priorities: bool = False,
) -> list[dict]:
    """Retain independently relevant, date-checked passages for uncovered parts.

    The additional cards are consultation leads, not validated legal claims.
    Keep the existing three-card documentary budget and never discard a literal
    rule to make room for a supplemental reference.
    """
    budget = 3 - len(literal_sources) if limit is None else limit
    if budget <= 0:
        return []
    covered_ids = {source.get("source_id") for source in literal_sources}
    covered_axes = {
        axis for source in literal_sources for axis in (source.get("research_axis_matches") or ())
    } if limit is None else set()
    uncovered = set(axes) - covered_axes
    if not uncovered:
        return []
    candidates = [
        source for source in sources
        if source.get("source_id") and source.get("source_id") not in covered_ids
        and uncovered.intersection(source.get("research_axis_matches") or ())
    ]
    if settings.juris_explicit_coverage_enabled and passage_priorities:
        # Screen before the three-card shortlist, not just after it. Use only
        # the same literal excerpt budget that the response will display.
        candidates = [
            source for source in candidates
            if any(_passage_supports_research_point(point, (source.get("excerpt") or "")[:900])
                   for point in uncovered.intersection(source.get("research_axis_matches") or ()))
        ]
    cards = _verified_documentary_excerpts(
        candidates, question, [axis for axis in axes if axis in uncovered],
    )
    selected = []
    for card in cards:
        matches = uncovered.intersection(card.get("research_axis_matches") or ())
        if passage_priorities:
            matches = {point for point in matches if _passage_supports_research_point(point, card.get("excerpt") or "")}
        if not matches or card.get("source_id") in covered_ids:
            continue
        selected.append(card)
        covered_ids.add(card.get("source_id"))
        uncovered.difference_update(matches)
        if len(selected) >= budget:
            break
    return selected


def _documentary_context_leads(
    sources: list[dict], *, limit: int = 3, axes: list[str] | None = None,
    covered_ids=(), covered_axes=(), require_direct: bool = False, passage_priorities: bool = False,
) -> list[dict]:
    """Show usable public quotations after failed synthesis without certifying legal effect.

    The stricter normative pool and all claim-validation gates remain intact.
    Guidance and decisions are contextual leads only, never statutory rules.
    """
    if limit <= 0:
        return []
    cards = []
    already_covered = set(covered_ids)
    for source in sources:
        if (not _is_public_documentary_source(source)
                or not source.get("source_id")
                or source.get("source_id") in already_covered
                or not _citation_is_valid(source)
                or source.get("research_axis_relevant") is not True
                or source.get("analysis_eligible") is False
                or source.get("semantic_relevance") in {"IRRELEVANT", "UNRELATED", "BLOCKED_BY_TOPIC_GUARD"}
                or (require_direct and source.get("semantic_relevance") != "DIRECT")
                or source.get("version_status") in {"REPEALED", "ABROGATED", "NOT_YET_IN_FORCE"}
                or source.get("topic_relevant") is False
                or source.get("ihts_relevant") is False):
            continue
        passage, recovered = _recover_documentary_passage(source)
        if not passage:
            continue
        if passage_priorities and axes and source.get("semantic_relevance") != "DIRECT" and not any(
            _passage_supports_research_point(point, passage[:900]) for point in axes
        ):
            continue
        result = _documentary_source_cards([source], limit=1)
        if not result:
            continue
        card = result[0]
        bounded = passage[:900]
        if len(passage) > 900 and " " in bounded:
            bounded = bounded.rsplit(" ", 1)[0]
        card.update(excerpt=bounded,
                    excerpt_truncated=bool(source.get("excerpt_truncated") or recovered or len(bounded) < len(passage)),
                    reference_role="DOCUMENTARY_LEAD_ONLY", analysis_eligible=False, claim_eligible=False)
        cards.append(card)
    # Fill remaining slots by independent legal axes, not duplicate hits or
    # the provider's context budget. This is coverage of research leads,
    # never proof of a rule's applicability or a claim.
    remaining = set(axes or ()) - set(covered_axes)
    chosen = []
    while cards and len(chosen) < limit:
        index = max(range(len(cards)), key=lambda i: (
            len(remaining.intersection(cards[i].get("research_axis_matches") or ())),
            cards[i].get("pre_fallback_claim_eligible") is True,
            cards[i].get("semantic_relevance") == "DIRECT",
            -i,
        ))
        card = cards.pop(index)
        chosen.append(card)
        # Deduplicate only after ranking: an earlier hit for this identity
        # may cover fewer uncovered axes or have weaker relevance.
        cards = [other for other in cards if other.get("source_id") != card.get("source_id")]
        remaining.difference_update(card.get("research_axis_matches") or ())
    return chosen


def _temporal_documentary_cards(
    sources: list[dict], axes: list[str], *, limit: int = 3,
    covered_ids=(), covered_axes=(),
) -> list[dict]:
    """Retain authentic relevant normative passages when only the date is unconfirmed.

    Never convert these cards to claim evidence or assert applicability.
    The existing scope, topic, integrity and literal-passage checks still apply.
    """
    candidates = [
        source for source in sources
        if source.get("source_type") in {"LEGIFRANCE_LEGI", "LEGIFRANCE_LODA", "LEGIFRANCE_API"}
        and source.get("document_kind") in {"CODE", "LAW", "ORDONNANCE", "DECREE", "ORDER"}
        and source.get("temporal_status") == "TEMPORAL_SCOPE_INCOMPLETE"
        and source.get("version_status") in {"IN_FORCE", "UNKNOWN"}
        and source.get("analysis_eligible") is True
        and source.get("official_source") is True
    ]
    cards = _documentary_context_leads(
        candidates, limit=limit, axes=axes, covered_ids=covered_ids, covered_axes=covered_axes,
    )
    for card in cards:
        card["temporal_explanation"] = (
            "Texte officiel consulté ; son applicabilité à la date recherchée "
            "reste à confirmer. Ce passage ne constitue pas une conclusion juridique."
        )
    return cards


def _mechanism_guidance(request, documentary_pool: list[dict], *, effective_date: date) -> str:
    """Optional checklist, never additional claim evidence or a source of deadlines."""
    from pathlib import Path
    if not settings.juris_mechanism_cards_enabled or request.public_service != "FPT":
        return ""
    verified_ids = {
        str(source.get("source_version_id")) for source in documentary_pool
        if str(source.get("requested_effective_date") or source.get("effective_date_requested") or "") == effective_date.isoformat()
        and source.get("source_version_id")
    }
    if not verified_ids or request.query_embedding is None:
        return ""
    directory = Path(__file__).resolve().parent.parent / "data" / "mechanism_cards"
    try:
        cards = load_cards(directory)
        matches = match_validated_cards(cards, request.query_embedding, request.query_embedding_model,
                                        verified_ids, today=effective_date)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        logger.warning("JURIS_MECHANISM_CARDS_UNAVAILABLE error_type=%s", type(exc).__name__)
        return ""
    return "\n\n" + render_card_guidance(matches[0]) if matches else ""


def _exact_documentary_sources(
    sources: list[dict], leads: list[tuple], question: str, public_service: str, requested_date: date,
) -> dict[str, dict]:
    """Keep exact, independently screened articles across relevance and ranking."""
    exact_sources = {}
    for source in sources:
        if source.get("requested_effective_date") != requested_date.isoformat():
            continue
        if not any(source.get("official_number") == lead[1] for lead in leads):
            continue
        if not source.get("source_id") or _semantic_hard_topic_exclusion(question, source, public_service):
            continue
        for lead in leads:
            passage = exact_documentary_rule_passage(source, lead)
            if not passage:
                continue
            article = {**source, "excerpt": passage, "research_axis_relevant": True}
            candidates = _verified_documentary_candidates([article])
            if candidates:
                exact_sources[source["source_id"]] = candidates[0]
            break
    return exact_sources


def _literal_documentary_answer(sources: list[dict], question: str, public_service: str, *, requested_date: date | None = None) -> tuple[str, list[dict]] | None:
    """Answer only the identified legal aspect using the actual verified article.
    
    No model interpretation, no promotion of unverified hits and no assertion
    about the user's individual entitlement.
    """
    leads = documentary_rule_leads(question, public_service)
    if not leads:
        return None
    candidates = _verified_documentary_candidates(sources)
    if requested_date is not None:
        candidates = [s for s in candidates if str(s.get("requested_effective_date") or "") == requested_date.isoformat()]
    cards = []
    lines = ["Règles officielles directement pertinentes (restitution documentaire sans synthèse IA) :"]
    used_leads = []
    for lead in leads:
        for source in candidates:
            passage = exact_documentary_rule_passage(source, lead)
            if not passage or not source.get("source_id"):
                continue
            card = _documentary_source_cards([source], limit=1)[0]
            card.update(excerpt=passage, reference_role="VERIFIED_LITERAL_RULE",
                        excerpt_truncated=bool(source.get("excerpt_truncated")),
                        claim_eligible=True, analysis_eligible=True)
            cards.append(card)
            used_leads.append(lead)
            kind = "loi" if lead[1] == "68-1250" else "décret"
            if settings.juris_structured_documentary_fallback_enabled:
                lines.append("\n" + lead[0].capitalize() + "\n" + render_documentary_evidence(card, verified_version=True))
            else:
                lines.append(f"\n• {lead[0].capitalize()} — {kind} n° {lead[1]}, article {lead[2]} : « {passage} » [source:{source['source_id']}]")
            break
    if not cards:
        return None
    if len(cards) < len(leads):
        lines.append("\nCertaines dispositions ciblées n'ont pas été retrouvées dans une version admissible.")
    lines.extend(documentary_rule_context(used_leads))
    lines.append("La version et le passage officiel sont contrôlés ; aucune validation humaine de l'interprétation ni conclusion individuelle n'est revendiquée.")
    return "\n".join(lines), cards


def _approved_local_documentary_cards(sources: list[dict]) -> list[dict]:
    """Return bounded, tenant-scoped excerpts without sending them to the model."""
    cards = []
    seen = set()
    for source in sources:
        identifier = str(source.get("source_id") or "")
        if (
            source.get("source_type") != "LOCAL_DOCUMENT"
            or source.get("founder_approved_text") is not True
            or source.get("reference_role") != "FACTUAL_CONTEXT_ONLY"
            or source.get("claim_eligible") is not False
            or source.get("analysis_eligible") is not False
            or source.get("semantic_relevance") in {"UNRELATED", "BLOCKED_BY_TOPIC_GUARD"}
            or source.get("research_axis_relevant") is False
            or source.get("temporal_status") == "NOT_APPLICABLE_ON_REQUESTED_DATE"
            or source.get("validation_status") in {"REPEALED", "REPLACED", "INCOMPLETE"}
            or not _citation_is_valid(source)
            or (source.get("citation_integrity") or {}).get("verification_scope")
                != "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND"
            or not identifier or identifier in seen
        ):
            continue
        excerpt = source.get("excerpt")
        if not isinstance(excerpt, str) or not excerpt.strip():
            continue
        if settings.juris_explicit_coverage_enabled:
            matched = source.get("research_axis_matches") or ()
            if (source.get("semantic_relevance") == "IRRELEVANT"
                    or source.get("research_axis_relevant") is not True
                    or not any(_passage_supports_research_point(point, excerpt.strip()[:400])
                               for point in matched)):
                continue
        seen.add(identifier)
        cards.append({
            **{key: source[key] for key in (
                "source_id", "source_type", "collectivity", "collectivity_code",
                "temporal_status", "validation_status", "citation_integrity",
            ) if key in source},
            "title": " ".join(str(source.get("title") or "Document local").split())[:200],
            "excerpt": excerpt.strip()[:400],
            "reference_role": "FACTUAL_CONTEXT_ONLY",
            "analysis_eligible": False,
            "claim_eligible": False,
        })
        if len(cards) >= 3:
            break
    return cards


def _approved_local_documentary_section(sources: list[dict], *, validated_claims=()) -> str:
    cards = _approved_local_documentary_cards(sources)
    if not cards:
        return ""
    public_ids = {source.get("source_id") for source in sources
                  if _is_public_documentary_source(source)}
    supported_axes = {
        claim.get("axis") for claim in validated_claims
        if isinstance(claim.get("axis"), str) and claim["axis"]
        and claim.get("source_id") in public_ids
    }
    by_id = {source.get("source_id"): source for source in sources}
    lines = []
    for card in cards:
        lines.append(f"• {card['title']} : « {card['excerpt']} »")
        if settings.juris_corpus_crosscheck_enabled:
            matched = by_id[card["source_id"]].get("research_axis_matches") or ()
            shared = [axis for axis in matched if axis in supported_axes][:2]
            if shared:
                labels = " ; ".join(" ".join(axis.split())[:180] for axis in shared)
                lines.append(f"  Point de rapprochement avec les règles nationales : {labels}.")
    if settings.juris_corpus_crosscheck_enabled:
        lines.append(
            "Vérifier la version en vigueur, le champ d'application et la compatibilité "
            "de ces dispositions locales avec les règles nationales. Le rapprochement "
            "thématique ne démontre ni leur applicabilité ni leur conformité."
        )
    return (
        "\n\nDocuments internes de la collectivité — extraits documentaires approuvés "
        "par le fondateur, applicabilité à la situation à vérifier :\n"
        + "\n".join(lines)
    )


def _merge_approved_local_cards(sources: list[dict], local_cards: list[dict]) -> list[dict]:
    # Preserve the local source type in returned metadata so the existing
    # per-request consent / history guard excludes these private assistant turns.
    local_ids = {card["source_id"] for card in local_cards}
    return [source for source in sources if source.get("source_id") not in local_ids] + local_cards


def _save_public_documentary_sources(
    checkpoint: list[dict], sources: list[dict], question: str,
) -> None:
    candidates = [
        source for source in sources
        if _is_public_documentary_source(source)
        and source.get("source_id") and source.get("title")
    ]
    if missing_direct_article_reference(question, candidates):
        checkpoint.clear()
        return
    requested = set(direct_article_references(question))
    if requested:
        # A deadline must not crowd the requested article out with unrelated
        # passages. Reuse exactly the same identity and integrity guard.
        candidates = [source for source in candidates
                      if verified_direct_article_reference(source) in requested]
    # Keep useful literal excerpts ahead of title-only discovery leads in the
    # deadline reserve. All cards remain non-citable, even after this ranking.
    cards = _documentary_source_cards(candidates, limit=len(candidates))
    cards.sort(key=lambda card: not bool(card.get("excerpt")))
    checkpoint[:] = [
        {
            key: card[key] for key in (
                "source_id", "source_type", "title", "article", "official_number", "official_url",
                "excerpt", "excerpt_truncated", "reference_role", "analysis_eligible", "claim_eligible",
            ) if key in card
        }
        for card in cards[:3]
    ]


def _practical_evidence_note(aspects: list[str], cited_sources: list[dict]) -> str:
    if "PREUVE" not in aspects or not cited_sources:
        return ""
    notes = [
        "Notez les dates, les faits et les échanges utiles. Gardez les originaux des documents que vous détenez.",
    ]
    if any(source.get("official_number") in {"2002-60", "2001-623", "91-875"} for source in cited_sources):
        notes.append(
            "Rassemblez vos plannings, pointages ou relevés d'heures et les messages du responsable, "
            "s'il en existe. Pour une demande orale, notez qui l'a faite, quand et quelles heures ont été effectuées. "
            "Vous pouvez demander aux RH la copie du décompte retenu."
        )
    return "\n\nPièces à rassembler pour faire vérifier la situation\n" + "\n".join(f"• {note}" for note in notes)


def _temporal_reservation_messages(sources: list[dict]) -> list[str]:
    """Build user-facing limits for dated official sources whose version is unproven."""
    messages: list[str] = []
    seen: set[tuple[str, str]] = set()
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict):
            continue
        assurance = source.get("legal_assurance")
        temporal = assurance.get("temporal_applicability") if isinstance(assurance, dict) else None
        if not isinstance(temporal, dict) or temporal.get("required") is not True or temporal.get("applicable") is not False:
            continue
        title = " ".join(str(source.get("title") or "Source juridique").split())[:240]
        reason = " ".join(str(temporal.get("reason") or "Applicabilité temporelle non démontrée.").split())[:500]
        key = (title, reason)
        if key in seen:
            continue
        seen.add(key)
        messages.append(f"Réserve temporelle — {title} : {reason}")
    return messages


def _append_temporal_reservations_to_answer(answer: str, missing_information: list[str]) -> str:
    """Expose material temporal reservations in the answer body, not only in metadata."""
    reservations = list(dict.fromkeys(
        " ".join(str(item).split())
        for item in (missing_information if isinstance(missing_information, list) else [])
        if isinstance(item, str) and item.strip().startswith("Réserve temporelle — ")
    ))
    if not reservations:
        return answer
    details = "\n".join(f"• {item.removeprefix('Réserve temporelle — ')}" for item in reservations)
    return (
        str(answer or "").rstrip()
        + "\n\nRéserves temporelles — vérification incomplète :\n"
        + details
    )


def _build_answer_status_note(cited_sources: list[dict]) -> str:
    """Keep the user-facing verification note concise and specific to cited evidence."""
    note = (
        "Statut : réponse construite à partir des sources citées. "
        "Le contrôle automatique vérifie la traçabilité des citations et des extraits, "
        "mais ne certifie pas à lui seul l'interprétation juridique ; une validation humaine reste nécessaire."
    )
    if any(
        isinstance(source, dict)
        and str(source.get("source_type") or "").upper() == "CGFP_SNAPSHOT"
        for source in (cited_sources if isinstance(cited_sources, list) else [])
    ):
        note += (
            " Le snapshot du CGFP est une consolidation documentaire datée du 31 octobre 2026 ; "
            "il ne constitue pas une consultation en direct de Légifrance et ne reconstitue pas une version historique."
        )
    return note


_TRACEABLE_SOURCE_TYPES = {
    "LEGIFRANCE_API", "LEGIFRANCE_LEGI", "LEGIFRANCE_LODA", "LEGIFRANCE_JORF",
    "LEGIFRANCE_CETAT", "LEGIFRANCE_CETAT_SEARCH", "LEGIFRANCE_CETAT_FULL_TEXT",
    "CGFP_SNAPSHOT", "DILA_CIRCULAIRES", "OTHER_OFFICIAL",
    "SERVICE_PUBLIC_PART", "INSTITUTIONAL_GUIDANCE",
}
_SOURCE_EXCLUSION_LOG_LIMIT = 40


def _public_documentary_trace_ref(source: dict) -> tuple[str, str] | None:
    """One version-aware public identity for stage and exclusion diagnostics."""
    if not isinstance(source, dict):
        return None
    source_type = str(source.get("source_type") or "").upper()
    if source_type not in _TRACEABLE_SOURCE_TYPES or _is_private_test_source(source):
        return None
    reference = str(source.get("source_id") or source.get("official_source_id") or "")
    if source.get("version_id") and not reference.startswith("CORPUS_VERSION_"):
        reference = corpus_version_citation_id(reference, source["version_id"]) or ""
    reference = re.sub(r"[^A-Za-z0-9._:-]", "", reference)[:128]
    return (source_type, reference) if reference else None


def _log_public_wire_evidence(request_id, sources, wire, claims, rejections):
    """Report only official public versions and literal offsets, never claim or document text."""
    if not isinstance(wire, dict):
        return
    rejected = Counter()
    for reason in rejections:
        match = re.fullmatch(r"claim_([0-9]+):quote_not_in_transmitted_excerpt", reason)
        if match and isinstance(claims, list) and int(match[1]) < len(claims):
            claim = claims[int(match[1])]
            if isinstance(claim, dict) and isinstance(claim.get("source_id"), str):
                rejected[claim["source_id"]] += 1
    for source in sources:
        identifier = source.get("source_id")
        official = source.get("source_version_id") or source.get("article_id")
        if (not _public_documentary_trace_ref(source) or not isinstance(official, str)
                or not re.fullmatch(r"(?:LEGIARTI|LEGITEXT|CETATEXT)[0-9]{12}", official)):
            continue
        passage = wire.get(identifier)
        if not isinstance(passage, str) or not passage:
            continue
        full = source.get("full_text") or ""
        offset = full.find(passage) if isinstance(full, str) else -1
        if offset >= 0 and full.find(passage, offset + 1) >= 0:
            offset = -1
        logger.info("JURIS_PUBLIC_WIRE request_id=%s official_id=%s chars=%d start=%d sha256=%s quote_rejections=%d",
                    request_id, official, len(passage), offset,
                    hashlib.sha256(passage.encode("utf-8")).hexdigest(), rejected[identifier])


def _log_documentary_stage(request_id: str, phase: str, sources: list[dict]) -> None:
    public_refs = []
    articles = {}
    collections: Counter[str] = Counter()
    private_or_context = 0
    for source in sources:
        identity = _public_documentary_trace_ref(source)
        if identity is None:
            private_or_context += 1
            continue
        key = ":".join(identity)
        public_refs.append(key)
        article = source.get("source_version_id") or source.get("article_id") or source.get("official_source_id")
        if isinstance(article, str) and re.fullmatch(r"(?:LEGIARTI|LEGITEXT)\d{12}", article):
            articles[key] = article
        source_key = str(source.get("source_key") or "")
        if re.fullmatch(r"[A-Z0-9_]{2,64}", source_key):
            collections[source_key] += 1
    refs = list(dict.fromkeys(public_refs))
    for offset in range(0, max(1, len(refs)), 20):
        batch = refs[offset:offset + 20]
        logger.warning(
            "JURIS_DOCUMENTARY_STAGE request_id=%s phase=%s total=%d non_public_or_unlisted=%d "
            "batch=%d public_collections=%s public_refs=%s public_official_ids=%s",
            request_id, phase, len(sources), private_or_context, offset // 20 + 1,
            ",".join(f"{key}:{count}" for key, count in collections.most_common(20)) if offset == 0 else "",
            ",".join(batch),
            ",".join(f"{key}:{articles[key]}" for key in batch if key in articles),
        )



def _verified_source_exclusion_reason(source: dict) -> str | None:
    """Return only explicit pipeline exclusion reasons; never inspect document text."""
    if not isinstance(source, dict):
        return None
    reasons: list[str] = []
    if source.get("research_axis_relevant") is False:
        reasons.append("research_axis_irrelevant")
    if source.get("analysis_eligible") is False:
        reasons.append("public_service_scope_ineligible")
    if source.get("claim_eligible") is False:
        reasons.append("claim_evidence_ineligible")
    if source.get("semantic_relevance") in {"IRRELEVANT", "BLOCKED_BY_TOPIC_GUARD"}:
        reasons.append("semantic_irrelevant" if source["semantic_relevance"] == "IRRELEVANT" else "topic_guard")
    integrity = source.get("citation_integrity")
    if isinstance(integrity, dict) and integrity.get("valid") is False:
        reasons.append("citation_integrity_invalid")
    assurance = source.get("legal_assurance")
    if isinstance(assurance, dict):
        temporal = assurance.get("temporal_applicability")
        if isinstance(temporal, dict) and temporal.get("required") is True and temporal.get("applicable") is False:
            reasons.append("temporal_applicability_unproven")
    return ",".join(dict.fromkeys(reasons)) or None


def _log_source_exclusion(request_id: str | None, phase: str, source: dict, reason: str) -> None:
    identity = _public_documentary_trace_ref(source)
    if identity is None:
        return
    source_type, source_ref = identity
    logger.info(
        "DIKEVIA_SOURCE_EXCLUSION request_id=%s phase=%s source_type=%s source_ref=%s reason=%s",
        request_id or "unavailable", phase[:40], source_type, source_ref, reason[:240],
    )


def _log_source_exclusions(sources: list[dict], phase: str, request_id: str | None = None) -> None:
    """Trace bounded exclusions for official sources without logging legal content or user data."""
    logged = 0
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict):
            continue
        source_type = str(source.get("source_type") or "").upper()
        if source_type not in _TRACEABLE_SOURCE_TYPES or _is_private_test_source(source):
            continue
        reason = _verified_source_exclusion_reason(source)
        if not reason:
            continue
        _log_source_exclusion(request_id, phase, source, reason)
        logged += 1
        if request_id is None and logged >= _SOURCE_EXCLUSION_LOG_LIMIT:
            break


def _cgfp_article_fpt_eligible(article_ref: str, target_versant: str = "FPT") -> bool:
    """Check the article body before treating a CGFP hit as a selected-branch research lead."""
    normalized_ref = re.sub(r"\s+", "", str(article_ref or "")).upper()
    if not re.fullmatch(r"[LDR]\d+(?:-\d+)*", normalized_ref):
        return False
    article_document = get_cgfp_article(normalized_ref)
    if not article_document:
        return False
    scope = classify_public_service_scope({
        "title": f"Code général de la fonction publique — article {normalized_ref}",
        "article": normalized_ref,
        "text": article_document.get("text") or "",
        "document_kind": "CODE",
    }, target_versant=target_versant,
       disciplinary_scope_enabled=settings.juris_corpus_crosscheck_enabled)
    return scope.get("analysis_eligible") is True


def _build_versant_fallback_research(
    question: str, public_service: str, *, qualification: ResearchQualification | None = None,
) -> tuple[list[str], list[str]]:
    """Build deterministic fallback searches without leaking FPT templates to FPE/FPH."""
    if public_service == "FPT":
        qualification = qualification or ResearchQualification(question)
        queries = build_official_search_queries(question, qualification=qualification)
        axes = build_official_research_axes(question, qualification=qualification)
        if settings.juris_semantic_routing_enabled and len(queries) < 5:
            # One optional discovery query; never replace original queries or
            # create mandatory coverage axes from an inferred legal concept.
            from .legal_semantic_routing import semantic_research_hint
            hint = semantic_research_hint(_fold(question))
            if hint:
                candidate = f"fonction publique territoriale {hint}"
                if candidate not in queries:
                    queries = [*queries, candidate]
        if settings.juris_article_links_enabled and len(queries) < 5:
            # Optional discovery only: retain all original searches and coverage
            # axes. A missing procedural source must not cause an abstention.
            current_turn = str(question or "").splitlines()[0] if question else ""
            qualification = qualify_legal_question(current_turn, public_service="FPT")
            facets = set(qualification.get("aspects_demandes") or [])
            topics = set(qualification.get("topics") or [])
            if topics and topics != {"UNCLASSIFIED"} and not (
                "DEFINITION" in facets and not facets.intersection({"DROIT_OU_OBLIGATION", "RECOURS"})
            ):
                if "RECOURS" in facets:
                    dimension = "contestation décision administrative garanties procédurales autorité compétente délais voies de recours"
                elif "DROIT_OU_OBLIGATION" in facets:
                    dimension = "conditions d'application exceptions compétence garanties procédure"
                else:
                    dimension = ""
                if dimension and current_turn.strip():
                    candidate = f"fonction publique territoriale {dimension} {current_turn[:220]}"[:500]
                    if candidate not in queries:
                        queries = [*queries, candidate]
        # A single recognized topic does not become a mandatory coverage axis:
        # only independently identified sub-questions are required to be covered.
        return queries, axes
    branch_qualifier = (
        "fonction publique de l'État" if public_service == "FPE"
        else "fonction publique hospitalière"
    )
    branch_query = f"{question} {branch_qualifier}".strip()
    topic_labels = {
        "UNION_RIGHTS": "droits syndicaux et autorisations spéciales d'absence",
        "TERMINATION_OF_TITULAR": "fin de fonctions et cessation d'emploi du fonctionnaire",
        "STAFFING_AND_WORK_CONDITIONS": "effectifs, charge et conditions de travail",
        "DISCIPLINE": "procédure disciplinaire et sanctions",
        "CONTRACTUAL_EMPLOYMENT": "contrat, renouvellement et fin de contrat",
        "SICK_LEAVE_AND_SERVICE_INJURY": "congé maladie, accident de service et CITIS",
        "HARASSMENT_AND_PROTECTION": "harcèlement et protection fonctionnelle",
        "REMUNERATION": "rémunération, traitement et indemnités",
        "LEAVE": "congés et autorisations d'absence",
        "RETIREMENT": "retraite et pension",
        "TELEWORK": "télétravail",
        "PROFESSIONAL_TRAINING": "formation professionnelle",
        "CAREER_AND_PROMOTION": "carrière et avancement",
        "AVAILABILITY": "disponibilité",
        "WORKING_TIME": "temps de travail, heures supplémentaires et astreintes",
        "WORKPLACE_INCIDENT_AND_AGENT_PROTECTION": "agression par un usager et protection de l'agent",
    }
    topics = qualify_legal_question(
        question, public_service=public_service,
    ).get("topics") or []
    focused_axes = [
        f"{question} — {topic_labels[topic]} — {branch_qualifier}"
        for topic in topics if topic in topic_labels
    ][:4]
    if len(focused_axes) > 1:
        # Keep one broad fallback, then one deterministic query/coverage axis
        # per independently recognized legal family. The merge routine reserves
        # these focused axes so model-generated queries cannot hide a subtopic.
        return [branch_query, *focused_axes], focused_axes
    return [branch_query], [branch_query]


def _prefer_deterministic_research(*, public_service: str, question_intent: str,
                                   question: str, fallback_axes: list[str],
                                   standalone: bool, definition: bool, exact_leads: bool = False) -> bool:
    """Reserve model calls for cases needing interpretation or uncertain retrieval.

    This is only a search-routing decision; it never waives evidence validation.
    Short FPT questions with recognized definitions or exact articles can start from the corpus.
    """
    return (
        public_service == "FPT" and question_intent == "GENERAL_INFORMATION"
        and standalone and (definition or exact_leads) and 0 < len(question.strip()) <= 250
        and (len(fallback_axes) == 1 or (exact_leads and not fallback_axes)) and question.count("?") <= 1
    )


def _build_targeted_cgfp_article_queries(question: str, public_service: str = "FPT") -> list[str]:
    """Return exact CGFP provisions for narrowly recognized FPT legal topics."""
    if str(public_service or "").upper() != "FPT":
        return []
    folded = _fold(str(question or ""))
    if _is_schedule_consultation_question(question):
        return ["article L253-5", "article R253-7"]
    duties = added_duties_compensation_axes(question)
    if duties:
        articles = ["article L714-4", "article L714-5"]
        if any("L712-12" in axis for axis in duties):
            articles += ["article L712-12", "article L712-13"]
        return articles
    career_dispute = career_decision_dispute_axes(question)
    if career_dispute:
        leads = ["article L522-28", "article L522-24"]
        if any("L712-2" in axis for axis in career_dispute):
            leads.append("article L712-2")
        if any("L533-1" in axis for axis in career_dispute):
            leads.append("article L533-1")
        return leads
    if settings.juris_article_links_enabled and re.search(
        r"\b(?:retrograd\w*|sanctions? disciplinaires?|conseil de discipline)\b", folded,
    ):
        return ["article L532-5", "article L533-1", "article L532-4"]
    nbi_markers = (
        "nbi", "nouvelle bonification indiciaire", "bonification indiciaire",
    )
    if any(marker in folded for marker in nbi_markers):
        return ["article L712-12", "article L712-13"]
    # Preserve the specific rights-protecting provisions for disability and
    # reasonable workplace adjustments. Broad OR retrieval can otherwise
    # bury L131-8 under generic Service-Public passages on other subjects.
    if re.search(r"\brqth\b", folded) or (
        "handicap" in folded and any(term in folded for term in (
            "amenagement", "adaptation", "poste de travail", "equipement",
        ))
    ):
        return ["article L131-8", "article L352-6"]
    if any(marker in folded for marker in (
        "ifse", "rifseep", "regime indemnitaire",
        "indemnite de fonctions",
    )):
        return [f"article L714-{number}" for number in range(4, 9)]
    if _is_general_tpt_framework_question(question, "GENERAL_INFORMATION"):
        # Send both branches through their normal scope checks. These exact
        # leads restore the statutory framework, without treating it as the
        # regime applicable to a contract agent.
        return ["article L823-1", "article L823-2", "article L823-3"]
    if any(marker in folded for marker in (
        "accident de service", "accident de travail", "accident du travail",
        "chute au travail", "chute pendant le service", "tombe au travail",
        "tombee au travail", "blesse au travail", "blessee au travail",
        "glisse au travail", "imputable au service", "citis",
    )):
        return ["article L822-18", "article L822-21"]
    # Ordinary language frequently describes the pay transition without
    # naming the legal leave category. Discover the CMO provisions first;
    # this is a search lead, not an assumption about the agent's status.
    sick_pay_words = re.sub(r"[^a-z0-9]+", " ", folded).strip()
    if (
        re.search(r"\b(demi traitement|moitie du traitement|50 pour cent|50 de mon traitement)\b", sick_pay_words)
        and re.search(r"\b(arret|arrets|maladie|cmo)\b", sick_pay_words)
        and not re.search(r"\b(citis|accident|longue maladie|longue duree|grave maladie|therapeutique)\b", sick_pay_words)
    ):
        return ["article L822-3", "article L822-2", "article L822-1"]
    if not any(marker in folded for marker in (
        "conge de maladie ordinaire", "maladie ordinaire",
        "conge maladie", "conge de maladie",
        "jour de carence", "jours de carence", "cmo",
    )):
        return []
    # A remuneration question must retrieve the amount of treatment before
    # administrative formalities. Preserve the other statutory leads for PISTE.
    if re.search(r"\b(?:remuner\w*|paie|paiement|pay\w*|traitement|salaire)\b", folded):
        return ["article L822-3", "article L822-2", "article L822-4", "article L822-1", "article L822-5"]
    return [f"article L822-{number}" for number in range(1, 6)]


def _cgfp_discovery_leads(question: str, public_service: str, *, semantic_plan_active: bool = False,
                          article_leads: tuple[str, ...] | None = None) -> list[str]:
    """Preserve already configured disciplinary article leads alongside semantic search.

    In semantic mode these are optional retrieval queries, not required axes,
    inferred rights or a bypass of date, citation and relevance checks.
    """
    leads = (list(article_leads) if article_leads is not None
             else _build_targeted_cgfp_article_queries(question, public_service))
    if not semantic_plan_active:
        return leads
    discipline_leads = {"article L532-5", "article L533-1", "article L532-4"}
    # Only the existing complete opt-in disciplinary lead group is preserved.
    # Do not introduce the rest of the deterministic topic registry into this arm.
    schedule_leads = {"article L253-5", "article R253-7"}
    return leads if set(leads) in (discipline_leads, schedule_leads) else []


def _indexed_research_queries(question: str, public_service: str, axes: list[str], *,
                              article_leads: tuple[str, ...] | None = None,
                              rule_leads: tuple[tuple, ...] | None = None) -> list[str]:
    """Use known CGFP article titles as bounded exact-match Neon discovery leads.

    This is retrieval only; date, scope, source integrity and claim eligibility
    remain unchanged. Preserve all original axes for unrecognized questions.
    """
    if article_leads is None:
        article_leads = tuple(_build_targeted_cgfp_article_queries(question, public_service))
    if rule_leads is None:
        rule_leads = tuple(documentary_rule_leads(question, public_service))
    exact_titles = [
        f"Code général de la fonction publique — {query}" for query in article_leads[:3]
    ]
    exact_regulatory_ids = [lead[3] for lead in rule_leads[:2]]
    return list(dict.fromkeys([*exact_titles, *exact_regulatory_ids, *axes]))


def _build_code_research_queries(
    research_queries: list[str],
    cgfp_article_queries: list[str] | None = None,
    max_queries: int = 5,
) -> list[str]:
    """Keep every legal axis; use only spare budget for exact article lookups."""
    limit = max(0, int(max_queries))
    base_queries = list(dict.fromkeys(query for query in research_queries if query))[:limit]
    exact_budget = max(0, limit - len(base_queries))
    # A reference already scheduled as an independent axis must not consume
    # a second slot or launch another identical dated article lookup.
    scheduled = set(base_queries)
    exact_queries = [
        query for query in dict.fromkeys(cgfp_article_queries or [])
        if query and query not in scheduled
    ]
    return [*base_queries, *exact_queries[:exact_budget]]


def _build_targeted_regulatory_queries(
    question: str, public_service: str = "FPT",
) -> list[str]:
    """Add exact, date-scoped implementing-text searches for the selected public-service branch."""
    if public_service == "FPT" and _is_schedule_consultation_question(question):
        return [
            "décret n° 2001-623 du 12 juillet 2001 article 4 cycles de travail avis comité social territorial",
            "décret n° 2000-815 du 25 août 2000 article 4 organisation cycles de travail",
        ]
    duties = added_duties_compensation_axes(question) if public_service == "FPT" else []
    if duties:
        queries = [
            "décret 91-875 article 2 régime indemnitaire collectivités territoriales conditions attribution",
            "décret 2014-513 article 3 IFSE réexamen changement fonctions régime référence",
        ]
        if any("2006-779" in axis for axis in duties):
            queries.append("décret 2006-779 fonctions éligibles nouvelle bonification indiciaire")
        if any("2002-60" in axis for axis in duties):
            queries.append("décret 2002-60 articles 2 3 4 heures supplémentaires compensation")
        if PUBLIC_PAY_CLAIM_LAW_QUERY in duties:
            queries.append(PUBLIC_PAY_CLAIM_LAW_QUERY)
        return queries
    folded = " ".join(str(question or "").casefold().split())
    queries: list[str] = []
    availability = any(marker in folded for marker in (
        "disponibilité", "disponibilite", "convenances personnelles",
    ))
    if availability:
        branch_availability_articles = {
            "FPT": (
                "décret n° 86-68 du 13 janvier 1986 article 21 disponibilité sur demande convenances personnelles fonctionnaires territoriaux",
            ),
            "FPE": (
                "décret n° 85-986 du 16 septembre 1985 article 44 disponibilité sur demande convenances personnelles fonctionnaires de l'État",
            ),
            "FPH": (
                "décret n° 88-976 du 13 octobre 1988 article 31 disponibilité sur demande convenances personnelles fonctionnaires hospitaliers",
            ),
        }
        queries.extend(branch_availability_articles.get(public_service, ()))

    nbi_question = any(marker in folded for marker in (
        "nbi", "nouvelle bonification indiciaire", "bonification indiciaire",
    ))
    if public_service == "FPT" and nbi_question:
        queries.extend([
            "décret n° 93-863 du 18 juin 1993 conditions de mise en œuvre nouvelle bonification indiciaire fonction publique territoriale",
            "décret n° 2006-779 du 3 juillet 2006 annexe fonctions territoriales ouvrant droit nouvelle bonification indiciaire nombre de points indice majoré",
        ])
        nbi_sensitive_area = any(marker in folded for marker in (
            "zone urbaine sensible", "zones urbaines sensibles",
            "zone sensible", "zones sensibles",
            "quartier prioritaire", "quartiers prioritaires",
        )) or bool(re.search(r"\bqpv\b", folded))
        if nbi_sensitive_area:
            queries.append(
                "décret n° 2006-780 du 3 juillet 2006 nouvelle bonification indiciaire fonctions territoriales zones urbaines sensibles"
            )

    ordinary_sick_leave = any(marker in folded for marker in (
        "congé de maladie ordinaire", "conge de maladie ordinaire",
        "maladie ordinaire", "congé maladie", "conge maladie",
        "congé de maladie", "conge de maladie",
        "jour de carence", "jours de carence", "cmo",
    ))
    if public_service == "FPT" and ordinary_sick_leave:
        queries.extend([
            "décret n° 87-602 du 30 juillet 1987 articles 14 et 15 congé de maladie fonctionnaires territoriaux",
            "loi n° 2017-1837 du 30 décembre 2017 article 115 jour de carence agents publics",
        ])

    citis = any(marker in folded for marker in (
        "citis", "invalidité temporaire imputable au service",
        "invalidite temporaire imputable au service",
    )) or any(marker in folded for marker in (
        "accident de service", "accident de trajet", "maladie professionnelle",
    ))
    therapeutic_part_time = any(marker in folded for marker in (
        "temps partiel thérapeutique", "temps partiel therapeutique",
        "temps partiel pour raison thérapeutique",
        "temps partiel pour raison therapeutique", "tpt",
    ))

    # Target the current implementing decrees for the selected branch. These
    # searches are deliberately disjoint: FPE and FPH must never inherit FPT
    # decrees, and a cross-versant title remains subject to the scope guard.
    if public_service == "FPE":
        if citis:
            queries.extend([
                "décret n° 86-442 du 14 mars 1986 titre VI bis articles 47-1 à 47-20 congé pour invalidité temporaire imputable au service fonctionnaires de l'État",
                "décret n° 2026-705 du 29 juillet 2026 et décret n° 86-442 articles 47-1 à 47-20 CITIS fonction publique de l'État",
            ])
        if therapeutic_part_time:
            queries.extend([
                "décret n° 86-442 du 14 mars 1986 titre II bis articles 23-1 à 23-14 temps partiel pour raison thérapeutique fonctionnaires de l'État",
                "décret n° 2026-705 du 29 juillet 2026 et décret n° 86-442 articles 23-1 à 23-14 temps partiel thérapeutique fonction publique de l'État",
            ])
    elif public_service == "FPH":
        if citis:
            queries.extend([
                "décret n° 88-386 du 19 avril 1988 articles 35-2 et 35-3 déclaration accident de service maladie professionnelle CITIS fonctionnaires hospitaliers",
                "décret n° 2026-705 du 29 juillet 2026 et décret n° 88-386 titre IV CITIS fonction publique hospitalière",
            ])
        if therapeutic_part_time:
            queries.extend([
                "décret n° 88-386 du 19 avril 1988 titre II bis articles 13-1 à 13-14 temps partiel pour raison thérapeutique fonctionnaires hospitaliers",
                "décret n° 2026-705 du 29 juillet 2026 et décret n° 88-386 articles 13-1 à 13-14 temps partiel thérapeutique fonction publique hospitalière",
            ])

    # The following implementing texts are specific to the territorial
    # health/absence regimes and must never be sent as FPE/FPH requirements.
    if public_service != "FPT":
        return list(dict.fromkeys(queries))

    if is_annual_leave_report_question(question):
        queries.append("décret n° 85-1250 du 26 novembre 1985 articles 5-1 et 5-2 report indemnisation congés annuels santé maternité responsabilités parentales familiales")
    if is_medical_council_appeal_question(question):
        queries.extend([
            "décret n° 87-602 du 30 juillet 1987 article 8 conseil médical supérieur contestation avis fonctionnaire territorial",
            "décret n° 86-442 du 14 mars 1986 article 17 contestation avis conseil médical supérieur conditions délai exceptions",
        ])

    if is_public_pay_claim_deadline(question.splitlines()[0] if question else ""):
        queries.append(PUBLIC_PAY_CLAIM_LAW_QUERY)

    # Target the FPT overtime framework explicitly. These searches complement,
    # rather than replace, the user's wording and the ordinary research axes.
    # The 2002-60 decree is retrieved as the reference IHTS regime; its FPT
    # application must still be assessed together with the territorial texts
    # and the local deliberation. Never inject these FPT queries into FPE/FPH.
    overtime = any(marker in folded for marker in (
        "heures supplémentaires", "heures supplementaires",
        "heures sup", "heures en plus",
        "travaux supplémentaires", "travaux supplementaires",
        "temps de travail effectif au-delà", "temps de travail effectif au-dela",
        "dépasser les horaires", "depasser les horaires",
        "ihts", "repos compensateur", "récupérer", "recuperer",
        "récupération", "recuperation",
    ))
    working_time = re.sub(r"[^a-z0-9]+", " ", _fold(question)).strip()
    ordinary_part_time = bool(re.search(r"\btemps partiel\b", working_time)) and not therapeutic_part_time
    non_full_time = bool(re.search(r"\btemps non complet\b", working_time)) and not therapeutic_part_time
    excess_hours = overtime or bool(re.search(
        r"\b(?:heures? complementaires?|au dela de (?:mon|son|l) horaire|au dela de (?:ma|sa) duree)\b", working_time,
    ))
    if excess_hours and non_full_time:
        queries.extend([
            "décret n° 2020-592 du 15 mai 2020 articles 1 2 3 4 5 6 heures complémentaires temps non complet",
        ])
    if excess_hours and ordinary_part_time:
        queries.extend([
            "décret n° 2004-777 du 29 juillet 2004 articles 7 15 temps partiel indemnités horaires travaux supplémentaires",
            "décret n° 82-624 du 20 juillet 1982 article 3 temps partiel heures supplémentaires montant contingent",
        ])
    if overtime:
        queries.extend([
            "décret n° 2000-815 du 25 août 2000 articles 3 et 4 durée du travail cycles de travail heures supplémentaires fonction publique",
            "décret n° 2001-623 du 12 juillet 2001 articles 1 et 4 cycles de travail fonction publique territoriale délibération comité social territorial",
            "décret n° 2002-60 du 14 janvier 2002 articles 3 4 5 6 7 8 et 9 repos compensateur définition heures supplémentaires exclusivité contingent calcul majorations nuit dimanche astreintes IHTS",
            "décret n° 91-875 du 6 septembre 1991 article 2 liste des emplois ouvrant droit aux IHTS délibération organe délibérant fonction publique territoriale",
        ])

        # Some territorial medico-social/medico-technical cadres follow a
        # specific equivalence route and a 20-hour monthly ceiling. Do not
        # generalize this exception to the whole social/health sector: retrieve
        # the exact territorial equivalences and hospital-reference texts.
        medico_social_ihts = any(marker in folded for marker in (
            "filière médico-sociale", "filiere medico-sociale",
            "filière médico-technique", "filiere medico-technique",
            "cadre de santé", "cadre de sante",
            "cadre territorial de santé", "cadre territorial de sante",
            "cadres territoriaux de santé", "cadres territoriaux de sante",
            "cadre de santé paramédical", "cadre de sante paramedical",
            "technicien paramédical", "technicien paramedical",
            "sage-femme", "sage femme", "puéricultrice", "puericultrice",
            "auxiliaire de puériculture", "auxiliaire de puericulture",
            "masseur-kinésithérapeute", "masseur-kinesitherapeute",
            "orthophoniste", "ergothérapeute", "ergotherapeute",
            "psychomotricien", "20 heures", "20h",
        ))
        if medico_social_ihts:
            queries.extend([
                "décret n° 91-875 du 6 septembre 1991 annexes 1 et 2 fonctions médico-sociales cadres d'emplois territoriaux corps de référence IHTS",
                "décret n° 98-1057 du 16 novembre 1998 article 1 régime indemnitaire personnels paramédicaux civils ministère de la défense",
                "décret n° 2002-598 du 25 avril 2002 articles 6 7 et 8 contingent 20 heures IHTS équivalence fonction publique territoriale",
                "arrêté du 25 avril 2002 liste des corps grades emplois éligibles IHTS article 1",
            ])

    if citis:
        queries.extend([
            "décret n° 87-602 articles 37-1 37-2 37-5 37-9 37-9-1 37-20 CITIS accident de service déclaration imputabilité instruction",
            "décret n° 2026-705 article 3 modifie articles 37-2 et 37-9-1 CITIS fonction publique territoriale déclaration accident maladie professionnelle",
        ])
    if therapeutic_part_time:
        queries.extend([
            "décret n° 87-602 articles 13-1 13-2 13-3 13-5 13-7 13-9 13-11 13-13 temps partiel pour raison thérapeutique fonctionnaire territorial",
            "décret n° 2026-705 article 3 modifie articles 13-2 et 13-5 temps partiel pour raison thérapeutique fonctionnaire territorial",
            "décret n° 88-145 article 9-1 temps partiel pour raison thérapeutique agent contractuel territorial",
            "décret n° 2026-705 article 6 temps partiel pour raison thérapeutique agent contractuel territorial décret 88-145",
        ])
    return list(dict.fromkeys(queries))


def _cgfp_article_discovery_queries(found: dict | None, target_versant: str = "FPT") -> list[str]:
    """Turn relevant, selected-branch snapshot hits into exact live CGFP lookups."""
    if not isinstance(found, dict):
        return []
    queries: list[str] = []
    seen: set[str] = set()
    for hit in found.get("results", []):
        article_ref = re.sub(r"\s+", "", str(hit.get("article") or "")).upper()
        if not re.fullmatch(r"[LDR]\d+(?:-\d+)*", article_ref) or article_ref in seen:
            continue
        eligible = (
            _cgfp_article_fpt_eligible(article_ref)
            if target_versant == "FPT"
            else _cgfp_article_fpt_eligible(article_ref, target_versant)
        )
        if not eligible:
            continue
        if not (
            hit.get("matched_concepts")
            or hit.get("relevance_label") in {
                "Correspondance lexicale à confirmer",
                "Correspondance lexicale — pertinence à vérifier",
            }
        ):
            continue
        queries.append(f"article {article_ref}")
        seen.add(article_ref)
        if len(queries) >= 6:
            break
    return queries


def should_use_cgfp_snapshot_fallback(
    live_issue: str | None,
    found: dict | None,
    research_queries: list[str] | str,
    target_versant: str = "FPT",
    live_sources: list[dict] | None = None,
) -> bool:
    """Use the dated snapshot when live CGFP search failed or yielded no relevant article."""
    queries = research_queries if isinstance(research_queries, list) else [research_queries]
    # Regulatory decrees may complement the CGFP but do not replace a failed
    # live CGFP article lookup. Only a relevant live code article suppresses
    # the documentary CGFP snapshot fallback.
    live_covers_an_axis = any(
        source.get("source_type") in {None, "LEGIFRANCE_API"}
        and _source_relevant_for_target(queries, source, target_versant)
        and source.get("analysis_eligible") is not False
        for source in (live_sources or [])
    )
    # Use the dated snapshot as a discovery/context fallback whenever live
    # retrieval failed OR returned no relevant CGFP article for the requested
    # axis. Its scope and claim-eligibility guards still prevent it from
    # grounding a current legal assertion.
    live_unusable = bool(live_issue) or (
        live_sources is not None and not live_covers_an_axis
    )
    snapshot_has_relevant_article = False
    if isinstance(found, dict):
        for hit in found.get("results") or []:
            article_ref = re.sub(r"\s+", "", str(hit.get("article") or "")).upper()
            article = get_cgfp_article(article_ref)
            candidate = {
                **hit,
                "source_type": "CGFP_SNAPSHOT",
                "title": f"Code général de la fonction publique — article {article_ref}",
                "text": str((article or {}).get("text") or ""),
            }
            if (
                _source_relevant_for_target(queries, candidate, target_versant)
                and _cgfp_article_fpt_eligible(article_ref, target_versant)
            ):
                snapshot_has_relevant_article = True
                break
    return bool(
        live_unusable
        and isinstance(found, dict)
        and found.get("results")
        and snapshot_has_relevant_article
    )


case_law_connector = AdministrativeCaseLawConnector(legifrance)
logger = logging.getLogger(__name__)

# The corpus is filtered for topic, source authority and public-service scope
# after retrieval. Overfetch per axis so the first six lexical/vector hits do
# not crowd out relevant documents before those deterministic guards run.
LEGAL_CORPUS_CANDIDATE_LIMIT = 12
LEGAL_CORPUS_INTERLEAVED_LIMIT = 18


def _question_mentions_saint_etienne(question: str) -> bool:
    """Require an explicit Saint-Étienne mention before local city documents enter retrieval."""
    folded = _fold(str(question or ""))
    return bool(re.search(r"\b(?:saint|st)\s+etienne\b", folded))


def _should_search_local_employer_documents(
    public_service: str, employer: str, collectivity_id: str | None = None,
) -> bool:
    """Local employer acts are searched only for the explicitly selected FPT collectivity."""
    return str(public_service or "").upper() == "FPT" and bool(collectivity_id)


def _effective_employer_for_versant(public_service: str, employer: str) -> str:
    """Do not pass an FPT-only employer selector as the legal employer in FPE/FPH."""
    return str(employer or "NATIONAL") if str(public_service or "").upper() == "FPT" else "NATIONAL"


_GROQ_BUILTIN_EMPLOYER_NAMES = frozenset({
    "ville saint etienne", "ville de saint etienne", "saint etienne metropole",
})


_GROQ_FICTIONAL_PREFIX = "[CAS FICTIF PUBLIC]"


def _groq_same_standalone_question(current: str, contextual: str) -> bool:
    """Whitespace normalization is not additional conversational context."""
    return " ".join(current.split()) == " ".join(contextual.split())


def _groq_fictional_case_request(request: AskRequest, *, founder: bool, history,
                                 allow_local_documents: bool, additional_local_sources) -> AskRequest | None:
    """Explicit synthetic national pilot, never an authorization for a real case."""
    if not (settings.juris_groq_fictional_case_enabled and settings.groq_public_benchmark_enabled
            and founder and request.public_service == "FPT" and not history
            and not allow_local_documents and not additional_local_sources
            and not request.local_document_ids and not request.confirm_local_document_ai_transfer
            and not request.facts_date and not request.facts_start_date and not request.facts_end_date
            and not request.situation_ongoing
            and request.question.startswith(_GROQ_FICTIONAL_PREFIX)):
        return None
    question = request.question[len(_GROQ_FICTIONAL_PREFIX):].strip()
    if (not 0 < len(question) <= 500 or redact_direct_identifiers(question) != question
            or "PIÈCES JOINTES TRANSMISES" in question.upper()
            or _question_mentions_saint_etienne(question)):
        return None
    # Ignore the app's selected employer for this explicitly fictional turn.
    # No tenant metadata or stored personal context is needed for national law.
    return request.model_copy(update={"question": question, "employer": "NATIONAL",
                                      "collectivity_id": None})


def _groq_public_local_selection(employer: str, question: str, collectivity_id) -> bool:
    """A selected tenant is not permission to transfer its records.

    Permit the known selector only for a national FPT question. Actual local
    document transfer, history and private payload checks remain independent.
    """
    if not collectivity_id:
        return True
    if not settings.juris_corpus_crosscheck_enabled:
        return False
    if (_fold(str(employer or "")) not in _GROQ_BUILTIN_EMPLOYER_NAMES
            and not (settings.juris_evidence_continuity_enabled and employer == "NATIONAL")):
        return False
    return bool(re.search(
        r"\b(?:fpt|fonction publique territoriale|fonctionnaires? territoria(?:l|le|ux|les)|agents? territoria(?:l|le|ux|les))\b",
        _fold(str(question or "")),
    )) and not _groq_question_requires_local_context(question)


def _groq_question_requires_local_context(question: str) -> bool:
    text = _fold(str(question or ""))
    return _question_mentions_saint_etienne(question) or bool(re.search(
        r"\b(?:reglement interieur|deliberation locale|accord local|actes locaux|"
        r"(?:ma|mon|notre|cette|cet) (?:collectivite|mairie|commune|employeur|metropole))\b",
        text,
    ))


def _groq_only_local_documentary_cards(sources: list[dict]) -> bool:
    if not sources:
        return True
    if not settings.juris_corpus_crosscheck_enabled:
        return False
    return all(
        source.get("source_type") == "LOCAL_DOCUMENT"
        and source.get("founder_approved_text") is True
        and source.get("reference_role") == "FACTUAL_CONTEXT_ONLY"
        and source.get("analysis_eligible") is False
        and source.get("claim_eligible") is False
        and not source.get("transfer_status")
        and _citation_is_valid(source)
        and (source.get("citation_integrity") or {}).get("verification_scope")
            == "TENANT_FOUNDER_APPROVED_EXTRACTED_TEXT_HASH_BOUND"
        for source in sources
    )


def _groq_public_employer_context(employer: str, question: str, legal_context: dict) -> dict | None:
    """A UI employer selection is not itself a local-document transfer.

    Only the existing built-in selectors may use the national public trial
    without sending the employer metadata. Explicit local questions and
    arbitrary employer labels retain the existing provider restriction.
    """
    if employer == "NATIONAL":
        return legal_context
    if _fold(str(employer or "")) not in _GROQ_BUILTIN_EMPLOYER_NAMES:
        return None
    if _groq_question_requires_local_context(question):
        return None
    public_context = dict(legal_context)
    state = public_context.get("contexte_conversationnel_juridique")
    if isinstance(state, dict):
        public_context["contexte_conversationnel_juridique"] = {
            **state, "employeur_selectionne": None,
        }
    public_context["employer_document_scope"] = "NATIONAL_CORPUS_ONLY"
    public_context["research_priorities"] = [
        priority for priority in public_context.get("research_priorities", [])
        if priority != "VALIDATED_LOCAL_COLLECTIVITY_ACTS_AND_DOCUMENTS"
    ]
    # A model-generated research axis can still contain the local employer.
    # Do not silently rewrite that axis or send it to the public trial.
    serialized = json.dumps(public_context, ensure_ascii=False, default=str)
    if _question_mentions_saint_etienne(serialized.replace("_", " ")):
        return None
    return public_context


def _france_today() -> date:
    return datetime.now(ZoneInfo("Europe/Paris")).date()


def _case_law_reference_date(
    period_start: date | None,
    period_end: date | None,
    situation_ongoing: bool,
    today: date,
) -> date | None:
    """Use today for continuing situations; otherwise use the known facts date."""
    if situation_ongoing and period_start:
        return today
    return period_end or period_start


def _local_document_reference_dates(
    period_start: date | None,
    period_end: date | None,
    today: date,
) -> list[tuple[date, str]]:
    """Check local acts at the facts-period endpoints and against today's rules."""
    roles: dict[date, str] = {}
    if period_start:
        roles[period_start] = "START"
    if period_end:
        roles[period_end] = "END"
    roles.setdefault(today, "CURRENT")
    return sorted(roles.items())


def _analysis_mode(question_intent: str, facts_date_provided: bool) -> str:
    if facts_date_provided:
        return "CASE_SPECIFIC"
    if question_intent == "PERSONAL_CASE":
        return "PERSONAL_CASE_WITHOUT_FACTS_DATE"
    return "GENERAL_CURRENT_LAW_WITHOUT_FACTS_DATE"


def _permanent_source_temporal_metadata(
    item: dict, facts_reference_date: date | None,
) -> tuple[str | None, str | None]:
    status = item.get("temporal_status")
    explanation = None
    document_kind = str(item.get("document_kind") or "").upper()
    if document_kind == "ADMIN_CASELAW":
        raw_date = item.get("signature_date")
        if status == "DECISION_POSTERIOR_TO_REQUESTED_DATE":
            return (
                "DECISION_AFTER_RETRIEVAL_DATE",
                "Date de décision postérieure à la date de recherche : source écartée en attendant une vérification.",
            )
        status = decision_temporal_status(
            str(raw_date) if raw_date else None, facts_reference_date,
        )
        if status == "DECISION_POSTERIOR_TO_FACTS":
            explanation = (
                "Décision postérieure aux faits : elle peut éclairer l'interprétation du droit antérieur, "
                "mais ne prouve pas à elle seule la règle applicable à la date des faits."
            )
        elif status == "DECISION_DATE_UNKNOWN":
            explanation = (
                "Date de décision non vérifiée : ne pas lui attribuer de portée temporelle certaine."
            )
    elif facts_reference_date and document_kind in {
        "CODE", "LAW", "ORDONNANCE", "DECREE", "ORDER",
    }:
        raw_requested_date = item.get("requested_date")
        try:
            retrieved_for_date = (
                raw_requested_date
                if isinstance(raw_requested_date, date)
                else date.fromisoformat(str(raw_requested_date)[:10])
            )
        except (TypeError, ValueError):
            retrieved_for_date = None
        if retrieved_for_date != facts_reference_date:
            valid_from = item.get("valid_from")
            valid_to = item.get("valid_to")
            try:
                valid_from = (
                    valid_from if isinstance(valid_from, date)
                    else date.fromisoformat(str(valid_from)[:10]) if valid_from else None
                )
                valid_to = (
                    valid_to if isinstance(valid_to, date)
                    else date.fromisoformat(str(valid_to)[:10]) if valid_to else None
                )
            except (TypeError, ValueError):
                valid_from = valid_to = None
            if valid_from and facts_reference_date < valid_from:
                status = "NOT_YET_EFFECTIVE"
                explanation = (
                    f"Cette version n'était pas encore applicable au {facts_reference_date.isoformat()}."
                )
            elif valid_to and facts_reference_date > valid_to:
                status = "NO_LONGER_IN_FORCE"
                explanation = (
                    f"La période de validité enregistrée pour cette version était terminée au {facts_reference_date.isoformat()}."
                )
            elif valid_from and valid_to:
                independently_verified = (
                    item.get("applicability_verified_for_date") is True
                    or item.get("version_status_for_facts_date") == "IN_FORCE"
                )
                if independently_verified:
                    status = "IN_FORCE_ON_FACTS_DATE"
                    explanation = (
                        f"Les bornes de validité couvrent le {facts_reference_date.isoformat()} "
                        "et le statut d'applicabilité à cette date est vérifié indépendamment."
                    )
                else:
                    status = "TEMPORAL_SCOPE_INCOMPLETE"
                    explanation = (
                        f"Les bornes identifient une version couvrant le {facts_reference_date.isoformat()}, "
                        "mais ne suffisent pas à établir son applicabilité juridique. Le statut à cette date, "
                        "le champ d'application et les éventuelles dispositions transitoires restent à vérifier."
                    )
            else:
                status = "TEMPORAL_SCOPE_INCOMPLETE"
                explanation = (
                    "Les bornes de validité de cette version ne permettent pas de vérifier son applicabilité à la date des faits."
                )
    return status, explanation


def _classify_permanent_source_scope(
    source: dict, target_versant: str, *, agent_status=None,
    agent_working_time_status=None, allow_general_framework_claims=False,
    disciplinary_scope_enabled=False, disciplinary_subject_functionary=False,
) -> dict:
    """Reuse ingestion-time scope for verified Open Data decisions.

    Administrative decisions are classified against their complete XML text at
    ingestion. Reclassifying only a retrieved passage can lose the branch marker
    and silently discard an otherwise qualified decision. Trust that stored
    result only for the exact official XML ingestion path and verified status.
    """
    metadata = source.get("raw_metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    stored_scope = str(metadata.get("public_service_scope") or "").upper()
    trusted_open_data_case = (
        source.get("source_type") == "OTHER_OFFICIAL"
        and source.get("document_kind") == "ADMIN_CASELAW"
        and source.get("source_status") == "OFFICIAL_XML_IMPORTED"
        and metadata.get("import_method") == "JUSTICE_ADMINISTRATIVE_OPEN_DATA_XML"
        and stored_scope in {"FPT", "FPE", "FPH", "COMMON_PUBLIC_SERVICE"}
    )
    if trusted_open_data_case:
        applicable = stored_scope == "COMMON_PUBLIC_SERVICE" or stored_scope == target_versant
        evidence = metadata.get("scope_evidence")
        return {
            "scope": stored_scope,
            "evidence": evidence if isinstance(evidence, list) else [],
            "analysis_eligible": applicable,
            "claim_eligible": applicable,
        }
    scope = classify_public_service_scope(
        source, target_versant=target_versant,
        agent_status=agent_status, agent_working_time_status=agent_working_time_status,
        allow_general_framework_claims=allow_general_framework_claims,
        disciplinary_scope_enabled=disciplinary_scope_enabled,
        disciplinary_subject_functionary=disciplinary_subject_functionary,
    )
    if source.get("source_type") in {"LEGIFRANCE_LEGI", "LEGIFRANCE_LODA"}:
        if not is_verified_stored_normative_version(source):
            scope["claim_eligible"] = False
    return scope


def _is_usable_general_guidance_source(source: dict) -> bool:
    """Identify guidance whose reference can be shown as documentary context."""
    if not isinstance(source, dict):
        return False
    if source.get("source_type") not in {"SERVICE_PUBLIC_PART", "INSTITUTIONAL_GUIDANCE"}:
        return False
    if (
        source.get("content_kind") != "FULL_TEXT"
        or not _citation_is_valid(source)
        or source.get("research_axis_relevant", True) is False
        or source.get("general_info_eligible") is not True
        or source.get("version_status") in {"REPEALED", "NOT_IN_FORCE"}
    ):
        return False
    assurance = source.get("legal_assurance")
    return (
        isinstance(assurance, dict)
        and assurance.get("usable_for_interpretation") is True
        and assurance.get("claim_eligible") is False
    )


def _is_usable_permanent_source(source: dict, permanent_source_ids: set) -> bool:
    """Apply the final corpus-source eligibility gate, including historical versions."""
    if (
        source.get("source_id") not in permanent_source_ids
        or source.get("content_kind") != "FULL_TEXT"
        or not _citation_is_valid(source)
        or source.get("analysis_eligible") is not True
        or source.get("claim_eligible", True) is False
        or source.get("research_axis_relevant", True) is False
    ):
        return False
    temporal_status = source.get("temporal_status")
    if temporal_status in {
        "IN_FORCE_ON_REQUESTED_DATE",
        "IN_FORCE_ON_FACTS_DATE",
        "DECISION_AVAILABLE_BY_REQUESTED_DATE",
        "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
        "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
    }:
        return True
    return (
        temporal_status == "TEMPORAL_SCOPE_INCOMPLETE"
        and source.get("general_info_eligible") is True
        and source.get("version_status") not in {"REPEALED", "NOT_IN_FORCE"}
    )


_AI_ELIGIBLE_TEMPORAL_STATUSES = frozenset({
    "IN_FORCE_ON_REQUESTED_DATE",
    "IN_FORCE_ON_FACTS_DATE",
    "DECISION_AVAILABLE_BY_REQUESTED_DATE",
    "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
    "DECISION_POSTERIOR_TO_FACTS",
    "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
    "VERIFIED_APPLICABLE",
})


def _generation_reference_role(source: dict) -> dict:
    """Apply identical temporal limits to live and stored case-law context.

    The role is a presentation/admissibility restriction, never a new proof of
    applicability. Do not mutate the source used by other retrieval stages.
    """
    if source.get("public_service_scope") == "GENERAL_PUBLIC_SERVICE":
        return {**source, "reference_role": "GENERAL_PUBLIC_SERVICE_CONTEXT_ONLY"}
    if (
        source.get("source_type") == "LEGIFRANCE_CETAT_FULL_TEXT"
        or source.get("document_kind") == "ADMIN_CASELAW"
    ) and source.get("temporal_status") == "DECISION_POSTERIOR_TO_FACTS":
        return {**source, "reference_role": "INTERPRETIVE_CONTEXT_ONLY", "claim_eligible": False}
    return source


def _ai_source_temporally_eligible(source: dict) -> bool:
    """Keep corpus versions proven applicable on the facts date in the AI evidence set."""
    if not isinstance(source, dict):
        return False
    status = source.get("temporal_status")
    return (
        status in _AI_ELIGIBLE_TEMPORAL_STATUSES
        or (
            status == "VERSION_RETRIEVED_AT_REQUESTED_DATE"
            and (
                source.get("applicability_verified_for_date") is True
                or source.get("version_status") == "IN_FORCE"
            )
        )
        or (
            status == "TEMPORAL_SCOPE_INCOMPLETE"
            and source.get("general_info_eligible") is True
        )
    )


def classify_question_intent(question: str) -> str:
    """Classify whether the current turn describes an individual event or asks for general rules.

    This is a conservative routing heuristic, not a legal or semantic judgement.
    It distinguishes an individual situation from a general question; it does
    not make the facts date mandatory. Hypothetical employer powers remain general.
    """
    text = " ".join(str(question or "").casefold().split())
    if not text:
        return "GENERAL_INFORMATION"

    personal_event_patterns = (
        r"\bon ne me (?:paie|paye|compense|donne)\b",
        r"\bon m['’]a (?:refusé|sanctionné|notifié|imposé|retiré|placé|licencié|convoqué)\b",
        r"\b(?:un|l[’'])(?:\s+)?usager m[’']a (?:agressé|agressée|frappé|frappée|menacé|menacée)\b",
        r"\bje (?:n['’]ai pas (?:été payé|reçu|touché|obtenu)|ne suis pas payé|ne touche pas|subis)\b",
        # A named hierarchical colleague may be the person who conducted the
        # individual evaluation; this remains a personal case even without its date.
        r"\bmon\s+(?:agent|responsable|chef|supérieur hiérarchique|superieur hierarchique)\b.{0,100}\bm['’]a(?:s)? fait\b.{0,100}\b(?:évaluation|evaluation|entretien professionnel|compte rendu)\b",
        r"\bmon\s+(?:chef|responsable|supérieur hiérarchique|superieur hierarchique)\b.{0,100}\b(?:a fait|a rédigé|a redige|a établi|a etabli|a transmis)\b.{0,100}\b(?:rapport|signalement|compte rendu)\b.{0,80}\bcontre moi\b",
        r"\bmon\s+(?:chef|responsable|supérieur|superieur|supérieur hiérarchique|superieur hierarchique)\b.{0,100}\bm['’]?\s*a(?:s)?\s+(?:fait|rédigé|redige|établi|etabli|transmis)\b.{0,100}\b(?:rapport|signalement|compte rendu)\b",
        r"\bj['’]ai (?:été sanctionné|été licencié|été convoqué|été refusé|reçu|déposé|contesté|effectué)\b",
        r"\b(?:mon employeur|ma collectivité) (?:refuse|ne me paie|ne me paye|m['’]a refusé|m['’]a sanctionné|a refusé|a rejeté)\b.{0,100}\b(?:ma demande|mon congé|ma rémunération|ma protection fonctionnelle|mon recours|ma réintégration)\b",
        r"\b(?:mon employeur|ma collectivité) refuse de me (?:payer|verser|compenser)\b",
        r"\b(?:mon|ma|mes)\s+[\wÀ-ÿ'’-]{2,40}\s+(?:a été|ont été)\s+(?:refusé|refusée|refusés|refusées|retiré|retirée|supprimé|supprimée|notifié|notifiée|rejeté|rejetée|suspendu|suspendue)\b",
        r"\b(?:ma demande|mon congé|mon arrêt|ma rémunération|mon dossier)\b.{0,80}\b(?:refusé|refusée|refusés|refusées|rejeté|rejetée|suspendu|suspendue)\b",
        r"\b(?:j['’]ai reçu|on m['’]a notifié|on m['’]a adressé)\b.{0,80}\b(?:refus|décision|sanction|notification|convocation)\b",
        r"\b(?:dans mon cas|dans ma situation|concernant mon dossier)\b",
        # Union representatives often describe a member's case in the third person.
        r"\b(?:il|elle)\s+(?:nous|me)\s+(?:a demandé|a demande|demande)\s+de\s+(?:l['’]\s*(?:aider|accompagner|assister)|(?:le|la)\s+d[ée]fendre)\b",
        r"\b(?:un|une|l['’])\s*agent(?:e)?\b.{0,100}\b(?:a eu|a reçu|a subi|a été|fait l['’]objet|s['’]est vu|subit|rencontre)\b",
        r"\b(?:un|une|l['’])\s*agent(?:e)?\b.{0,100}\b(?:sa demande|son congé|sa rémunération|sa protection fonctionnelle)\b.{0,50}\b(?:refusé|refusée|rejeté|rejetée|suspendu|suspendue)\b",
    )
    added_duties_declared = (
        settings.juris_indemnity_research_trial_enabled
        and settings.juris_structured_case_facts_enabled
        and bool(re.search(r"\bje (?:remplace|reprends|assume|cumule|assure)\b", _fold(text)))
        and bool(added_duties_compensation_axes(question))
    )
    if (added_duties_declared or describes_personal_document_dispute(question)
            or any(re.search(pattern, text) for pattern in personal_event_patterns)):
        return "PERSONAL_CASE"

    # A question about what an employer may generally do is not evidence that
    # the user has personally received a refusal or decision.
    return "GENERAL_INFORMATION"


def question_needs_case_date(question: str) -> bool:
    """Compatibility wrapper: identify a personal case without requiring its date."""
    return classify_question_intent(question) == "PERSONAL_CASE"

def filter_irrelevant_sources_for_display(sources: list[dict]) -> list[dict]:
    """Exclude sources explicitly unrelated to every independently searched axis."""
    return [
        source for source in sources
        if source.get(
            "research_axis_relevant",
            source.get("ihts_relevant") is not False and source.get("topic_relevant") is not False,
        )
    ]



def _public_relevance_trial_candidates(sources: list[dict]) -> list[dict]:
    """Public, intact, in-scope evidence only; never grant a new legal role."""
    return [
        source for source in sources
        if _is_public_documentary_source(source)
        and source.get("analysis_eligible") is True
        and _citation_is_valid(source)
        and (
            _ai_source_temporally_eligible(source)
            or (source.get("source_type") == "CGFP_SNAPSHOT"
                and source.get("reference_role") == "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
                and source.get("general_info_eligible") is True)
        )
        and (source.get("claim_eligible") is not False
             or source.get("reference_role") in {
                 "NON_NORMATIVE_CONTEXT_ONLY", "INTERPRETIVE_CONTEXT_ONLY",
             })
        and any(str(source.get(key) or "").strip()
                for key in ("analysis_excerpt", "excerpt", "text", "full_text"))
    ]


def _public_relevance_trial_shortlist(sources: list[dict], *, question: str,
                                      research_axes: list[str], limit: int) -> list[dict]:
    """Alternate the two pools within the existing local inference budget."""
    ranked = rerank_legal_evidence_sources(sources, question=question, research_axes=research_axes)
    retained = [source for source in ranked if source.get("research_axis_relevant") is not False]
    rejected = [source for source in ranked if source.get("research_axis_relevant") is False]
    selected = []
    limit = max(2, min(100, limit))
    for index in range(max(len(retained), len(rejected))):
        for pool in (retained, rejected):
            if index < len(pool):
                selected.append(pool[index])
                if len(selected) == limit:
                    return selected
    return selected


def _reopen_ranked_public_candidates(sources: list[dict], ranked: list[dict]) -> list[dict]:
    """Admit ranked candidates for review, not as confirmed legal conclusions."""
    ranked_objects = {id(source) for source in ranked}
    reopened = []
    for source in sources:
        if id(source) in ranked_objects and source.get("research_axis_relevant") is False:
            candidate = {**source, "research_axis_relevant": True,
                         "semantic_relevance": "UNASSESSED", "relevance_trial_candidate": True}
            # Unknown axis binding is not evidence that every axis is supported.
            # The existing per-claim citation and entailment checks still decide.
            candidate.pop("research_axis_matches", None)
            reopened.append(candidate)
        else:
            reopened.append(source)
    return reopened


def _corpus_review_candidates(sources: list[dict]) -> list[dict]:
    """Reuse the public review lane and explicitly approved guides as context."""
    eligible = {id(source) for source in _public_relevance_trial_candidates(sources)}
    return [
        source for source in sources
        if id(source) in eligible or (
            source.get("source_type") == "INSTITUTIONAL_GUIDANCE"
            and not _is_private_test_source(source)
            and source.get("analysis_eligible") is True
            and source.get("claim_eligible") is False
            and source.get("reference_role") == "NON_NORMATIVE_CONTEXT_ONLY"
            and _groq_standard_source(source)
            and _is_usable_general_guidance_source({**source, "research_axis_relevant": True})
        )
    ]


def _review_passage_matches(source: dict, points: list[str]) -> list[str]:
    passage = source.get("analysis_excerpt") or source.get("excerpt") or source.get("text") or ""
    if not isinstance(passage, str):
        return []
    return [point for point in points if _passage_supports_research_point(point, passage[:8500])]


def _restore_local_review_candidates(sources: list[dict], points: list[str]) -> list[dict]:
    """Review only already tenant-scoped, approved documentary excerpts locally.

    This cannot authorize transfer or promote a municipal document to proof.
    A positive literal passage match is required before lifting a topic veto.
    """
    reviewed = []
    for source in sources:
        if source.get("research_axis_relevant") is False and source.get("source_type") == "LOCAL_DOCUMENT":
            matches = _review_passage_matches(source, points)
            if matches:
                candidate = {**source, "research_axis_relevant": True,
                             "semantic_relevance": "UNASSESSED",
                             "research_axis_matches": matches}
                if _approved_local_documentary_cards([candidate]):
                    reviewed.append({**candidate, "local_review_candidate": True})
                    continue
        reviewed.append(source)
    return reviewed


def _semantic_hard_topic_exclusion(
    question: str, source: dict, target_versant: str = "FPT",
    *, research_axes: list[str] | None = None,
) -> bool:
    """Prevent a model relevance verdict from crossing explicit legal-mechanism boundaries."""
    duties = added_duties_compensation_axes(question) if str(target_versant).upper() == "FPT" else []
    number = str(source.get("official_number") or "")
    if duties and settings.juris_structured_case_facts_enabled and settings.juris_indemnity_research_trial_enabled:
        # A reranking score cannot reinstate a mechanism set aside by an
        # explicit fact or a different question about entitlement.
        if number == "2002-60" and not any("2002-60" in axis for axis in duties):
            return True
        if number == "68-1250" and PUBLIC_PAY_CLAIM_LAW_QUERY not in duties:
            return True
    # A top-ranked, above-threshold cross-encoder candidate is not removed by a
    # lexical topic rule. Only this relevance guard is lifted: temporal, scope,
    # citation-integrity and privacy gates never read the marker.
    if (source.get("cross_encoder_guard_protected") is True
            and not settings.juris_explicit_coverage_enabled):
        return False
    # In explicit-coverage mode a ranking score can improve discovery but
    # must not override the explicit legal-mechanism exclusions below.
    # A CET entitlement is not a right to carry over annual leave after a
    # statutory absence. Reject the exclusive CET instrument for this narrowly
    # identified request, not documents that compare both mechanisms.
    if str(target_versant).upper() == "FPT" and is_annual_leave_report_question(question):
        title = _fold(str(source.get("title") or ""))
        if str(source.get("official_number") or "") == "2004-878" or (
            title.startswith("decret") and "2004 878" in title
        ):
            return True
    if duties:
        title = _fold(str(source.get("title") or ""))
        article = _fold(str(source.get("article") or ""))
        if (
            title.startswith("code general de la fonction publique") and re.match(r"^l822\s", article)
            or number in {"87-602", "2004-777"} and not re.search(r"\b(?:ihts|heures supplementaires)\b", title)
            or re.search(r"\b(?:conge(?:s)? (?:de )?maladie|temps partiel therapeutique|conseil medical)\b", title)
        ):
            return True
    question_topics = _matched_topic_families(str(question or ""))
    source_text = " ".join(
        str(source.get(key) or "")
        for key in ("title", "article", "article_id", "article_number", "text", "full_text", "excerpt")
    )
    source_topics = _matched_topic_families(source_text[:500_000])
    # A recorded balance is a question about the counting period and its
    # rules. An article about pension affiliation or integration into a cadre
    # does not answer that question merely because it mentions hours worked.
    # Keep these sources when a compound question actually raises their topic.
    if (
        is_working_time_balance_question(question)
        and not (question_topics - {"WORKING_TIME"})
        and "NON_COMPLETE_TIME" in source_topics
        and not re.search(r"\b(?:cycles? de travail|compteur|solde d heures|annualisation)\b", _fold(source_text))
        and re.search(r"\b(?:retraites?|affilie|cadres? d emplois)\b", _fold(source_text))
    ):
        return True
    # NBI is a distinct pay mechanism: generic remuneration provisions and
    # documents for national police/gendarmerie cannot ground an FPT NBI answer.
    if "NBI" in question_topics:
        # The semantic model must not restore a document merely because its
        # body incidentally mentions NBI. Reuse the strict NBI instrument
        # allowlist (NBI-titled texts or exact CGFP L712-12/L712-13 articles).
        # Evaluate this mechanism on its own: a compound question may
        # also contain a strict sick-leave or other topic guard that would
        # incorrectly reject genuine NBI evidence before the axis check.
        if not is_topic_relevant_source(
            "NBI", source, target_versant=target_versant,
        ):
            # A NBI-only filter must not erase evidence for a distinct,
            # explicit user topic. Generic remuneration/status query
            # expansions cannot bypass it; require a concrete topic in both
            # the original question and an independent research axis.
            generic_topics = {"NBI", "REMUNERATION", "WORKING_TIME", "CONTRACTUAL_STATUS"}
            independent_topics = question_topics - generic_topics
            evidence = SourceTopicEvidence(source)
            evidence_topics = evidence.features[0]
            independent_match = any(
                "NBI" not in axis_topics
                and bool(axis_topics & independent_topics & evidence_topics)
                and is_topic_relevant_source(
                    axis, source, target_versant=target_versant, topic_evidence=evidence,
                )
                for axis in (research_axes or [])
                if isinstance(axis, str)
                for axis_topics in [_matched_topic_families(axis)]
            )
            if not independent_match:
                return True

    # CITIS (service-related incapacity) is not evidence for ordinary sick leave.
    return (
        "CITIS" in source_topics
        and "CITIS" not in question_topics
        and bool({"SICK_LEAVE", "ORDINARY_SICK_LEAVE"} & question_topics)
    )


SEMANTIC_RELEVANCE_CANDIDATE_LIMIT = 30


def _select_semantic_relevance_candidates(
    sources: list[dict], *, question: str, research_axes: list[str], limit: int = SEMANTIC_RELEVANCE_CANDIDATE_LIMIT,
) -> list[dict]:
    """Give each research axis a fair place in the bounded semantic relevance pass."""
    records = [source for source in sources if isinstance(source, dict)]
    if limit < 1 or len(records) <= limit:
        return records[:max(0, limit)]

    axes = list(dict.fromkeys(
        axis.strip() for axis in research_axes
        if isinstance(axis, str) and axis.strip()
    ))
    per_axis: dict[str, list[dict]] = {}
    if axes and any(isinstance(source.get("research_axis_matches"), (list, tuple, set)) for source in records):
        family_order = (
            "PRIMARY_NORM", "IMPLEMENTING_TEXT", "CASE_LAW",
            "INTERPRETIVE", "OTHER",
        )
        for axis in axes:
            matching = [
                source for source in records
                if axis in (source.get("research_axis_matches") or [])
            ]
            ranked = rerank_legal_evidence_sources(
                matching, question=question, research_axes=[axis],
            )
            family_buckets: dict[str, list[dict]] = {
                family: [] for family in family_order
            }
            for source in ranked:
                source_family = classify_legal_source(source).get("source_family")
                if source.get("content_kind") == "METADATA":
                    bucket = "OTHER"
                elif source_family in {
                    "CONSTITUTIONAL", "EUROPEAN_TREATY", "LAW", "CODE", "ORDONNANCE",
                }:
                    bucket = "PRIMARY_NORM"
                elif source_family in {"DECREE", "ORDER"}:
                    bucket = "IMPLEMENTING_TEXT"
                elif source_family == "ADMIN_CASELAW":
                    bucket = "CASE_LAW"
                elif source_family == "CIRCULAR":
                    bucket = "INTERPRETIVE"
                else:
                    bucket = "OTHER"
                family_buckets[bucket].append(source)

            # Within each axis, alternate available legal families instead of
            # filling the semantic budget with dozens of similar source types.
            # This is only a review-order preference: absence of a family is not
            # treated as a legal gap, and downstream admissibility remains strict.
            diversified: list[dict] = []
            depth = 0
            while True:
                added_at_depth = False
                for family in family_order:
                    bucket = family_buckets[family]
                    if depth < len(bucket):
                        diversified.append(bucket[depth])
                        added_at_depth = True
                if not added_at_depth:
                    break
                depth += 1
            per_axis[axis] = diversified

    selected: list[dict] = []
    selected_keys: set[str] = set()

    def add(source: dict) -> None:
        key = str(source.get("source_id") or f"object:{id(source)}")
        if key in selected_keys or len(selected) >= limit:
            return
        selected_keys.add(key)
        selected.append(source)

    # Round-robin by axis: a long result list for the first query cannot consume
    # the whole 30-document semantic review budget before later axes are examined.
    for depth in range(max(map(len, per_axis.values()), default=0)):
        previous_count = len(selected)
        for axis in axes:
            bucket = per_axis.get(axis, [])
            if depth < len(bucket):
                add(bucket[depth])
                if len(selected) >= limit:
                    return selected
        # A depth can consist entirely of shared results even if later depths
        # still contain complementary evidence for one of the axes.
        if len(selected) == previous_count and not settings.juris_corpus_crosscheck_enabled:
            break

    # Preserve useful cross-cutting sources and fill unused places with the
    # global deterministic ranking. This is candidate ordering only, not a
    # legal-admissibility decision.
    globally_ranked = rerank_legal_evidence_sources(
        records, question=question, research_axes=axes or research_axes,
    )
    for source in globally_ranked:
        add(source)
        if len(selected) >= limit:
            break
    return selected


def _can_ground_claim(source: dict) -> bool:
    return (
        source.get("claim_eligible", True) is not False
        and source.get("reference_role") not in {
            "BASELINE_CONTEXT_ONLY", "INTERPRETIVE_CONTEXT_ONLY",
            "GENERAL_PUBLIC_SERVICE_CONTEXT_ONLY", "NON_NORMATIVE_CONTEXT_ONLY",
            "PERSONAL_CONTEXT_ONLY", "FACTUAL_CONTEXT_ONLY",
        }
    )


def _bound_generation_sources(
    sources: list[dict], research_axes: list[str], limit: int = 12, *,
    exact_ids: frozenset[str] = frozenset(),
    coverage_aspects=(),
    reserve_defense_case_law: bool = False,
    request_grounded: bool = False,
    reserve_linked_norms: bool = False,
    passage_priorities: bool = False,
) -> list[dict]:
    """Bound Gemini input while retaining evidence from independent axes.

    This chooses which existing, already-screened documents the model may cite.
    The rest never become claim evidence. It does not change admissibility,
    dates, source provenance or the tenant-scoped retrieval rules.
    """
    if len(sources) <= max(0, limit):
        return list(sources)
    if limit <= 0:
        return []
    axes = list(dict.fromkeys(
        axis for axis in research_axes
        if isinstance(axis, str) and axis.strip()
    ))
    eligible = [index for index, source in enumerate(sources) if _can_ground_claim(source)]
    eligible_set = set(eligible)
    chosen = set([index for index in eligible if sources[index].get("source_id") in exact_ids][:limit])
    # Classification is derived from the screened input, never a cached or
    # caller-supplied legal_assurance field. No source is mutated in this pass.
    family_by_index = {}

    def source_family(index):
        if index not in family_by_index:
            family_by_index[index] = classify_legal_source(sources[index]).get("source_family")
        return family_by_index[index]

    primary_families = {"CONSTITUTIONAL", "EUROPEAN_TREATY", "LAW", "CODE", "ORDONNANCE"}
    implementing_families = {"DECREE", "ORDER"}
    normative_families = primary_families | implementing_families

    def screened_normative_family(index, *, require_direct=False):
        source = sources[index]
        relevance = source.get("research_axis_relevant")
        if (
            source.get("claim_eligible") is not True
            or relevance is False
            or (require_direct and relevance is not True)
            or source.get("analysis_eligible") is False
            or source.get("content_kind") == "METADATA"
            or _is_private_test_source(source)
            or not _citation_is_valid(source)
        ):
            return None
        family = source_family(index)
        return family if family in normative_families else None

    # Maximize distinct evidence coverage within the fixed input budget.
    # At equal coverage, reserve an admissible normative text before case law.
    # Keep upstream rank within each priority and never broaden eligibility.
    def normative_priority(index):
        return int(screened_normative_family(index, require_direct=True) is not None)
    match_field = "research_axis_evidence_matches" if request_grounded or passage_priorities else "research_axis_matches"
    uncovered = set(axes)
    for index in chosen:
        uncovered.difference_update(sources[index].get(match_field) or ())
    matches = {
        index: set(sources[index].get(match_field) or []) & uncovered
        for index in eligible if index not in chosen
    }
    stored_evidence = {
        index for index in matches
        if passage_priorities and settings.juris_targeted_piste_enabled and matches[index]
        and is_verified_stored_normative_version(sources[index])
    }
    while uncovered and len(chosen) < limit and matches:
        # Under the opt-in, a directly relevant norm with actual uncovered
        # passage evidence precedes a broader decision. Zero-gain norms cannot
        # win and the existing coverage/slot limits remain authoritative.
        match = max(matches, key=lambda index: (
            int(settings.juris_explicit_coverage_enabled
                and match_field == "research_axis_evidence_matches"
                and bool(matches[index] & uncovered)
                and normative_priority(index)),
            len(matches[index] & uncovered), normative_priority(index), index in stored_evidence, -index,
        ))
        newly_covered = matches.pop(match) & uncovered
        if not newly_covered:
            break
        chosen.add(match)
        uncovered -= newly_covered

    if not chosen and eligible:
        chosen.add(eligible[0])

    # An explicitly transferred personal dossier supplies facts only and must
    # not be crowded out by unrelated legal results.
    for index, source in enumerate(sources):
        if len(chosen) >= limit:
            break
        if (
            source.get("transfer_status") == "TRANSMITTED_FOR_THIS_REQUEST"
            and index not in chosen
        ):
            chosen.add(index)
            break

    # Optional framework coverage never displaces mandatory axes or a transferred dossier.
    chosen.update(reserve_framework_sources(sources, coverage_aspects, eligible, chosen, limit))

    # A deterministic plan may have no mandatory axes (coverage={}). Do not
    # let case-law reranking exhaust the source slots in that situation.
    # Preserve up to three already admissible primary norms and one implementing
    # text, without replacing an explicit source or a transferred dossier.
    if settings.juris_corpus_crosscheck_enabled and not axes and limit >= 6:
        for families, maximum in ((primary_families, 3), (implementing_families, 1)):
            candidates = [
                index for index in eligible
                if screened_normative_family(index, require_direct=True) in families
            ]
            already = len(chosen.intersection(candidates))
            for index in candidates:
                if already >= maximum or len(chosen) >= limit:
                    break
                if index not in chosen:
                    chosen.add(index)
                    already += 1

    # Reserve at most one explicit normative dependency within the existing
    # payload. The verifier still checks each premise and their legal link.
    if reserve_linked_norms and len(chosen) < limit:
        source_counts = Counter(item.get("source_id") for item in sources)
        dated_norms = {
            index: sources[index] for index in eligible
            if sources[index].get("requested_effective_date")
            and source_counts[sources[index].get("source_id")] == 1
            and not _is_private_test_source(sources[index])
            and is_verified_stored_normative_version(sources[index])
        }
        for index in sorted(chosen.intersection(dated_norms)):
            origin = dated_norms[index]
            keys, _, _ = graph_queries(build_reference_graph([origin], allow_fragmented=True), limit=3)
            if not keys:
                continue
            matched = linked_reference_sources((
                item for candidate, item in dated_norms.items()
                if candidate not in chosen
                and item["requested_effective_date"] == origin["requested_effective_date"]
                and item.get("version_endpoint") == origin.get("version_endpoint")
            ), keys, allow_fragmented=True)
            if not matched:
                continue
            pairs, _ = prepare_claim_sources([origin, *matched], "FPT")
            target = next((item for item in matched if len(pairs.get(item.get("source_id"), ())) == 1), None)
            if target is not None and len(pairs.get(origin.get("source_id"), ())) == 1:
                chosen.add(next(index for index in eligible if sources[index] is target))
                break

    # Reserve complementary primary/implementing norms on the same research
    # axis, only in remaining slots. A relevant decree can specify conditions
    # absent from a code article; another code article is not a substitute.
    # This is ordering only: never infer a legal dependency or relax admission.
    if axes and len(chosen) < limit:
        def normative_family(index):
            family = screened_normative_family(index)
            if family in primary_families:
                return "PRIMARY"
            if family in implementing_families:
                return "IMPLEMENTING"
            return None

        families = {index: normative_family(index) for index in eligible}
        reserved = 0
        for axis in axes:
            if len(chosen) >= limit or reserved >= 2:
                break
            present = {
                families.get(index) for index in chosen
                if axis in (sources[index].get(match_field) or ())
            } - {None}
            if len(present) > 1:
                continue
            if not present:
                # A decision covering several axes can outrank narrower texts.
                # Reserve a relevant norm for that axis if one exists, using
                # the same two-slot complementary budget.
                has_case_law = any(
                    index in eligible_set
                    and sources[index].get("research_axis_relevant") is True
                    and axis in (sources[index].get(match_field) or ())
                    and source_family(index) == "ADMIN_CASELAW"
                    for index in chosen
                )
                if not has_case_law:
                    continue
                missing = {"PRIMARY", "IMPLEMENTING"}
            else:
                missing = {"IMPLEMENTING" if "PRIMARY" in present else "PRIMARY"}
            for index in eligible:
                if (
                    index not in chosen and families.get(index) in missing
                    and axis in (sources[index].get(match_field) or ())
                ):
                    chosen.add(index)
                    reserved += 1
                    break

    # In a defense/recourse question, retain up to two admissible decisions that
    # addresses an axis already covered by a norm. This is complementary
    # evidence, not an inferred link or a prediction of the dispute's outcome.
    if reserve_defense_case_law and axes and len(chosen) < limit:
        norm_axes = set()
        for index in chosen:
            source = sources[index]
            if index in eligible_set and source_family(index) in normative_families:
                norm_axes.update(source.get(match_field) or ())
        norm_axes.intersection_update(axes)
        id_counts = Counter(source.get("source_id") for source in sources
                            if isinstance(source.get("source_id"), str))
        decisions = []
        for index in eligible:
            source = sources[index]
            if (source.get("source_type") != "LEGIFRANCE_CETAT_FULL_TEXT"
                    and not (source.get("source_type") == "OTHER_OFFICIAL"
                             and source.get("source_key") == "JUSTICE_ADMIN_OPEN_DATA"
                             and source.get("document_kind") == "ADMIN_CASELAW")):
                continue
            if (source.get("content_kind") != "FULL_TEXT"
                    or source.get("claim_eligible") is not True
                    or source.get("research_axis_relevant") is not True
                    or not _is_public_documentary_source(source)
                    or _is_private_test_source(source)
                    or id_counts.get(source.get("source_id")) != 1
                    or not norm_axes.intersection(source.get(match_field) or ())
                    or source.get("temporal_status") not in {
                        "DECISION_AVAILABLE_BY_REQUESTED_DATE",
                        "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
                        "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
                    }):
                continue
            admissible, _ = prepare_claim_sources([source], "FPT")
            if source.get("source_id") in admissible:
                decisions.append(index)
        if decisions and not chosen.intersection(decisions):
            chosen.add(decisions[0])

        # Reserve a second distinct decision only after mandatory axes and
        # complementary norms. Prefer a different covered axis; never infer
        # whether a ruling supports either party from its jurisdiction or title.
        selected_decisions = chosen.intersection(decisions)
        if len(selected_decisions) == 1 and len(chosen) < limit:
            first = sources[next(iter(selected_decisions))]

            def decision_keys(source):
                metadata = source.get("raw_metadata") or {}
                metadata = metadata if isinstance(metadata, dict) else {}
                keys = set()
                for value in (source.get("ecli"), metadata.get("ecli")):
                    if isinstance(value, str) and value.strip():
                        keys.add(("ecli", value.strip().casefold()))
                for value in (source.get("source_id"), source.get("official_source_id")):
                    if isinstance(value, str) and value.strip():
                        keys.add(("id", value.strip().casefold()))
                return keys

            first_keys = decision_keys(first)
            first_axes = set(first.get(match_field) or ())
            alternatives = [
                index for index in decisions
                if index not in chosen and not first_keys.intersection(decision_keys(sources[index]))
            ]
            if alternatives:
                second = max(
                    alternatives,
                    key=lambda index: (
                        len((set(sources[index].get(match_field) or ()) & norm_axes) - first_axes),
                        -index,
                    ),
                )
                chosen.add(second)

    # Preserve one relevant, explicitly non-normative public guide when
    # sufficient slots remain after reserving complementary legal evidence. It improves explanation without giving the
    # model any additional citable legal authority or transferring private data.
    if eligible and limit - len(chosen) >= 2:
        for index, source in enumerate(sources):
            if (
                index not in chosen
                and not _is_private_test_source(source)
                and source.get("source_type") in {"SERVICE_PUBLIC_PART", "INSTITUTIONAL_GUIDANCE"}
                and source.get("reference_role") == "NON_NORMATIVE_CONTEXT_ONLY"
                and source.get("claim_eligible") is False
                and source.get("analysis_eligible") is not False
                and source.get("research_axis_relevant") is True
                and _citation_is_valid(source)
                and (source.get("legal_assurance") or {}).get("usable_for_interpretation") is True
            ):
                chosen.add(index)
                break

    # In grounded mode, spend the remaining slots on passage-backed candidates
    # before theme-only matches. Keep the existing fallback order when no such
    # candidates exist; this is prioritization, not a new admissibility gate.
    grounded_fillers = [
        index for index in eligible
        if (request_grounded or passage_priorities) and axes
        and set(sources[index].get(match_field) or ()).intersection(axes)
    ]
    for index in (*grounded_fillers, *eligible, *range(len(sources))):
        if len(chosen) >= limit:
            break
        chosen.add(index)
    return [source for index, source in enumerate(sources) if index in chosen]


async def apply_semantic_source_relevance(
    *, question: str, research_axes: list[str], sources: list[dict],
    target_versant: str = "FPT", allow_local_documents: bool = False,
    usage_events: list[dict] | None = None,
    remaining_budget: float | None = None,
    exact_ids: frozenset[str] = frozenset(),
    semantic_priority: bool = False,
    groq_public_request: bool = False,
    groq_standard_request: bool = False,
) -> None:
    """Apply provider relevance verdicts while preserving lexical fallback on provider failure."""
    for source in sources:
        # Preserve the source-family-specific lexical baseline computed by the
        # caller. Standalone uses still receive the deterministic fallback.
        if "research_axis_relevant" not in source:
            source["research_axis_relevant"] = _source_relevant_for_target(
                research_axes, source, target_versant,
            )
        if not semantic_priority and _semantic_hard_topic_exclusion(
            question, source, target_versant=target_versant, research_axes=research_axes,
        ):
            source["research_axis_relevant"] = False
            source["semantic_relevance"] = "BLOCKED_BY_TOPIC_GUARD"
    timeout = JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS
    if remaining_budget is not None:
        timeout = min(timeout, remaining_budget)
    if timeout <= 0:
        return
    try:
        semantic_sources = [
            source for source in sources
            if not _is_private_test_source(source)
            and source.get("source_id") not in exact_ids
            and (
                allow_local_documents or source.get("source_type") not in {
                    "LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT", "PERSONAL_DOCUMENT",
                }
            )
        ]
        semantic_candidates = _select_semantic_relevance_candidates(
            semantic_sources, question=question, research_axes=research_axes,
        )
        if not semantic_candidates:
            return
        semantic_verdicts = await asyncio.wait_for(
            evaluate_source_relevance(
                question=question,
                research_axes=research_axes,
                sources=semantic_candidates,
                **({"groq_public_request": True} if groq_public_request and not allow_local_documents else {}),
                **({"groq_standard_request": True} if groq_standard_request and not allow_local_documents else {}),
                **_provider_usage_kwargs(evaluate_source_relevance, usage_events if usage_events is not None else []),
            ),
            timeout=timeout,
        )
        for source in sources:
            if source.get("source_id") in exact_ids:
                continue
            verdict = semantic_verdicts.get(source.get("source_id"))
            if semantic_priority:
                from .semantic_first import semantic_relevance_priority
                semantic_relevance_priority(source, verdict)
                continue
            if verdict in {"DIRECT", "CONTEXTUAL"}:
                if _semantic_hard_topic_exclusion(
                    question, source, target_versant=target_versant, research_axes=research_axes,
                ):
                    source["research_axis_relevant"] = False
                    source["semantic_relevance"] = "BLOCKED_BY_TOPIC_GUARD"
                else:
                    source["research_axis_relevant"] = True
                    source["semantic_relevance"] = verdict
            elif verdict == "UNCERTAIN":
                # Uncertainty is not positive relevance evidence: keep the lexical result.
                source["semantic_relevance"] = verdict
            elif verdict == "IRRELEVANT":
                # A probabilistic negative verdict must not erase a positive
                # deterministic lexical/topic match. It may annotate the source,
                # but only deterministic guards can make that baseline ineligible.
                if source.get("research_axis_relevant") is not True:
                    source["research_axis_relevant"] = False
                source["semantic_relevance"] = verdict
    except (AIProviderUnavailable, asyncio.TimeoutError) as exc:
        # The semantic pass is optional; retain the deterministic lexical assessment.
        logger.warning("Semantic source relevance unavailable; using lexical fallback (error_type=%s).", type(exc).__name__)


def _source_relevant_to_any_research_axis(
    research_queries: list[str], source: dict, target_versant: str = "FPT",
    *, topic_evidence: SourceTopicEvidence | None = None,
) -> bool:
    """Require topic relevance while preserving independent axes in compound questions."""
    queries = [query for query in research_queries if isinstance(query, str) and query.strip()]
    topic_evidence = topic_evidence or SourceTopicEvidence(source)
    if str(target_versant).upper() == "FPT" and any(
        is_complementary_working_time_authority(query, source)
        and is_topic_relevant_source(query, source, target_versant=target_versant, topic_evidence=topic_evidence)
        for query in queries
    ):
        return True
    ihts_queries = [query for query in queries if is_ihts_question(query)]
    # A genuinely independent, topic-specific axis may keep its own evidence
    # even when the same user request also contains an IHTS question.
    non_ihts_topic_queries = [
        query for query in queries
        if not is_ihts_question(query)
        and bool(_matched_topic_families(query) - {"WORKING_TIME", "REMUNERATION"})
    ]
    if any(
        is_topic_relevant_source(query, source, target_versant=target_versant, topic_evidence=topic_evidence)
        for query in non_ihts_topic_queries
    ):
        return True
    # In a compound request, a distinct remuneration axis can support a
    # source in its own right. Require a positive shared topic, not merely
    # the loose WORKING_TIME <-> REMUNERATION bridge or an unclassified hit.
    # This is discovery relevance only; no scope, temporal, integrity or
    # claim-evidence gate is changed.
    if (settings.juris_explicit_coverage_enabled
            and str(target_versant or "FPT").upper() == "FPT"
            and ihts_queries):
        source_topics = topic_evidence.features[0]
        if any(
            "REMUNERATION" in _matched_topic_families(query)
            and "REMUNERATION" in source_topics
            and is_topic_relevant_source(
                query, source, target_versant=target_versant, topic_evidence=topic_evidence,
            )
            for query in queries if not is_ihts_question(query)
        ):
            return True
    # Broad/unspecific query variants cannot override the hard IHTS guard.
    if ihts_queries and not is_ihts_relevant_source(
        ihts_queries[0], source, target_versant=target_versant,
    ):
        return False
    return any(
        is_topic_relevant_source(query, source, target_versant=target_versant, topic_evidence=topic_evidence)
        for query in queries
    )


def _source_relevant_for_target(
    research_queries: list[str], source: dict, target_versant: str,
    *, topic_evidence: SourceTopicEvidence | None = None,
) -> bool:
    # Keep the historical two-argument FPT call contract for existing adapters
    # and tests; FPE/FPH must not inherit FPT-specific retrieval guards.
    extra = {"topic_evidence": topic_evidence} if topic_evidence is not None else {}
    if str(target_versant or "FPT").upper() == "FPT":
        return _source_relevant_to_any_research_axis(research_queries, source, **extra)
    return _source_relevant_to_any_research_axis(
        research_queries, source, target_versant, **extra,
    )


def _verified_local_norms(rows, target, *, agent_status=None):
    """Yield only applicable public versions with a continuous authenticated excerpt."""
    for batch in rows:
        for item in batch:
            if (not isinstance(item, dict) or _is_private_test_source(item)
                    or not is_verified_stored_normative_version(item)):
                continue
            excerpt, full = item.get("excerpt"), item.get("full_text")
            if not isinstance(excerpt, str) or not isinstance(full, str):
                continue
            excerpt = " ".join(excerpt.split())
            if len(excerpt) < 20 or excerpt not in " ".join(full.split()):
                continue
            scope = _classify_permanent_source_scope(
                item, target, **({"agent_status": agent_status} if agent_status else {}),
            )
            if scope.get("analysis_eligible") is True and scope.get("claim_eligible") is True:
                yield item


def _local_normative_coverage(rows: list[list[dict]], axes: list[str], target: str,
                              *, require_passage=False, agent_status=None) -> bool:
    """Route discovery only. Every point needs an applicable source."""
    if not axes or not target:
        return False
    return not _missing_local_points(list(_verified_local_norms(rows, target, agent_status=agent_status)), axes, target,
                                     require_passage=require_passage)


def _missing_local_points(candidates, points, target, *, require_passage):
    return [point for point in points if not any(
        _source_relevant_for_target([point], item, target)
        and (not require_passage or _passage_supports_research_point(point, item["excerpt"]))
        for item in candidates
    )]


def _defense_refinement_case_law(
    live_decisions: list[dict], stored_batches: list[list[dict]], axes: list[str],
    *, context: dict,
) -> list[dict]:
    """Reserve at most two existing planner slots for relevant public decisions.

    Discovery only: no inferred polarity, no additional retrieval or provider
    call, no promotion of an excerpt to claim evidence.
    """
    facets = context.get("aspects_demandes")
    if (context.get("versant_fonction_publique") != "FPT"
            or context.get("requested_response_mode") in ("GENERAL_DEFINITION", "GENERAL_LEGAL_FRAMEWORK")
            or not isinstance(facets, list) or "RECOURS" not in facets):
        return []
    chosen, seen = [], set()
    distinct_axes = list(dict.fromkeys(axis for axis in axes if isinstance(axis, str) and axis.strip()))
    first_coverage = set()
    backup = None
    for batch in (live_decisions, *stored_batches):
        for item in batch:
            if not isinstance(item, dict):
                continue
            if (item.get("source_type") != "LEGIFRANCE_CETAT_FULL_TEXT"
                    and not (item.get("source_type") == "OTHER_OFFICIAL"
                             and item.get("source_key") == "JUSTICE_ADMIN_OPEN_DATA"
                             and item.get("document_kind") == "ADMIN_CASELAW")):
                continue
            payload = item.get("raw_payload")
            if (item.get("content_kind") != "FULL_TEXT"
                    or _is_private_test_source(item)
                    or (isinstance(payload, dict) and payload.get("private_test_only"))
                    or not _citation_is_valid(item)
                    or not _is_public_documentary_source(item)
                    or not any(isinstance(item.get(key), str) and item[key].strip()
                               for key in ("excerpt", "text", "full_text"))):
                continue
            identity = item.get("official_source_id") or item.get("source_version_id") or item.get("source_id")
            if not isinstance(identity, str) or not identity.strip() or identity in seen:
                continue
            scope = _classify_permanent_source_scope(item, "FPT")
            if scope.get("analysis_eligible") is not True or not _source_relevant_for_target(axes, item, "FPT"):
                continue
            seen.add(identity)
            if not chosen:
                chosen.append(item)
                if len(distinct_axes) > 1:
                    first_coverage = {
                        axis for axis in distinct_axes
                        if _source_relevant_for_target([axis], item, "FPT")
                    }
                continue
            if len(distinct_axes) <= 1 or len(first_coverage) == len(distinct_axes):
                return [chosen[0], item]
            if backup is None:
                backup = item
            # Reuse the same relevance gate to diversify the second discovery
            # slot. Coverage is not a finding of legal applicability or polarity.
            if first_coverage and any(
                _source_relevant_for_target([axis], item, "FPT")
                for axis in distinct_axes if axis not in first_coverage
            ):
                return [chosen[0], item]
    return [*chosen, backup] if backup is not None else chosen


def _refinement_public_evidence(live: list[dict], stored: list[list[dict]], *,
                                limit: int, include_indexed: bool) -> list[dict]:
    """Share the existing public discovery budget with verified national corpus hits."""
    public = [item for item in live if _is_public_documentary_source(item)]
    if not include_indexed or limit <= 0:
        return public[:max(0, limit)]
    indexed = []
    seen = {item.get("source_version_id") or item.get("official_source_id") or item.get("source_id")
            for item in public}
    for batch in stored:
        for item in batch:
            identity = item.get("source_version_id") or item.get("source_id")
            if (not identity or identity in seen or not is_verified_stored_normative_version(item)
                    or _is_private_test_source(item)
                    or any(record.get("private_test_only") or record.get("transfer_status")
                           for record in (item, _source_metadata(item), item.get("raw_payload") or {})
                           if isinstance(record, dict))):
                continue
            seen.add(identity)
            indexed.append(item)
            break  # At most one verified indexed hit per initial query.
        if len(indexed) >= min(3, limit):
            break
    return [*public[:limit - len(indexed)], *indexed]


def _needs_research_refinement(rows: list[list[dict]], axes: list[str], target: str,
                               official_hits: list[dict], *, unified_coverage: bool = False,
                               request_grounded: bool = False) -> bool:
    """Distinguish a nonempty result set from coverage of independent issues.

    Official hits are discovery hints here, not evidence of applicability.
    The existing downstream validation remains responsible for every claim.
    """
    if not official_hits and not any(rows):
        return True
    distinct_axes = list(dict.fromkeys(axis for axis in axes if isinstance(axis, str) and axis.strip()))
    if not distinct_axes:
        return False
    # A single-axis personal case can also have only unrelated retrieval hits.
    # The caller still applies the existing intent, cooldown and time budget gates.
    public_hits = [
        item for item in official_hits
        if isinstance(item, dict) and not _is_private_test_source(item)
    ]
    if unified_coverage:
        passages = []
        for source in [*public_hits, *(item for batch in rows for item in batch)]:
            if not isinstance(source, dict) or _is_private_test_source(source):
                continue
            verified_version = (
                is_verified_stored_normative_version(source)
                or (source.get("applicability_verified_for_date") is True
                    and (source.get("source_type") == "LEGIFRANCE_API" and _live_code_citation_is_valid(source)
                         or source.get("source_type") == "LEGIFRANCE_LODA"
                         and bool(source.get("source_id")) and len(source.get("full_text") or "") >= 80))
            )
            if not verified_version:
                continue
            scope = (
                classify_public_service_scope(source, target_versant=target)
                if request_grounded and source.get("source_type") == "LEGIFRANCE_LODA"
                and source.get("applicability_verified_for_date") is True
                and any(source is hit for hit in public_hits)
                else _classify_permanent_source_scope(source, target)
            )
            if scope.get("claim_eligible") is not True:
                continue
            full_text = " ".join(str(source.get("full_text") or source.get("text") or "").split())
            passage = " ".join(str(source.get("analysis_excerpt") or source.get("excerpt") or "").split())
            if len(passage) >= 20 and passage in full_text:
                passages.append(passage)
        for axis in distinct_axes:
            if not any(_passage_supports_research_point(axis, passage, request_grounded=request_grounded)
                       for passage in passages):
                return True
        return False
    for axis in distinct_axes:
        if _local_normative_coverage(rows, [axis], target):
            continue
        if any(_source_relevant_for_target([axis], item, target) for item in public_hits):
            continue
        return True
    return False


def _uncovered_regulatory_leads(rows: list[list[dict]], leads: list[str], target: str) -> list[str]:
    """Only suppress redundant discovery, never certify a whole instrument."""
    covered = set()
    for item in _verified_local_norms(rows, target):
        number = str(item.get("official_number") or "").strip()
        kind = {"DECREE": "décret", "LAW": "loi", "ORDONNANCE": "ordonnance",
                "ORDER": "arrêté"}.get(item.get("document_kind"))
        if kind and re.fullmatch(r"\d{2,4}-\d{1,5}", number):
            covered.add(f"{kind} {number}")
    return [lead for lead in leads if lead not in covered]


def _uncovered_graph_code_leads(rows: list[list[dict]], leads: list[str], target: str) -> list[str]:
    """Only suppress exact graph lookups with admissible, date-verified local evidence."""
    covered = set()
    for item in _verified_local_norms(rows, target):
        identifier = str(item.get("source_version_id") or "")
        if re.fullmatch(r"LEGIARTI\d{12}", identifier):
            covered.add(identifier)
        title = str(item.get("title") or "")
        match = re.fullmatch(
            r"Code général de la fonction publique — article ([LDR]\d{3,4}-\d+(?:-\d+)*[A-Z]?)",
            title,
        )
        if match and item.get("document_kind") == "CODE":
            covered.add("article " + match.group(1))
    return [lead for lead in leads if lead not in covered]


def _tag_official_versions(items: list[dict], requested_date: date, endpoint: str) -> list[dict]:
    """Give each dated API result a unique citation key while retaining its official ID."""
    tagged = []
    for item in items:
        source = dict(item)
        official_id = source.get("source_id")
        if not isinstance(official_id, str) or not official_id:
            continue
        source["official_source_id"] = official_id
        source["source_version_id"] = source.get("source_version_id") or official_id
        source["source_id"] = f"{official_id}_V{requested_date:%Y%m%d}"
        source["requested_effective_date"] = requested_date.isoformat()
        source["version_endpoint"] = endpoint
        source["version_key"] = f"{official_id}:{requested_date.isoformat()}"
        tagged.append(source)
    return tagged


def _recover_completed_official_searches(
    completed: dict, *, code_search, regulatory_search, case_search,
    date_roles: dict[date, str],
) -> tuple[list[dict], list[dict], list[dict]]:
    """Salvage completed public consultations after a sibling task fails.

    Entries are request-local, and retain their original dated citation ID.
    No unchecked or synthetic records are promoted to legal evidence here.
    """
    code = {}
    regulatory = {}
    cases = []
    for (search, args, _kwargs), records in completed.items():
        if len(args) < 2 or args[1] not in date_roles:
            continue
        if search == case_search:
            cases.append(records)
            continue
        target = code if search == code_search else regulatory if search == regulatory_search else None
        if target is None:
            continue
        for item in _tag_official_versions(records, args[1], date_roles[args[1]]):
            target.setdefault(item["source_id"], item)
    return list(code.values()), list(regulatory.values()), interleave_case_law_results(cases, limit=30)


def _source_covers_period(source: dict, start_date: date, end_date: date) -> bool:
    """Require explicit validity metadata spanning the whole declared facts period."""
    try:
        valid_from = date.fromisoformat(str(source.get("valid_from") or source.get("effective_from"))[:10])
    except (TypeError, ValueError):
        return False
    raw_valid_to = source.get("valid_to") or source.get("effective_to")
    # A NULL end date may mean "unknown" rather than "still in force".
    # Without an explicit upper bound, do not certify whole-period coverage.
    if not raw_valid_to:
        return False
    try:
        valid_to = date.fromisoformat(str(raw_valid_to)[:10])
    except (TypeError, ValueError):
        return False
    return valid_from <= start_date and valid_to >= end_date


def _source_allowed_for_period_analysis(
    source: dict,
    period_comparison: bool,
    period_start: date | None,
    period_end: date,
) -> bool:
    """Keep dated legal evidence in period analyses without demanding case law cover the facts period."""
    if not period_comparison:
        return True
    source_type = source.get("source_type")
    if source_type in {"LEGIFRANCE_API", "LEGIFRANCE_LODA"}:
        return source.get("period_endpoint_match") is True
    temporal_status = source.get("temporal_status")
    if (
        source_type == "LEGIFRANCE_CETAT_FULL_TEXT"
        or source.get("document_kind") == "ADMIN_CASELAW"
    ):
        return (
            source.get("content_kind") == "FULL_TEXT"
            and temporal_status in {
                "DECISION_ANTERIOR_OR_CONTEMPORANEOUS_TO_FACTS",
                "DECISION_POSTERIOR_TO_FACTS",
                "DECISION_DATE_VERIFIED_NO_FACTS_DATE",
            }
        )
    if source_type in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}:
        return (
            source.get("validation_status") in {"VERIFIED_APPLICABLE", "VERIFIED_HISTORICAL"}
            and temporal_status == "VERIFIED_APPLICABLE"
            and source.get("version_endpoint") in {"START", "END", "CURRENT"}
        )
    return bool(period_start and _source_covers_period(source, period_start, period_end))


def _compare_official_period_versions(
    code_sources: list[dict], regulatory_sources: list[dict],
    start_date: date, end_date: date,
) -> dict:
    """Compare the retrieved official texts at period endpoints without inferring missing law."""
    grouped: dict[tuple[str, str], dict[str, dict]] = {}
    for source in [*code_sources, *regulatory_sources]:
        endpoint = source.get("version_endpoint")
        if endpoint not in {"START", "END"}:
            continue
        source_type = str(source.get("source_type") or "")
        if source_type == "LEGIFRANCE_API":
            canonical = str(source.get("article") or source.get("official_source_id") or source.get("source_version_id") or "")
        else:
            # A number alone is not a unique instrument identity across legal
            # document families (law, decree, order). Prefer the document kind
            # together with the official number; fall back to the stable LEGITEXT ID.
            document_kind = str(source.get("document_kind") or "UNKNOWN").upper()
            official_number = str(source.get("official_number") or "")
            canonical = (
                f"{document_kind}:{official_number}" if official_number
                else f"{document_kind}:{source.get('official_source_id') or source.get('source_version_id') or ''}"
            )
        if not canonical:
            continue
        grouped.setdefault((source_type, canonical), {})[endpoint] = source

    changed = unchanged = start_only = end_only = 0
    details = []
    for (source_type, canonical), versions in grouped.items():
        start_source, end_source = versions.get("START"), versions.get("END")
        if start_source and end_source:
            start_text = " ".join(str(start_source.get("text") or start_source.get("full_text") or start_source.get("excerpt") or "").split())
            end_text = " ".join(str(end_source.get("text") or end_source.get("full_text") or end_source.get("excerpt") or "").split())
            status = "DIFFERENT_TEXT_AT_ENDPOINTS" if start_text != end_text else "SAME_TEXT_AT_ENDPOINTS"
            if status == "DIFFERENT_TEXT_AT_ENDPOINTS":
                changed += 1
            else:
                unchanged += 1
        elif start_source:
            status = "FOUND_ONLY_IN_START_SEARCH"
            start_only += 1
        else:
            status = "FOUND_ONLY_IN_END_SEARCH"
            end_only += 1
        details.append({
            "source_type": source_type, "canonical_reference": canonical,
            "comparison": status,
            "start_source_id": start_source.get("source_id") if start_source else None,
            "end_source_id": end_source.get("source_id") if end_source else None,
        })
    matched_source_ids = [
        source_id
        for item in details if item.get("start_source_id") and item.get("end_source_id")
        for source_id in (item["start_source_id"], item["end_source_id"])
    ]
    return {
        "status": "ENDPOINTS_COMPARED_NOT_COMPLETE_HISTORY",
        "start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
        "changed_text_count": changed, "same_text_count": unchanged,
        "start_only_search_count": start_only, "end_only_search_count": end_only,
        "matched_source_ids": matched_source_ids,
        "results": details[:30],
        "limitation": (
            "Comparaison des résultats Légifrance retrouvés aux deux bornes uniquement. "
            "Un résultat absent à une borne ne prouve pas l'abrogation ou l'inapplicabilité. "
            "Les modifications intermédiaires et dates d'effet de chaque version doivent être vérifiées."
        ),
    }



def _provider_usage_kwargs(provider_function, events: list[dict]) -> dict:
    """Keep test doubles and alternate provider adapters compatible with optional telemetry."""
    try:
        parameters = inspect.signature(provider_function).parameters.values()
        supported = any(p.name == "usage_events" or p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters)
    except (TypeError, ValueError):
        supported = False
    return {"usage_events": events} if supported else {}


def _entailment_model_kwargs(provider_function, result) -> dict:
    """Prefer the observed generation model only with compatible adapters."""
    model = result.reported_model if isinstance(result, AIAnalysisResult) else None
    if not model:
        return {}
    try:
        supported = any(
            p.name == "preferred_model" or p.kind == inspect.Parameter.VAR_KEYWORD
            for p in inspect.signature(provider_function).parameters.values()
        )
    except (TypeError, ValueError):
        supported = False
    return {"preferred_model": model} if supported else {}


def _immediate_prior_assistant_messages(history: list[dict]) -> list[str]:
    """Only the immediately preceding turn may answer a clarification prompt."""
    if not history or not isinstance(history[-1], dict):
        return []
    latest = history[-1]
    if latest.get("role") != "assistant":
        return []
    content = str(latest.get("content") or "").strip()
    return [content[-1800:]] if content else []


def _scope_provider_history(history: list[dict], relevant_user_turns: int) -> list[dict]:
    if not relevant_user_turns:
        return []
    user_positions = [index for index, turn in enumerate(history) if turn.get("role") == "user"]
    return history[user_positions[-relevant_user_turns]:] if len(user_positions) >= relevant_user_turns else []



def _provider_context_history(
    contextual_question: str,
    is_followup: bool,
    assistant_context: str | None = None,
    prior_history: list[dict] | None = None,
) -> list[dict]:
    """Pass bounded recent turns only for a classified follow-up.

    History is conversational context, never legal evidence. The caller supplies
    only tenant-owned turns already filtered for local-document privacy.
    """
    if not is_followup:
        return []
    if isinstance(prior_history, list):
        history = []
        for item in prior_history[-4:]:
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                continue
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            limit = 1200 if item["role"] == "user" else 1800
            history.append({"role": item["role"], "content": content[:limit] if item["role"] == "user" else content[-limit:]})
        if assistant_context and (
            not history or history[-1]["role"] != "assistant"
            or history[-1]["content"] != assistant_context.strip()[-1800:]
        ):
            history.append({
                "role": "assistant",
                "content": assistant_context.strip()[-1800:],
            })
        return history[-4:]

    normalized_question = str(contextual_question or "").replace("\\n", "\n")
    parts = normalized_question.split("\n", 1)
    if len(parts) < 2:
        return []
    prior_question = parts[1].split("\n", 1)[0].strip()
    if not prior_question:
        return []
    history = [{"role": "user", "content": prior_question[:1200]}]
    if isinstance(assistant_context, str) and assistant_context.strip():
        history.append({
            "role": "assistant",
            "content": assistant_context.strip()[-1800:],
        })
    return history


CHAT_REQUEST_DEADLINE_SECONDS = 150.0
PISTE_SEARCH_TIMEOUT_SECONDS = 30.0
# Leave time to validate source identifiers, render the documentary fallback,
# and persist the response before the 150s request safety ceiling.
JURIS_PIPELINE_WORK_BUDGET_SECONDS = 135.0
JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS = 8.0
JURIS_AI_GENERATION_TIMEOUT_SECONDS = 30.0
JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS = 20.0
JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS = 40.0
# Reliability-first test period: let each lookup run longer, but do not
# allow one ordinary lexical lookup to consume the entire retrieval window.
JURIS_NEON_LEXICAL_JOB_TIMEOUT_SECONDS = 20.0
JURIS_NEON_EXACT_JOB_TIMEOUT_SECONDS = 18.0
JURIS_CGFP_DISCOVERY_TIMEOUT_SECONDS = 7.0
JURIS_CROSS_ENCODER_TIMEOUT_SECONDS = 12.0
_CROSS_ENCODER_JOB_LOCK = Lock()


async def _bounded_cross_encoder_rerank(
    sources: list[dict], *, question: str, budget_seconds: float,
    request_id: str = "untracked",
) -> list[dict]:
    if budget_seconds <= 0 or len(sources) < 2:
        logger.warning("JURIS_CROSS_ENCODER status=skipped request_id=%s reason=%s candidates=%d",
                    request_id, "budget_exhausted" if budget_seconds <= 0 else "insufficient_candidates",
                    len(sources))
        return sources

    def rerank_if_idle() -> list[dict]:
        # An inference already running in a thread survives cancellation of its
        # asyncio waiter. Keep the CPU slot occupied until that inference exits.
        if not _CROSS_ENCODER_JOB_LOCK.acquire(blocking=False):
            logger.warning("JURIS_CROSS_ENCODER status=skipped request_id=%s reason=busy", request_id)
            return sources
        try:
            return rerank_sources_with_cross_encoder(
                sources,
                question=question,
                onnx_model_path=settings.legal_cross_encoder_onnx_path,
                tokenizer_path=settings.legal_cross_encoder_tokenizer_path,
                top_k=settings.legal_cross_encoder_top_k,
                max_length=settings.legal_cross_encoder_max_length,
                intra_op_threads=settings.legal_cross_encoder_threads,
            )
        finally:
            _CROSS_ENCODER_JOB_LOCK.release()

    try:
        result = await asyncio.wait_for(asyncio.to_thread(rerank_if_idle), timeout=budget_seconds)
        if result is not sources:
            logger.warning("JURIS_CROSS_ENCODER status=completed request_id=%s sources=%d reordered=%s",
                        request_id, len(result), any(a is not b for a, b in zip(sources, result)))
        return result
    except (CrossEncoderUnavailable, asyncio.TimeoutError) as exc:
        logger.warning("JURIS_CROSS_ENCODER status=fallback request_id=%s reason=%s", request_id, type(exc).__name__)
        return sources


def _early_public_rerank_candidates(
    sources: list[dict], question: str, research_axes: list[str], top_k: int,
) -> list[dict]:
    """Bound discovery scoring before topic exclusion, without admitting new evidence."""
    candidates = [
        source for source in sources
        if _groq_standard_source(source)
        and source.get("analysis_eligible") is not False
        and _citation_is_valid(source)
        and _ai_source_temporally_eligible(source)
    ]
    # Reuse the cheap existing topical ordering instead of connector arrival order.
    return rerank_legal_evidence_sources(
        candidates, question=question, research_axes=research_axes,
    )[:max(2, min(10, top_k))]


async def _early_cross_encoder_scoring(
    sources: list[dict], *, question: str, budget_seconds: float, request_id: str = "untracked",
) -> int:
    """Score the candidate pool once, before lexical topic gates (records scores, never filters)."""
    if budget_seconds <= 0 or len(sources) < 2:
        return 0

    def score_if_idle() -> dict:
        if not _CROSS_ENCODER_JOB_LOCK.acquire(blocking=False):
            logger.warning("JURIS_CROSS_ENCODER_EARLY status=skipped request_id=%s reason=busy", request_id)
            return {}
        try:
            return score_sources_with_cross_encoder(
                sources, question=question,
                onnx_model_path=settings.legal_cross_encoder_onnx_path,
                tokenizer_path=settings.legal_cross_encoder_tokenizer_path,
                top_k=settings.legal_cross_encoder_top_k,
                max_length=settings.legal_cross_encoder_max_length,
                intra_op_threads=settings.legal_cross_encoder_threads,
            )
        finally:
            _CROSS_ENCODER_JOB_LOCK.release()

    try:
        scores = await asyncio.wait_for(asyncio.to_thread(score_if_idle), timeout=budget_seconds)
    except (CrossEncoderUnavailable, asyncio.TimeoutError) as exc:
        logger.warning("JURIS_CROSS_ENCODER_EARLY status=fallback request_id=%s reason=%s",
                       request_id, type(exc).__name__)
        return 0
    protected = annotate_cross_encoder_scores(
        sources, scores,
        guard_min_score=settings.juris_cross_encoder_guard_min_score,
        guard_top_n=settings.juris_cross_encoder_guard_top_n,
    )
    # Numbers only (no text, no identifiers): used to calibrate the guard threshold.
    top_scores = ",".join(f"{value:.2f}" for value in sorted(scores.values(), reverse=True)[:6])
    logger.warning("JURIS_CROSS_ENCODER_EARLY status=completed request_id=%s scored=%d protected=%d top_scores=%s",
                   request_id, len(scores), protected, top_scores)
    return protected


async def _bounded_cgfp_discovery(queries: list[str], *, budget_seconds: float) -> list:
    """Keep completed snapshot searches and bound the delay before live PISTE."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.0, budget_seconds)
    results = []
    for query in queries:
        remaining = deadline - loop.time()
        if remaining <= 0:
            results.append(asyncio.TimeoutError())
            continue
        try:
            results.append(await asyncio.wait_for(
                asyncio.to_thread(search_cgfp, query, limit=8),
                timeout=remaining,
            ))
        except Exception as exc:
            results.append(exc)
    return results


async def _bounded_case_law_consultations(source_ids: list[str], *, budget_seconds: float) -> list:
    """Retain completed consultations when the optional CETAT budget expires."""
    if not source_ids or budget_seconds <= 0:
        return [asyncio.TimeoutError() for _ in source_ids]
    async def consult_one(source_id: str):
        return await asyncio.wait_for(
            case_law_connector.consult(source_id), timeout=budget_seconds,
        )
    return await asyncio.gather(
        *(consult_one(source_id) for source_id in source_ids),
        return_exceptions=True,
    )


class LegalOrchestrator:
    async def ask(self, request: AskRequest, organization_id: str, conn=None, conversation_history: list[dict] | None = None, allow_local_documents: bool = False, personal_user_id: str | None = None, founder_cross_encoder_access: bool = False, additional_local_sources: list[dict] | None = None, founder_semantic_mode: bool = False) -> AskResponse:
        # Bound the complete synchronous chat turn, not only individual Gemini
        # calls. Cancellation propagates to awaited retrieval/provider tasks.
        request_id = str(uuid4())
        started_at = time.perf_counter()
        if settings.juris_simple_pipeline_enabled:
            founder_semantic_mode = False
            logger.info("JURIS_PIPELINE request_id=%s mode=GROUNDED_HYBRID", request_id)
        request_deadline = CHAT_REQUEST_DEADLINE_SECONDS
        outcome = "ERROR"
        reason = "INTERNAL_FAILURE"
        partial_sources: list[dict] = []
        partial_axes: list[str] = []
        completed_index_modes: set[str] = set()
        observed_answer_models: list[str] = []
        private_bip_cards: list[dict] = []
        def retrieval_mode():
            if "SEMANTIC_VECTOR" in completed_index_modes:
                return "SEMANTIC_VECTOR"
            if "HYBRID" in completed_index_modes:
                return "HYBRID"
            if "LEXICAL" in completed_index_modes:
                return "LEXICAL_FALLBACK" if request.query_embedding is not None else "LEXICAL"
            return "NOT_RUN"

        try:
            # Keep public PISTE consultations scoped to this single request,
            # including any evidence-guided refinement pass.
            with legifrance.public_consultation_scope(request_id):
                result = await asyncio.wait_for(
                    self._ask_with_deadline(
                        request, organization_id, conn=conn,
                        conversation_history=conversation_history,
                        allow_local_documents=allow_local_documents,
                        personal_user_id=personal_user_id,
                        founder_cross_encoder_access=founder_cross_encoder_access,
                        additional_local_sources=additional_local_sources,
                        request_id=request_id,
                        partial_sources=partial_sources,
                        partial_axes=partial_axes,
                        completed_index_modes=completed_index_modes,
                        observed_answer_models=observed_answer_models,
                        private_bip_cards=private_bip_cards,
                        **({"founder_semantic_mode": True} if founder_semantic_mode else {}),
                    ),
                    timeout=request_deadline,
                )
            if private_bip_cards:
                result.answer += ("\n\nConsultation privée BIP — CIG Petite Couronne (fondateur uniquement, applicabilité à vérifier) :\n" + "\n".join(f"• {card['title']} : « {card['excerpt']} »" for card in private_bip_cards))
                result.sources.extend(private_bip_cards)
            outcome = result.verification_status
            reason = result.diagnostic_reason or (
                "CLARIFICATION_REQUIRED" if result.clarification_question else "UNCLASSIFIED"
            )
            result.retrieval_mode = retrieval_mode()
            result.answer_model = next(iter(observed_answer_models), None)
            return result
        except asyncio.TimeoutError:
            outcome = "TIMEOUT"
            reason = "TURN_DEADLINE"
            logger.warning(
                "CHAT_REQUEST_DEADLINE_EXCEEDED request_id=%s deadline_seconds=%s",
                request_id, request_deadline,
            )
            _log_documentary_stage(request_id, "documentary_deadline", partial_sources)
            return AskResponse(
                request_id=request_id,
                verification_status="NON_VERIFIE",
                retrieval_mode=retrieval_mode(),
                answer_model=next(iter(observed_answer_models), None),
                deadline_exceeded=True,
                answer=(
                    "La recherche juridique a dépassé le délai maximal de traitement. "
                    "Je préfère ne pas produire de conclusion incomplète ou insuffisamment vérifiée. "
                    "Vous pouvez réessayer ; aucune conclusion juridique n'est formulée."
                    + ("\n\nAxes de recherche documentaire identifiés (à vérifier) :\n" + "\n".join(f"• {axis}" for axis in partial_axes) if partial_axes else "")
                    + ("\n\nExtraits documentaires retrouvés (applicabilité non confirmée) :\n"
                       + "\n".join(
                           f"• {source['title']} : « {source['excerpt']} »"
                           + (" (passage tronqué ; consulter le texte complet)" if source.get("excerpt_truncated") else "")
                           for source in partial_sources if source.get("excerpt")
                       ) if any(source.get("excerpt") for source in partial_sources) else "")
                ),
                sources=partial_sources,
                missing_information=[
                    "Les références éventuellement affichées sont des pistes documentaires, non des conclusions validées.",
                    "Le traitement a été interrompu par la limite de durée de la requête ; "
                    "les vérifications juridiques n'ont pas toutes pu être achevées."
                ],
            )
        finally:
            # No question text, source excerpt, token or personal identifier is logged.
            # This baseline allows a real p50/p95 before promising latency gains.
            logger.warning(
                "JURIS_TURN_DURATION request_id=%s elapsed_ms=%d outcome=%s reason=%s retrieval_mode=%s",
                request_id, round((time.perf_counter() - started_at) * 1000), outcome, reason, retrieval_mode(),
            )

    async def _ask_with_deadline(
        self, request: AskRequest, organization_id: str, conn=None,
        conversation_history: list[dict] | None = None,
        allow_local_documents: bool = False, personal_user_id: str | None = None,
        founder_cross_encoder_access: bool = False,
        additional_local_sources: list[dict] | None = None,
        *,
        request_id: str,
        partial_sources: list[dict] | None = None,
        partial_axes: list[str] | None = None,
        completed_index_modes: set[str] | None = None,
        observed_answer_models: list[str] | None = None,
        private_bip_cards: list[dict] | None = None,
        founder_semantic_mode: bool = False,
    ) -> AskResponse:
        from .semantic_first import semantic_research_queries, semantic_synthesis_issues
        # Semantic retrieval is independent of permission to export a raw turn
        # to a phone model. Long questions and consented documents retain their
        # established privacy rules, without forcing a lexical research plan.
        semantic_first = bool(
            founder_semantic_mode and settings.juris_personal_phone_models_enabled
            and settings.juris_personal_phone_user_id
            and str(personal_user_id) == settings.juris_personal_phone_user_id
            and founder_cross_encoder_access and request.public_service == "FPT"
        )
        public_relevance_trial = bool(
            settings.juris_public_relevance_trial_enabled
            and settings.legal_cross_encoder_enabled
            and founder_cross_encoder_access
            and request.public_service == "FPT"
            and not allow_local_documents and not additional_local_sources
            and not request.local_document_ids
            and not request.confirm_local_document_ai_transfer
        )
        corpus_review = settings.juris_corpus_review_enabled and request.public_service == "FPT"
        public_review = public_relevance_trial or corpus_review
        trial_order: dict[str, int] = {}
        semantic_plan_active = False
        pipeline_started_at = time.perf_counter()
        pipeline_work_limit = JURIS_PIPELINE_WORK_BUDGET_SECONDS
        stage_started_at = pipeline_started_at

        def mark_stage(phase: str) -> None:
            # Only fixed phase labels, opaque request IDs and monotonic durations.
            # Never include questions, personal identifiers or source contents.
            nonlocal stage_started_at
            now = time.perf_counter()
            logger.warning(
                "JURIS_STAGE_TIMING request_id=%s phase=%s elapsed_ms=%d cumulative_ms=%d",
                request_id, phase, round((now - stage_started_at) * 1000),
                round((now - pipeline_started_at) * 1000),
            )
            stage_started_at = now

        @contextmanager
        def measure_stage(phase: str):
            started = time.perf_counter()
            try:
                yield
            finally:
                now = time.perf_counter()
                logger.warning(
                    "JURIS_STAGE_TIMING request_id=%s phase=%s elapsed_ms=%d cumulative_ms=%d",
                    request_id, phase, round((now - started) * 1000),
                    round((now - pipeline_started_at) * 1000),
                )

        def log_retrieval_time(branch: str, started_at: float) -> None:
            logger.warning(
                "JURIS_RETRIEVAL_TIMING request_id=%s branch=%s elapsed_ms=%d",
                request_id, branch, round((time.perf_counter() - started_at) * 1000),
            )

        def remaining_stage_budget(cap: float) -> float:
            return min(cap, max(
                0.0, pipeline_work_limit -
                (time.perf_counter() - pipeline_started_at),
            ))

        def optional_ai_budget(cap: float) -> float:
            remaining = remaining_stage_budget(JURIS_PIPELINE_WORK_BUDGET_SECONDS)
            reserve = JURIS_AI_GENERATION_TIMEOUT_SECONDS + JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS
            return min(cap, max(0.0, remaining - reserve))

        ai_usage_events: list[dict] = []
        answer_started_at = None

        history = (conversation_history or [])[-CONVERSATION_HISTORY_MESSAGE_LIMIT:]
        fictional_public = False
        if request.question.startswith(_GROQ_FICTIONAL_PREFIX):
            public_request = _groq_fictional_case_request(
                request, founder=founder_cross_encoder_access, history=history,
                allow_local_documents=allow_local_documents,
                additional_local_sources=additional_local_sources,
            )
            if public_request is None:
                return AskResponse(
                    request_id=request_id, verification_status="NON_VERIFIE",
                    diagnostic_reason="PUBLIC_FICTIONAL_SCOPE_REFUSED",
                    answer="Le mode cas fictif public exige une nouvelle conversation FPT, sans pièce ni donnée réelle identifiable, et une autorisation du fondateur.",
                )
            request = public_request
            fictional_public = True
            # Disable personal retrieval, not the database role or its RLS.
            personal_user_id = None
        prior_user_questions = [
            str(m.get("content", ""))[:5000]
            for m in history if m.get("role") == "user"
        ]
        current_question = request.question.strip()
        conversational_answer = settings.juris_conversational_answer_enabled and request.public_service == "FPT"
        use_reasoning = settings.juris_reasoning_section_enabled or conversational_answer
        prior_assistant_messages = _immediate_prior_assistant_messages(history)
        contextual_research_context = build_contextual_research_context(
            current_question, prior_user_questions, prior_assistant_messages,
            conversational=conversational_answer,
        )
        contextual_question = contextual_research_context.question
        is_followup = contextual_research_context.is_followup
        current_turn_metadata = {
            "employer": request.employer,
            "public_service": request.public_service,
            "facts_date": request.facts_date,
            "facts_start_date": request.facts_start_date,
            "facts_end_date": request.facts_end_date,
            "situation_ongoing": request.situation_ongoing,
        }
        conversation_state = build_legal_conversation_state(
            current_question,
            history,
            is_followup=is_followup,
            current_turn_metadata=current_turn_metadata,
            conversational=conversational_answer,
        )
        inherited_period = conversation_state.get("periode_faits_declaree") or {}
        current_period_provided = bool(
            request.facts_date or request.facts_start_date
            or request.facts_end_date or request.situation_ongoing
        )
        inherited_period_used = bool(is_followup and inherited_period and not current_period_provided)
        conversation_employer = request.employer
        if (
            is_followup
            and conversation_employer == "NATIONAL"
            and conversation_state.get("employeur_selectionne")
        ):
            conversation_employer = conversation_state["employeur_selectionne"]

        provider_case_history = history
        if conversational_answer:
            provider_case_history = _scope_provider_history(
                history, len(conversation_state["messages_utilisateur_pertinents"]),
            )
        provider_history = _provider_context_history(
            contextual_question,
            is_followup,
            assistant_context=(contextual_research_context.assistant_context if provider_case_history else None),
            prior_history=provider_case_history,
        )
        try:
            inherited_exact_date = inherited_period.get("date_exacte")
            legacy_date = parse_facts_date(request.facts_date or inherited_exact_date)
            inherited_start = inherited_period.get("debut")
            inherited_end = inherited_period.get("fin")
            period_start = (
                parse_facts_date(request.facts_start_date)
                or parse_facts_date(inherited_start)
                or legacy_date
            )
            period_end = parse_facts_date(request.facts_end_date) or parse_facts_date(inherited_end)
            situation_ongoing = bool(
                request.situation_ongoing
                or (inherited_period_used and inherited_period.get("situation_en_cours"))
            )
            if legacy_date and not request.facts_start_date and not request.facts_end_date and not inherited_start:
                # Compatibility: the former single-date field describes one exact day.
                period_end = legacy_date
            if situation_ongoing and period_end:
                raise ValueError("Une situation déclarée toujours en cours ne peut pas avoir de date de fin.")
            # Dates are optional context only. A missing start date must never
            # block a legal answer; current-law analysis remains available.
            if period_start and period_end and period_end < period_start:
                raise ValueError("La fin de la période ne peut pas précéder son début.")
            effective_date = _france_today()
            question_intent = classify_question_intent(request.question)
            general_tpt_framework_question = _is_general_tpt_framework_question(
                contextual_question, question_intent,
            )
            parsed_date = period_end or period_start
            facts_reference_date = _case_law_reference_date(
                period_start, period_end, situation_ongoing, effective_date,
            )
            temporal_context = {
                "period_start": period_start.isoformat() if period_start else None,
                "period_end": period_end.isoformat() if period_end else None,
                "facts_reference_date": facts_reference_date.isoformat() if facts_reference_date else None,
                "ongoing": situation_ongoing,
                "facts_date_provided": parsed_date is not None,
                "analysis_mode": _analysis_mode(question_intent, parsed_date is not None),
                "question_intent": question_intent,
                "reference_date_for_retrieval": effective_date.isoformat(),
                "legacy_exact_date": bool(legacy_date and not request.facts_start_date and not request.facts_end_date),
                "period_inherited_from_conversation": inherited_period_used,
            }
        except ValueError as exc:
            return AskResponse(request_id=request_id, verification_status="NON_VERIFIE",
                answer="La période de la situation n'a pas pu être interprétée. Aucune analyse juridique n'est produite.",
                missing_information=[str(exc)])

        # Resolve essential personal-case ambiguity before retrieval or provider calls.
        # A hierarchical report's legal consequences depend on how the document is used;
        # do not spend a research/LLM cycle before asking this deterministic question.
        targeted_clarification = (
            clarification_for_union_assistance_summons(contextual_question)
            or clarification_for_hierarchical_report(contextual_question)
        )
        if targeted_clarification:
            return AskResponse(
                request_id=request_id,
                verification_status="NON_VERIFIE",
                answer=targeted_clarification,
                clarification_question=targeted_clarification,
                sources=[],
                missing_information=[],
            )
        # A genuine short follow-up inherits the immediate prior referent and,
        # where relevant, the personal-case classification. Independent new
        # questions never inherit unrelated topics or facts.
        if is_followup and prior_user_questions:
            inherited_question = (
                contextual_question.split("\n", 1)[1]
                if "\n" in contextual_question else ""
            )
            if inherited_question.startswith("Contexte antérieur de la situation :"):
                inherited_question = inherited_question.split(":", 1)[1].strip()
            if question_intent != "PERSONAL_CASE" and classify_question_intent(inherited_question) == "PERSONAL_CASE":
                question_intent = "PERSONAL_CASE"
                temporal_context["question_intent"] = question_intent
                temporal_context["analysis_mode"] = _analysis_mode(
                    question_intent, parsed_date is not None,
                )
        # Qualification must use the resolved referent so follow-ups such as
        # "Et pour les contractuels ?" retain the original legal topic.
        unified_coverage = (settings.juris_unified_coverage_enabled
                            and settings.juris_simple_pipeline_enabled and request.public_service == "FPT")
        request_grounded = unified_coverage and settings.juris_request_grounded_coverage_enabled
        targeted = request.public_service == "FPT" and settings.juris_targeted_piste_enabled
        evidence_continuity = settings.juris_evidence_continuity_enabled and request.public_service == "FPT"
        legal_context = qualify_legal_question(
            contextual_question,
            _effective_employer_for_versant(request.public_service, conversation_employer),
            request.public_service,
            current_turn=current_question,
            conversation_state=conversation_state,
            **({"request_grounded": True} if request_grounded else {}),
        )
        legal_context["versant_fonction_publique"] = request.public_service
        disciplinary_scope_enabled = (
            settings.juris_corpus_crosscheck_enabled and request.public_service == "FPT"
        )
        disciplinary_subject_functionary = (
            disciplinary_scope_enabled and disciplinary_question_references_functionary(
                current_question, legal_context.get("agent_status"),
            )
        )
        if disciplinary_subject_functionary:
            legal_context["statut_cible_disciplinaire"] = "FONCTIONNAIRE_MENTIONNE_NON_STATUT_UTILISATEUR"
        if settings.juris_structured_case_facts_enabled and "PIÈCES JOINTES TRANSMISES" not in current_question.upper():
            legal_context["faits_declares"] = extract_case_facts(_current_turn_request_text(current_question))
        legal_context["contexte_conversationnel_juridique"] = conversation_state
        requested_facets = legal_context.get("aspects_demandes", [])
        if _is_simple_definition_question(contextual_question, requested_facets=requested_facets):
            legal_context["requested_response_mode"] = "GENERAL_DEFINITION"
        if general_tpt_framework_question:
            legal_context["requested_response_mode"] = "GENERAL_LEGAL_FRAMEWORK"
            legal_context["general_framework_limitations"] = (
                "Question générale sur le temps partiel thérapeutique : expliquer les régimes "
                "uniquement dans la mesure où les sources officielles récupérées les établissent. "
                "Distinguer fonctionnaires, agents contractuels et emplois à temps non complet. "
                "Ne pas déduire le statut ou la quotité de travail de l'utilisateur et ne pas "
                "conclure à son éligibilité individuelle."
            )
        if (settings.juris_answer_completeness_enabled and request.public_service == "FPT"
                and "requested_response_mode" not in legal_context):
            legal_context["requested_response_mode"] = fpt_response_mode(
                current_question, requested_facets, personal_case=question_intent == "PERSONAL_CASE",
            )
        mismatch_versant = legal_context.get("explicit_self_versant_mismatch")
        if mismatch_versant:
            labels = {
                "FPT": "fonction publique territoriale",
                "FPE": "fonction publique de l'État",
                "FPH": "fonction publique hospitalière",
            }
            clarification = (
                f"Cette conversation est configurée pour la {labels[request.public_service]}, "
                f"mais vous indiquez relever de la {labels[mismatch_versant]}. "
                "Pour éviter de vous présenter des règles d'un autre versant, démarrez "
                "une nouvelle conversation et sélectionnez le versant correspondant."
            )
            return AskResponse(
                request_id=request_id,
                verification_status="NON_VERIFIE",
                answer=clarification,
                clarification_question=clarification,
                sources=[],
                missing_information=[],
            )
        if (settings.juris_structured_documentary_fallback_enabled and request.public_service == "FPT"
                and not allow_local_documents and not additional_local_sources and not request.local_document_ids
                and "PIÈCES JOINTES TRANSMISES" not in current_question.upper()
                and legal_context.get("topic") == "UNCLASSIFIED"
                and not _matched_topic_families(contextual_question)
                and not missing_direct_article_reference(contextual_question, [])
                and describes_personal_document_dispute(current_question)):
            review = ambiguous_document_dispute_review(contextual_question)
            if review:
                preparation, clarification = review
                return AskResponse(
                    request_id=request_id, verification_status="NON_VERIFIE",
                    diagnostic_reason="DOCUMENT_PROCEDURE_UNCLEAR",
                    answer=preparation, clarification_question=clarification,
                )
        defense_documentary_support = (
            render_defense_documentary_support(legal_context, current_question=current_question)
            if settings.juris_structured_documentary_fallback_enabled else ""
        )

        # The bounded definition path searches the live PISTE article and the
        # indexed Neon corpus simultaneously. A timed-out PISTE request cannot
        # prevent a clearly-labelled, non-live-verified CGFP definition.
        # Follow-ups, individual cases and uploaded documents keep the complete
        # legal procedure rather than being reduced to this short answer.
        if (
            not is_followup
            and not current_period_provided
            and not inherited_period_used
            and not additional_local_sources
            and not getattr(request, "local_document_ids", None)
        ):
            try:
                fast_answer = await answer_short_nbi_definition(
                    question=contextual_question,
                    public_service=request.public_service,
                    effective_date=effective_date,
                    request_id=request_id,
                    conn=conn,
                    legifrance_connector=legifrance,
                )
            except Exception as exc:
                logger.warning(
                    "JURIS_FAST_DEFINITION_FAILED request_id=%s error_type=%s",
                    request_id, type(exc).__name__,
                )
            else:
                if fast_answer is not None:
                    logger.info(
                        "JURIS_FAST_DEFINITION_COMPLETE request_id=%s verification_status=%s",
                        request_id, fast_answer.verification_status,
                    )
                    return fast_answer

        # Gemini plans the research from the actual facts before any legal source
        # is retrieved. Its output contains search language only, never legal evidence.
        # Deterministic topic templates remain a resilience fallback when the model
        # is not configured or temporarily unavailable.
        research_qualification = ResearchQualification(contextual_question) if request.public_service == "FPT" else None
        fallback_queries, fallback_axes = _build_versant_fallback_research(
            contextual_question, request.public_service, qualification=research_qualification,
        )
        coverage_aspects = framework_aspects(
            current_question, public_service=request.public_service,
            question_intent=question_intent, followup=is_followup,
        ) if settings.juris_legal_graph_enabled else ()
        career_dispute = list(research_qualification.career) if research_qualification is not None else []
        duties_compensation = list(research_qualification.duties) if research_qualification is not None else []
        indemnity_definition_axes = []
        if (settings.juris_indemnity_research_trial_enabled
                and settings.juris_answer_completeness_enabled and request.public_service == "FPT"
                and legal_context.get("requested_response_mode") == "GENERAL_DEFINITION"
                and re.search(r"\b(?:ifse|rifseep|cia|indemnite de fonctions de sujetions et d expertise)\b",
                              _fold(current_question))):
            # Two distinct source roles. The State terms explain the reference
            # scheme and the territorial provisions establish its local basis.
            indemnity_definition_axes = [
                "RIFSEEP et IFSE dans le cadre de référence de l’État décret 2014-513 articles 1 et 2",
                "Complément indemnitaire annuel CIA à distinguer de l’IFSE décret 2014-513 article 4",
                "Application territoriale du régime indemnitaire CGFP L714-4 L714-5 décret 91-875 équivalence délibération locale",
            ]
            fallback_axes = indemnity_definition_axes
            fallback_queries = list(fallback_axes)
            coverage_aspects = ()
        if career_dispute or duties_compensation:
            # Preserve the specific multi-axis plan even if a generic framework matches.
            coverage_aspects = ()
        if duties_compensation:
            # A colleague's absence is context, not the agent's entitlement.
            # Do not let an optional model or a generic graph reintroduce a
            # sickness-only route, and do not infer overtime from workload.
            fallback_queries = list(duties_compensation)
            fallback_axes = list(duties_compensation)
        if coverage_aspects:
            # A whole-question match establishes one broad framework, not three
            # independent mandatory questions. In particular, legacy part-time
            # expansion must not turn a generic request into an IHTS question.
            fallback_queries = framework_queries([current_question], coverage_aspects)
            fallback_axes = [current_question]
        research_plan = None
        planning_started_at = time.perf_counter()
        # Reuse the exact references throughout this turn, not retrieved evidence.
        article_leads = tuple(_build_targeted_cgfp_article_queries(contextual_question, request.public_service))
        deterministic_first = bool(indemnity_definition_axes) or _prefer_deterministic_research(
            public_service=request.public_service, question_intent=question_intent,
            question=contextual_question, fallback_axes=fallback_axes,
            standalone=not (is_followup or current_period_provided or inherited_period_used
                            or additional_local_sources or getattr(request, "local_document_ids", None)),
            definition=legal_context.get("requested_response_mode") == "GENERAL_DEFINITION",
            exact_leads=bool(article_leads)
            or is_ihts_question(contextual_question),
        )
        # Reuse the founder public trial's privacy boundary before retrieval.
        # The provider additionally minimizes the Groq first-pass payload.
        groq_public_request = bool(
            settings.groq_public_benchmark_enabled and founder_cross_encoder_access
            and request.public_service == "FPT" and (question_intent == "GENERAL_INFORMATION" or fictional_public)
            and not history and not provider_history and not is_followup
            and not current_period_provided and not inherited_period_used
            and _groq_public_local_selection(conversation_employer, contextual_question, request.collectivity_id)
            and not request.local_document_ids
            and not request.confirm_local_document_ai_transfer and not allow_local_documents
            and not additional_local_sources and _groq_same_standalone_question(current_question, contextual_question)
            and "PIÈCES JOINTES TRANSMISES" not in current_question.upper()
            and _groq_public_employer_context(conversation_employer, contextual_question, legal_context) is not None
        )
        # A collectivity selection, personal-case intent, date and follow-up are
        # not private file transfers. Standard pilot uses the common redacted
        # chat packet. Explicit attachments/transfer and private history stay out.
        groq_standard_scope = bool(
            settings.juris_groq_standard_enabled and not fictional_public
            and not allow_local_documents and not additional_local_sources
            and not request.local_document_ids and not request.confirm_local_document_ai_transfer
            and groq_standard_context_safe(current_question, history)
            and groq_standard_context_safe(contextual_question, provider_history)
        )
        if settings.juris_groq_standard_enabled:
            temporal_context["groq_standard"] = groq_standard_scope
        primary_cooling_down = gemini_primary_in_cooldown() and not groq_optional_available(
            contextual_question, public_request=groq_public_request, standard_request=groq_standard_scope,
        )

        async def remote_research_plan():
            if primary_cooling_down or (not semantic_first and (deterministic_first or duties_compensation)):
                logger.warning(
                    "JURIS_PLANNING_SKIPPED request_id=%s reason=%s",
                    request_id, "PRIMARY_QUOTA_COOLDOWN" if primary_cooling_down else "DETERMINISTIC_PLAN",
                )
                return None
            try:
                return await asyncio.wait_for(
                    plan_legal_research(
                        question=contextual_question,
                        employer=_effective_employer_for_versant(request.public_service, conversation_employer),
                        facts_period=temporal_context,
                        legal_context=legal_context,
                        conversation_history=provider_history,
                        **({"groq_public_request": True} if groq_public_request else {}),
                        **_provider_usage_kwargs(plan_legal_research, ai_usage_events),
                    ),
                    timeout=min(10.0, settings.ai_timeout_seconds),
                )
            except (AIProviderUnavailable, asyncio.TimeoutError) as exc:
                logger.warning(
                    "Planification IA indisponible ou trop lente ; utilisation du plan déterministe (request_id=%s, error_type=%s).",
                    request_id, type(exc).__name__,
                )
                return None

        research_plan = await remote_research_plan()
        log_retrieval_time("planning", planning_started_at)
        needs_clarification = bool(
            research_plan is not None and research_plan.clarification_needed and not research_plan.queries
        )
        if needs_clarification and question_intent == "GENERAL_INFORMATION" and re.search(
            r"\b(date|periode|annee)\b", _fold(research_plan.clarification_needed),
        ):
            research_plan = None
            needs_clarification = False
        if needs_clarification and (career_dispute or duties_compensation or semantic_first or request_grounded):
            # A missing document prevents an individual conclusion, not research
            # into the conditional statutory framework.
            research_plan = None
            needs_clarification = False
        if needs_clarification:
            clarification = research_plan.clarification_needed
            logger.info("Clarification juridique demandée avant recherche documentaire (request_id=%s).", request_id)
            return AskResponse(
                request_id=request_id,
                verification_status="NON_VERIFIE",
                answer=clarification,
                clarification_question=clarification,
                sources=[],
                missing_information=[],
                ai_usage_events=ai_usage_events,
            )
        semantic_queries = semantic_research_queries(research_plan) if semantic_first else []
        semantic_plan_active = semantic_first
        if semantic_plan_should_degrade(
            semantic_first=semantic_first,
            enabled=settings.juris_semantic_degrades_to_deterministic,
            has_model_queries=bool(semantic_queries),
            has_deterministic_axes=bool(duties_compensation or career_dispute),
        ):
            semantic_plan_active = False
            logger.warning("JURIS_SEMANTIC_DEGRADED request_id=%s reason=%s", request_id,
                           "NO_MODEL_PLAN" if not semantic_queries else "DETERMINISTIC_AXES_PRESENT")
        if semantic_plan_active:
            logger.info("JURIS_SEMANTIC_FIRST request_id=%s mode=%s", request_id,
                        "MODEL_PLAN" if semantic_queries else "ORIGINAL_QUERY_FALLBACK")
            if not semantic_queries:
                semantic_queries = unique_research_queries([current_question])
        # Required deterministic axes exist whether AI planning succeeds or
        # falls back. The semantic relevance pass later needs the same baseline
        # in both paths.
        research_axes = select_required_research_axes(fallback_axes)
        if research_plan is not None:
            research_queries = merge_ai_and_fallback_research_queries(
                research_plan.queries, fallback_queries, fallback_axes, max_queries=5,
            )
            legal_context["strategie_recherche"] = "PLANIFIEE_PAR_IA_AVANT_CONSULTATION"
            legal_context["axes_recherche_documentaire"] = research_axes
            legal_context["clarification_recherche"] = research_plan.clarification_needed
            if settings.juris_answer_completeness_enabled:
                # Preserve the planner's questions as guidance, not mandatory evidence axes.
                legal_context["questions_juridiques_indicatives"] = semantic_synthesis_issues(research_plan)
            legal_context["faits_extraits_de_la_question"] = [
                {"evidence_quote": fact["evidence_quote"]}
                for fact in research_plan.extracted_facts or []
            ]
            legal_context["faits_extraits_statut"] = "CITATIONS_TEXTUELLES_VERIFIEES_CONTRE_QUESTION"
            legal_context["faits_extraits_limite"] = (
                "Ces faits reprennent uniquement des passages explicitement présents dans la question. "
                "Ils ne prouvent pas leur exactitude et ne constituent pas une qualification juridique."
            )
        else:
            research_queries = fallback_queries
            legal_context["strategie_recherche"] = (
                "RECHERCHE_DETERMINISTE" if deterministic_first
                else "SECOURS_DETERMINISTE_MODELE_INDISPONIBLE"
            )
            legal_context["axes_recherche_documentaire"] = research_axes
        if semantic_plan_active:
            # Search leads are not mandatory legal claims. In degraded mode use
            # the original question, not a preselected list of legal mechanisms.
            research_queries = list(semantic_queries)
            if request_grounded and settings.juris_explicit_coverage_enabled:
                research_queries = merge_ai_and_fallback_research_queries(
                    semantic_queries, fallback_queries, research_axes, max_queries=5,
                )
            else:
                research_axes = []
                fallback_axes = []
            coverage_aspects = ()
            legal_context["axes_recherche_documentaire"] = research_axes
            legal_context["axes_semantiques_indicatifs"] = list(semantic_queries)
            # Preserve the planner's actual questions for synthesis without
            # treating tentative search leads as mandatory legal claims.
            legal_context["questions_juridiques_indicatives"] = semantic_synthesis_issues(research_plan)
            logger.info("JURIS_SEMANTIC_SYNTHESIS_COVERAGE request_id=%s issues=%d facets=%d",
                        request_id, len(legal_context["questions_juridiques_indicatives"]),
                        len(requested_facets))
            legal_context["strategie_recherche"] = "SEMANTIQUE_PRIORITAIRE_FONDATEUR"
        deterministic_axes = research_axes
        if unified_coverage:
            research_axes = follow_requested_points(
                deterministic_axes, _current_turn_request_text(current_question), requested_facets, research_plan,
                request_grounded=request_grounded,
                **({"preserve_explicit_dimensions": True} if request_grounded
                   and settings.juris_explicit_coverage_enabled else {}),
            )
            legal_context["axes_recherche_documentaire"] = research_axes
            legal_context["unified_coverage"] = True
            legal_context["allow_unassigned_claims"] = not deterministic_axes or request_grounded
            if request_grounded:
                legal_context["request_grounded_coverage"] = True

        # PISTE search methods cap each query at 500 characters.
        research_queries = unique_research_queries(research_queries)[:5]
        if not semantic_plan_active and duties_compensation:
            research_queries = list(duties_compensation)
        elif not semantic_plan_active and career_dispute:
            # Never let a model paraphrase displace a recognized substantive
            # axis; retain at most one independent semantic lead.
            research_queries = unique_research_queries([*career_dispute, *research_queries, *fallback_queries])[:5]
        if coverage_aspects:
            # Keep the user's actual question first, not an AI reformulation
            # that could reintroduce a different legal mechanism.
            research_queries = framework_queries([current_question], coverage_aspects)
            legal_context["framework_coverage_aspects"] = [label for label, _ in coverage_aspects]
            logger.info("JURIS_FRAMEWORK_COVERAGE request_id=%s aspects=%d",
                        request_id, len(coverage_aspects))
        if request_grounded and not (coverage_aspects or duties_compensation or career_dispute or indemnity_definition_axes):
            # Replace lower-priority expansions inside the existing query allocation.
            # Keep the initial lead and each already established deterministic axis.
            research_queries = unique_research_queries([
                *research_queries[:1],
                *(requested_search_leads(point for point in research_axes if point not in deterministic_axes)
                  if settings.juris_explicit_coverage_enabled else ()),
                *deterministic_axes,
                *(requested_search_leads(point for point in research_axes if point not in deterministic_axes)
                  if not settings.juris_explicit_coverage_enabled else ()),
                *research_queries[1:],
            ])[:(5 if settings.juris_explicit_coverage_enabled else len(research_queries))]
        if partial_axes is not None:
            partial_axes[:] = (list(research_axes) if unified_coverage else
                               list(dict.fromkeys(" ".join(query.split())[:250] for query in research_queries)))
        # Freeze discovery leads once the semantic/deterministic route is known.
        # Each connector still retrieves independently and enforces its own checks.
        discovery_articles = tuple(_cgfp_discovery_leads(
            contextual_question, request.public_service,
            semantic_plan_active=semantic_plan_active, article_leads=article_leads,
        ))
        rule_leads = tuple(() if semantic_plan_active else documentary_rule_leads(
            contextual_question, request.public_service,
        ))
        regulatory_leads = tuple(() if semantic_plan_active else _build_targeted_regulatory_queries(
            contextual_question, request.public_service,
        ))
        live_sources: list[dict] = []
        regulatory_sources: list[dict] = []
        case_law_sources: list[dict] = []
        case_law_full_text_sources: list[dict] = []
        live_issue = None
        regulatory_issue = None
        case_law_issue = None
        case_law_fulltext_issue = None
        cgfp_issue = None
        # These query sets are also used later when source relevance is assessed.
        # Initialize them in the enclosing scope and refresh them on every official
        # search pass, including the optional AI-guided refinement pass.
        code_research_queries: list[str] = list(research_queries)
        regulatory_queries: list[str] = list(research_queries)

        async def search_cgfp_index(refinement_queries: list[str] | None = None):
            if not settings.cgfp_enabled:
                return None, "Index documentaire CGFP désactivé : le pilier CGFP n'a pas été interrogé."
            snapshot_started_at = time.perf_counter()
            # Search the national CGFP discovery index once per recognized
            # sub-question. A single broad query can otherwise let its strongest
            # topic hide articles relevant to the other parts of a compound request.
            # Search the same explicit article leads in the local CGFP
            # index as in PISTE. An exact article query receives the index's
            # reference-match priority even when a broad natural-language
            # query is dominated by unrelated administrative documents.
            cgfp_discovery_queries = refinement_queries
            if cgfp_discovery_queries is None:
                cgfp_discovery_queries = list(dict.fromkeys([
                    *discovery_articles,
                    *research_queries,
                ]))[:12]
            results_by_query = await _bounded_cgfp_discovery(
                cgfp_discovery_queries,
                budget_seconds=remaining_stage_budget(JURIS_CGFP_DISCOVERY_TIMEOUT_SECONDS),
            )
            log_retrieval_time("cgfp_snapshot", snapshot_started_at)
            merged: dict[str, dict] = {}
            detected_topics: list[str] = []
            failed_queries = []
            source_metadata = None
            for query, result in zip(cgfp_discovery_queries, results_by_query):
                if isinstance(result, BaseException) or not isinstance(result, dict):
                    logger.warning("Recherche index CGFP indisponible (request_id=%s, query_length=%s, error_type=%s).", request_id, len(query), type(result).__name__)
                    failed_queries.append(query)
                    continue
                source_metadata = source_metadata or result.get("source")
                detected_topics.extend(result.get("detected_topics") or [])
                for hit in result.get("results", []):
                    article = re.sub(r"\s+", "", str(hit.get("article") or "")).upper()
                    if not article:
                        continue
                    current = merged.get(article)
                    candidate = dict(hit)
                    if current is None:
                        merged[article] = candidate
                        continue
                    combined_concepts = list(dict.fromkeys([
                        *(current.get("matched_concepts") or []),
                        *(candidate.get("matched_concepts") or []),
                    ]))[:8]
                    if float(candidate.get("score") or 0) > float(current.get("score") or 0):
                        candidate["matched_concepts"] = combined_concepts
                        merged[article] = candidate
                    else:
                        current["matched_concepts"] = combined_concepts
            ranked = sorted(
                merged.values(),
                key=lambda item: (-float(item.get("score") or 0), str(item.get("article") or "")),
            )[:20]
            if failed_queries and len(failed_queries) == len(cgfp_discovery_queries):
                return None, "Index documentaire CGFP indisponible pour tous les axes de recherche."
            return {
                "source": source_metadata,
                "results": ranked,
                "detected_topics": list(dict.fromkeys(detected_topics)),
                "queries_executed": len(cgfp_discovery_queries) - len(failed_queries),
                "partial_issue": (
                    "La recherche dans l'index CGFP a échoué pour au moins une sous-question ; les autres axes ont été conservés."
                    if failed_queries else None
                ),
            }, None

        async def search_indexed_documents(
            queries: list[str], results_by_query: list[list[dict]], *,
            include_vector: bool, budget_seconds: float,
        ) -> bool:
            """Search Neon independently of PISTE; preserve tenant RLS context.

            Raw asyncpg connections stay sequential. The tenant-scoped pool
            adapter allows at most two independent read transactions per turn.
            """
            if conn is None:
                return False
            search_started_at = time.perf_counter()
            any_failed = False
            vector_requested = bool(include_vector and settings.vector_search_enabled and request.query_embedding is not None)
            vector_completed = False
            retrieval_deadline = asyncio.get_running_loop().time() + max(0.0, budget_seconds - 0.25)

            async def bounded_search(*args, stage_cap=None, **kwargs):
                remaining = retrieval_deadline - asyncio.get_running_loop().time()
                if stage_cap is not None:
                    remaining = min(remaining, stage_cap)
                if remaining <= 0:
                    raise asyncio.TimeoutError()
                if facts_reference_date:
                    kwargs["normative_date"] = facts_reference_date
                if public_review:
                    kwargs["disable_topic_anchor"] = True
                if (settings.juris_family_hybrid_enabled and request.public_service == "FPT"
                        and kwargs.get("query_embedding") is not None and not kwargs.get("semantic_only")):
                    kwargs["family_hybrid"] = True
                return await asyncio.wait_for(search_legal_corpus(*args, **kwargs), timeout=remaining)
            # Keep stable axis order and save each finished batch immediately,
            # even if a sibling lookup expires. A raw connection stays sequential.
            # For the founder semantic path, use the handset embedding alone
            # for the initial Neon candidate retrieval. Exact graph/source
            # identity consultations remain available in later passes.
            vector_only = bool(semantic_plan_active and vector_requested
                               and not settings.juris_hybrid_with_semantic_plan)
            jobs = ([(request.question.strip()[:500], True)] if vector_requested else []) + [
                (query, False) for query in ([] if vector_only else queries)
            ]
            offset = len(results_by_query)
            results_by_query.extend([] for _ in jobs)
            completed = [False] * len(jobs)
            concurrency = (
                2 if getattr(conn, "supports_parallel_corpus_reads", False) is True else 1
            )
            gate = asyncio.Semaphore(concurrency)

            async def run_indexed_job(index, query, use_vector):
                nonlocal any_failed
                queued_at = time.perf_counter()
                exact_legi_id = not use_vector and bool(re.fullmatch(r"LEGIARTI\d{12}", query, re.I))
                async with gate:
                    job_started_at = time.perf_counter()
                    job_kind = "HYBRID" if use_vector else "EXACT" if exact_legi_id or re.fullmatch(
                        r"Code général de la fonction publique — article [LDR]\d+(?:-\d+)*", query,
                    ) else "LEXICAL"
                    if asyncio.get_running_loop().time() >= retrieval_deadline:
                        if exact_legi_id:
                            logger.warning("JURIS_EXACT_ARTICLE_LOOKUP request_id=%s article=%s outcome=INDEX_BUDGET_EXPIRED",
                                           request_id, query)
                        any_failed = True
                        logger.warning("JURIS_NEON_QUERY request_id=%s index=%d kind=%s status=QUEUE_EXPIRED queue_ms=%d",
                                       request_id, index, job_kind, round((job_started_at - queued_at) * 1000))
                        return
                    try:
                        if use_vector:
                            result = await bounded_search(
                                conn, query, effective_date,
                                limit=LEGAL_CORPUS_CANDIDATE_LIMIT,
                                query_embedding=request.query_embedding,
                                **({"semantic_only": True} if vector_only else {}),
                                stage_cap=(JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS * (0.6 if concurrency == 2 else 0.4)
                                           if queries and not vector_only else None),
                            )
                        else:
                            exact_cgfp_title = bool(re.fullmatch(
                                r"Code général de la fonction publique — article [LDR]\d+(?:-\d+)*",
                                query,
                            ))
                            if exact_cgfp_title or exact_legi_id:
                                result = await bounded_search(
                                    conn, query, effective_date, limit=4, stage_cap=JURIS_NEON_EXACT_JOB_TIMEOUT_SECONDS,
                                )
                                # No lexical substitute for an absent exact article.
                                if isinstance(result, list):
                                    result = sorted(
                                        (item for item in result
                                         if (str(item.get("source_id") or "").casefold() == query.casefold()
                                             if exact_legi_id else
                                             str(item.get("title") or "").casefold() == query.casefold())),
                                        key=lambda item: not is_verified_stored_normative_version(item),
                                    )
                            else:
                                result = await bounded_search(
                                    conn, query, effective_date, limit=LEGAL_CORPUS_CANDIDATE_LIMIT,
                                    stage_cap=JURIS_NEON_LEXICAL_JOB_TIMEOUT_SECONDS,
                                )
                    except asyncio.CancelledError:
                        if exact_legi_id:
                            logger.warning("JURIS_EXACT_ARTICLE_LOOKUP request_id=%s article=%s outcome=INDEX_CANCELLED",
                                           request_id, query)
                        raise
                    except Exception as exc:
                        if exact_legi_id:
                            logger.warning("JURIS_EXACT_ARTICLE_LOOKUP request_id=%s article=%s outcome=%s",
                                           request_id, query,
                                           "INDEX_TIMEOUT" if isinstance(exc, TimeoutError) else "INDEX_ERROR")
                        logger.warning(
                            "Recherche Neon indisponible (request_id=%s vector=%s error_type=%s)",
                            request_id, use_vector, type(exc).__name__,
                        )
                        logger.warning("JURIS_NEON_QUERY request_id=%s index=%d kind=%s status=%s queue_ms=%d elapsed_ms=%d",
                                       request_id, index, job_kind, type(exc).__name__,
                                       round((job_started_at - queued_at) * 1000),
                                       round((time.perf_counter() - job_started_at) * 1000))
                        any_failed = True
                        return
                    if not isinstance(result, list):
                        any_failed = True
                        return
                    results_by_query[offset + index] = result
                    logger.warning("JURIS_NEON_QUERY request_id=%s index=%d kind=%s status=COMPLETE queue_ms=%d elapsed_ms=%d hits=%d",
                                   request_id, index, job_kind, round((job_started_at - queued_at) * 1000),
                                   round((time.perf_counter() - job_started_at) * 1000), len(result))
                    if exact_legi_id:
                        logger.warning("JURIS_EXACT_ARTICLE_LOOKUP request_id=%s article=%s outcome=%s",
                                       request_id, query, "HIT" if result else "NOT_FOUND")
                    completed[index] = True
                    if completed_index_modes is not None:
                        completed_index_modes.add("SEMANTIC_VECTOR" if use_vector and vector_only else "HYBRID" if use_vector else "LEXICAL")

            if concurrency == 1:
                for index, (query, use_vector) in enumerate(jobs):
                    await run_indexed_job(index, query, use_vector)
            else:
                await asyncio.gather(*(
                    run_indexed_job(index, query, use_vector)
                    for index, (query, use_vector) in enumerate(jobs)
                ))
            vector_completed = bool(vector_requested and completed and completed[0])
            logger.warning(
                "JURIS_VECTOR_RETRIEVAL request_id=%s requested=%s completed=%s",
                request_id, vector_requested, vector_completed,
            )
            logger.info(
                "JURIS_NEON_RETRIEVAL request_id=%s queries=%d hits=%d elapsed_ms=%d",
                request_id, len(queries), sum(map(len, results_by_query)),
                round((time.perf_counter() - search_started_at) * 1000),
            )
            return any_failed

        bip_article_leads: list[str] = []
        bip_regulatory_leads: list[str] = []
        completed_official_searches: dict[tuple, list] = {}

        early_case_task: asyncio.Task | None = None
        early_token_task: asyncio.Task | None = None
        early_official_tasks: dict[tuple, asyncio.Task] = {}
        optional_regulatory_seed: tuple | None = None

        async def prefetch_piste_token(deadline: float):
            try:
                await asyncio.wait_for(
                    legifrance._get_token(),
                    timeout=max(0.001, deadline - asyncio.get_running_loop().time()),
                )
                return None
            except Exception as exc:
                return exc

        async def prefetch_case_law(queries: tuple[str, ...], token_task: asyncio.Task, deadline: float):
            started = time.perf_counter()
            try:
                if await token_task is not None:
                    return {}
                results = await asyncio.gather(*(
                    prefetch_official_seed(case_law_connector.search, (query, effective_date), {}, token_task, deadline)
                    for query in queries
                ))
                return dict(zip(queries, results))
            finally:
                log_retrieval_time("cetat_prefetch", started)

        async def prefetch_official_seed(search, args, kwargs, token_task, deadline):
            """Start a query already required by the normal PISTE plan; cache only completed results."""
            try:
                auth_error = await token_task
                if auth_error is not None:
                    return auth_error
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                result = await asyncio.wait_for(search(*args, **kwargs), timeout=remaining)
                if isinstance(result, list):
                    completed_official_searches[(search, args, tuple(kwargs.items()))] = result
                return result
            except Exception as exc:
                return exc

        async def search_official_pillars(
            cgfp_article_queries: list[str] | None, deadline: float, *, snapshot_task: asyncio.Task | None = None,
        ):
            nonlocal code_research_queries, regulatory_queries
            nonlocal early_token_task, early_case_task
            loop = asyncio.get_running_loop()
            piste_started_at = time.perf_counter()

            async def search_within_budget(search, *args, **kwargs):
                key = (search, args, tuple(kwargs.items()))
                early_task = early_official_tasks.pop(key, None)
                if early_task is not None:
                    if early_task.done():
                        result = early_task.result()
                    else:
                        result = await asyncio.wait_for(early_task, timeout=max(0.001, deadline - loop.time()))
                    logger.info("JURIS_PISTE_PARALLEL_REUSED request_id=%s", request_id)
                    if not isinstance(result, Exception):
                        return result
                    if key != optional_regulatory_seed:
                        raise result
                    # The optional seed must not consume the normal lookup
                    # when it fails before the PISTE search phase begins.
                    logger.info("JURIS_PISTE_OPTIONAL_SEED_FALLBACK request_id=%s", request_id)
                if key in completed_official_searches:
                    return completed_official_searches[key]
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                result = await asyncio.wait_for(search(*args, **kwargs), timeout=remaining)
                if isinstance(result, list):
                    completed_official_searches[key] = result
                return result

            if not legifrance.configured:
                issue = "Identifiants PISTE non configurés : les recherches officielles Légifrance n'ont pas été exécutées."
                return [], [], [], issue, issue, issue, issue, []
            token_started_at = time.perf_counter()
            try:
                # Refresh OAuth once before the date-scoped searches to avoid token races.
                if early_token_task is not None:
                    task, early_token_task = early_token_task, None
                    auth_error = await task
                    if auth_error is not None:
                        raise auth_error
                else:
                    await search_within_budget(legifrance._get_token)
            except LegifranceUnavailable:
                logger.warning("PISTE_AUTH_UNAVAILABLE request_id=%s", request_id)
                issue = "Authentification PISTE impossible : les recherches officielles n'ont pas pu être exécutées."
                return [], [], [], issue, issue, issue, issue, []
            finally:
                log_retrieval_time("piste_oauth", token_started_at)

            date_roles: dict[date, str] = {}
            if period_start:
                date_roles[period_start] = "START"
            if period_end:
                date_roles[period_end] = "END"
            # Always add today's version, even when the user supplied a past date.
            date_roles.setdefault(effective_date, "END" if period_start and not period_end else "CURRENT")
            comparison_dates = sorted(date_roles)
            # The complete local CGFP snapshot is searched as a discovery
            # index. Its strongest article references become exact Légifrance
            # lookups; the snapshot itself never upgrades to verified evidence.
            # Keep every recognized research axis and reserve a bounded
            # additional budget for up to three exact CGFP article lookups.
            # Exact article calls are essential when lexical discovery identifies
            # a provision whose title/body does not repeat the user's wording.
            targeted_cgfp_articles = list(discovery_articles)
            # Keep one exact graph identity within the existing query cap.
            # Ordinary research axes still keep their slots.
            exact_graph_ids = [query for query in bip_article_leads
                               if re.fullmatch(r"LEGIARTI\d{12}", query)][:1]
            targeted_cgfp_articles = list(dict.fromkeys([
                *exact_graph_ids, *targeted_cgfp_articles, *bip_article_leads,
            ]))
            # Reserve exact CGFP provisions instead of allowing broad
            # snapshot discovery to consume the bounded CGFP query budget.
            code_query_inputs = normative_queries
            code_research_queries = _build_code_research_queries(
                code_query_inputs,
                [*targeted_cgfp_articles, *(cgfp_article_queries or [])],
                max_queries=8,
            )
            # These targeted, exact-number queries are sent only to the LODA
            # regulatory-text endpoint. They do not consume the CGFP or CETAT
            # query budgets and preserve the applicable FPT implementing texts.
            exact_rule_queries = [
                f"{'loi' if lead[1] == '68-1250' else 'décret'} n° {lead[1]} article {lead[2]} {lead[0]}"
                for lead in rule_leads
            ][:3]
            regulatory_queries = list(dict.fromkeys([
                *exact_rule_queries,
                *regulatory_leads,
                *bip_regulatory_leads,
                *normative_queries,
            ]))
            async def search_code_pillar():
                nonlocal code_research_queries
                code_started_at = time.perf_counter()

                async def fetch_article(query, requested_date):
                    try:
                        if career_dispute and query == career_dispute[1]:
                            # CODE_DATE defaults to CGFP. L242-1 here is CRPA,
                            # so use the named code, never a CGFP number match.
                            return await search_within_budget(
                                legifrance.search_code_articles, "article L242-1", requested_date,
                                code_name="Code des relations entre le public et l'administration",
                            )
                        return await search_within_budget(legifrance.search_code_articles, query, requested_date)
                    except Exception as exc:
                        return exc

                tasks = {}
                async with asyncio.TaskGroup() as group:
                    # Send the known exact references first when upstream slots
                    # are shared by many code searches. Keep result order stable.
                    initial_order = sorted(code_research_queries, key=lambda query: query not in targeted_cgfp_articles)
                    for requested_date in comparison_dates:
                        for query in initial_order:
                            tasks[requested_date, query] = group.create_task(fetch_article(query, requested_date))
                    if snapshot_task is not None:
                        found, _ = await snapshot_task
                        discovered = _cgfp_article_discovery_queries(found, request.public_service)
                        code_research_queries = _build_code_research_queries(
                            code_query_inputs, [*targeted_cgfp_articles, *discovered], max_queries=8,
                        )
                        for requested_date in comparison_dates:
                            for query in code_research_queries:
                                if (requested_date, query) not in tasks:
                                    tasks[requested_date, query] = group.create_task(fetch_article(query, requested_date))
                log_retrieval_time("code", code_started_at)
                return [
                    [tasks[requested_date, query].result() for query in code_research_queries]
                    for requested_date in comparison_dates
                ]

            async def search_regulatory_pillar():
                regulatory_started_at = time.perf_counter()
                results = await asyncio.gather(*(
                    asyncio.gather(*(
                        search_within_budget(legifrance.search_regulatory_texts, query, requested_date, limit=3)
                        for query in regulatory_queries
                    ), return_exceptions=True)
                    for requested_date in comparison_dates
                ))
                log_retrieval_time("loda", regulatory_started_at)
                return results

            async def search_case_law_pillar():
                nonlocal early_case_task
                case_started_at = time.perf_counter()
                early_results = {}
                if early_case_task is not None:
                    task, early_case_task = early_case_task, None
                    early_results = await task

                async def consult(query):
                    if query in early_results:
                        return early_results[query]
                    return await search_within_budget(case_law_connector.search, query, effective_date)

                results = await asyncio.gather(*(
                    consult(query) for query in research_queries
                ), return_exceptions=True)
                log_retrieval_time("cetat_search", case_started_at)
                return results

            # Only the supplemental article lookups depend on the snapshot.
            # LODA and CETAT use the same search axes and deadlines as before.
            async with asyncio.TaskGroup() as group:
                code_task = group.create_task(search_code_pillar())
                regulatory_task = group.create_task(search_regulatory_pillar())
                case_task = group.create_task(search_case_law_pillar())
            endpoint_results = list(zip(code_task.result(), regulatory_task.result()))
            case_results = case_task.result()
            timeout_count = sum(
                isinstance(result, asyncio.TimeoutError)
                for groups in endpoint_results
                for group in groups
                for result in group
            ) + sum(isinstance(result, asyncio.TimeoutError) for result in case_results)
            code_result, regulatory_result = [], []
            code_failures, regulatory_failures = [], []
            for requested_date, (code_queries_result, regulatory_queries_result) in zip(comparison_dates, endpoint_results):
                endpoint = date_roles[requested_date]
                for query, code_at_date in zip(code_research_queries, code_queries_result):
                    if isinstance(code_at_date, BaseException) or not isinstance(code_at_date, list):
                        logger.warning("Recherche code Légifrance en échec (request_id=%s, date=%s, query_length=%s, error_type=%s).", request_id, requested_date, len(query), type(code_at_date).__name__)
                        code_failures.append((requested_date.isoformat(), query))
                    else:
                        code_result.extend(_tag_official_versions(code_at_date, requested_date, endpoint))
                for query, regulatory_at_date in zip(regulatory_queries, regulatory_queries_result):
                    if isinstance(regulatory_at_date, BaseException) or not isinstance(regulatory_at_date, list):
                        logger.warning("Recherche réglementaire Légifrance en échec (request_id=%s, date=%s, query_length=%s, error_type=%s).", request_id, requested_date, len(query), type(regulatory_at_date).__name__)
                        regulatory_failures.append((requested_date.isoformat(), query))
                    else:
                        regulatory_result.extend(_tag_official_versions(regulatory_at_date, requested_date, endpoint))

            # De-duplicate repeated hits returned by overlapping research axes.
            unique_code = {}
            for source in code_result:
                unique_code[source.get("source_id") or str(id(source))] = source
            code_result = list(unique_code.values())

            # Exact-number retrieval may overlap the broad search; keep one
            # canonical source per dated source ID to avoid ambiguous citations.
            unique_regulatory = {}
            for source in regulatory_result:
                unique_regulatory.setdefault(source.get("source_id") or str(id(source)), source)
            regulatory_result = list(unique_regulatory.values())

            case_results_by_query = []
            case_search_failed = False
            case_search_succeeded = 0
            for query, result in zip(research_queries, case_results):
                if isinstance(result, BaseException) or not isinstance(result, list):
                    logger.warning("Recherche CETAT en échec (request_id=%s, query_length=%s, error_type=%s).", request_id, len(query), type(result).__name__)
                    case_search_failed = True
                    case_results_by_query.append([])
                else:
                    case_search_succeeded += 1
                    case_results_by_query.append(result)
            # Round-robin across the independent research axes: otherwise the
            # first broad query can monopolize the consultation budget and hide
            # decisions found only by a focused sub-question.
            case_result = interleave_case_law_results(case_results_by_query, limit=30)
            code_total = len(comparison_dates) * len(code_research_queries)
            regulatory_total = len(comparison_dates) * len(regulatory_queries)
            code_issue = (
                "La recherche d'articles du CGFP sur Légifrance est indisponible pour tous les axes et dates interrogés."
                if code_failures and len(code_failures) == code_total else None
            )
            regulatory_search_issue = (
                "La recherche des lois, décrets et arrêtés sur Légifrance est indisponible pour tous les axes et dates interrogés."
                if regulatory_failures and len(regulatory_failures) == regulatory_total else None
            )
            search_warnings = []
            if code_failures and code_issue is None:
                search_warnings.append(
                    "La recherche d'articles du CGFP a échoué pour certains axes ou certaines dates ; les résultats obtenus ont été conservés."
                )
            if regulatory_failures and regulatory_search_issue is None:
                search_warnings.append(
                    "La recherche des textes réglementaires a échoué pour certains axes ou certaines dates ; les résultats obtenus ont été conservés."
                )
            case_search_issue = (
                "La recherche de jurisprudence administrative (fonds CETAT) est indisponible pour tous les axes interrogés."
                if case_search_failed and case_search_succeeded == 0 else None
            )
            if case_search_failed and case_search_succeeded:
                search_warnings.append(
                    "La recherche de jurisprudence a échoué pour certaines sous-questions ; les résultats des autres axes ont été conservés."
                )
            elif case_search_issue and not re.search(
                r"jurisprudence|arr[eê]t|d[eé]cision du conseil d['’]etat|tribunal administratif",
                current_question,
                re.IGNORECASE,
            ):
                search_warnings.append(case_search_issue)
                case_search_issue = None
            temporal_issue = None
            if period_start and period_start < (period_end or effective_date) and len(comparison_dates) > 1 and (code_failures or regulatory_failures):
                temporal_issue = (
                    "Comparaison temporelle incomplète : Légifrance n'a pas répondu pour les deux bornes "
                    "de la période. Aucune conclusion couvrant toute la période n'est autorisée."
                )
            logger.warning(
                "JURIS_PISTE_RETRIEVAL request_id=%s code_hits=%d regulatory_hits=%d "
                "case_hits=%d failed=%d timeouts=%d",
                request_id, len(code_result), len(regulatory_result), len(case_result),
                len(code_failures) + len(regulatory_failures) + sum(
                    isinstance(result, BaseException) or not isinstance(result, list) for result in case_results
                ),
                timeout_count,
            )
            log_retrieval_time("piste", piste_started_at)
            return (
                code_result, regulatory_result, case_result,
                code_issue, regulatory_search_issue, case_search_issue, temporal_issue,
                search_warnings,
            )

        piste_search_deadline: float | None = None

        def recover_official_results(issue: str):
            roles = {}
            if period_start:
                roles[period_start] = "START"
            if period_end:
                roles[period_end] = "END"
            roles.setdefault(effective_date, "END" if period_start and not period_end else "CURRENT")
            code, regulatory, cases = _recover_completed_official_searches(
                completed_official_searches,
                code_search=legifrance.search_code_articles,
                regulatory_search=legifrance.search_regulatory_texts,
                case_search=case_law_connector.search,
                date_roles=roles,
            )
            logger.info("JURIS_PISTE_PARTIAL_RECOVERY request_id=%s code=%d regulatory=%d case=%d",
                        request_id, len(code), len(regulatory), len(cases))
            temporal_warning = issue if period_start or period_end else None
            return code, regulatory, cases, (
                None if code else issue
            ), (None if regulatory else issue), (None if cases else issue), temporal_warning, [issue]

        async def search_official_pillars_with_deadline(
            cgfp_article_queries: list[str] | None = None, *, snapshot_task: asyncio.Task | None = None,
        ):
            """Prioritize live PISTE within one shared budget for the complete request."""
            nonlocal piste_search_deadline
            loop = asyncio.get_running_loop()
            if piste_search_deadline is None:
                piste_search_deadline = loop.time() + PISTE_SEARCH_TIMEOUT_SECONDS
            remaining = piste_search_deadline - loop.time()
            if remaining <= 0:
                issue = (
                    "Budget de recherche PISTE épuisé ; "
                    "Juris poursuit avec le corpus juridique permanent."
                )
                logger.warning("PISTE_SEARCH_BUDGET_EXHAUSTED request_id=%s", request_id)
                return recover_official_results(issue)
            try:
                with legifrance.public_consultation_scope(request_id):
                    return await search_official_pillars(cgfp_article_queries, piste_search_deadline, snapshot_task=snapshot_task)
            except asyncio.TimeoutError:
                issue = (
                    f"Recherche PISTE interrompue après {PISTE_SEARCH_TIMEOUT_SECONDS:.0f} secondes ; "
                    "Juris poursuit avec le corpus juridique permanent."
                )
                logger.warning(
                    "PISTE_SEARCH_DEADLINE_EXCEEDED request_id=%s deadline_seconds=%s",
                    request_id, PISTE_SEARCH_TIMEOUT_SECONDS,
                )
                return recover_official_results(issue)
            except Exception as exc:
                issue = (
                    "La recherche PISTE a rencontré une erreur ; "
                    "Juris poursuit avec le corpus juridique permanent."
                )
                logger.warning(
                    "PISTE_SEARCH_FAILED request_id=%s error_type=%s",
                    request_id, type(exc).__name__,
                )
                return recover_official_results(issue)

        # Search Neon before deciding whether a live consultation is needed.
        # A local timeout preserves completed batches and leaves PISTE eligible.
        normative_queries = research_queries
        initial_document_queries = list(research_queries)
        if not semantic_plan_active:
            initial_document_queries = _indexed_research_queries(
                contextual_question, request.public_service, initial_document_queries,
                article_leads=article_leads, rule_leads=rule_leads,
            )
        else:
            initial_document_queries = list(dict.fromkeys([
                *(f"Code général de la fonction publique — {query}" for query in discovery_articles),
                *initial_document_queries,
            ]))
        stored_by_query: list[list[dict]] = []

        async def bounded_initial_index_search():
            neon_started_at = time.perf_counter()
            try:
                return await asyncio.wait_for(
                    search_indexed_documents(
                        initial_document_queries, stored_by_query, include_vector=True,
                        budget_seconds=JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS,
                    ),
                    timeout=JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "JURIS_NEON_RETRIEVAL_TIMEOUT request_id=%s deadline_seconds=%s",
                    request_id, JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS,
                )
                return True
            finally:
                log_retrieval_time("neon_index", neon_started_at)

        # CGFP snapshot discovery is a local read independent of the Neon
        # connection. Run them together; PISTE still waits for the corpus
        # coverage decision and still sees any additional snapshot leads.
        async with asyncio.TaskGroup() as group:
            snapshot_task = group.create_task(search_cgfp_index())
            # Only prefetch when the existing Corpus First skip policy cannot
            # apply, regardless of how the question intent was classified.
            # Exact article and regulatory leads still depend on corpus discovery.
            corpus_crosscheck = (getattr(settings, "juris_corpus_crosscheck_enabled", False) is True
                                 and request.public_service == "FPT")
            live_required = (
                (not targeted and (corpus_crosscheck or semantic_plan_active))
                or parsed_date is not None or bool(period_start or period_end)
                or question_intent == "PERSONAL_CASE"
                or (not (targeted and research_axes) and not _is_simple_definition_question(
                    current_question, requested_facets=requested_facets))
                or bool(re.search(r"jurisprudence|arrêt|décision|article\s+[LDR]\s*\d", current_question, re.I))
            )
            if conn is not None and live_required and not targeted and legifrance.configured and research_queries:
                early_deadline = asyncio.get_running_loop().time() + PISTE_SEARCH_TIMEOUT_SECONDS
                early_token_task = group.create_task(prefetch_piste_token(early_deadline))
                early_case_task = group.create_task(
                    prefetch_case_law(tuple(research_queries), early_token_task, early_deadline)
                )
                if corpus_crosscheck:
                    # Prefetch only queries already guaranteed to run at the
                    # current effective date. Corpus/snapshot leads stay in the
                    # normal planning stage and reuse completed responses.
                    code_seed = next((query for query in _build_code_research_queries(research_queries, max_queries=8)
                                      if not (career_dispute and query == career_dispute[1])), None)
                    regulatory_prefetch_limit = 2 if settings.juris_parallel_regulatory_prefetch_enabled else 1
                    seeds = [
                        (legifrance.search_regulatory_texts, (query, effective_date), {"limit": 3})
                        for query in research_queries[:regulatory_prefetch_limit]
                    ]
                    if regulatory_prefetch_limit == 2 and len(seeds) == 2:
                        search, args, kwargs = seeds[1]
                        optional_regulatory_seed = (search, args, tuple(kwargs.items()))
                    if code_seed:
                        seeds.append((legifrance.search_code_articles, (code_seed, effective_date), {}))
                    for search, args, kwargs in seeds:
                        key = (search, args, tuple(kwargs.items()))
                        early_official_tasks[key] = group.create_task(
                            prefetch_official_seed(search, args, kwargs, early_token_task, early_deadline)
                        )
                    logger.warning("JURIS_PISTE_PARALLEL_PREFETCH request_id=%s scheduled=%d",
                                   request_id, len(early_official_tasks))
            index_start = time.perf_counter()
            stored_search_failed = await bounded_initial_index_search()
            graph_local, graph_code, graph_regulatory = [], [], []
            exact_link_priority = (
                settings.juris_neon_exact_priority_enabled and request.public_service == "FPT"
            )
            previous_links_cached = None
            graph_budget_for_links = 0.0
            if settings.juris_legal_graph_enabled:
                graph_local, graph_code, graph_regulatory = _legal_graph_queries(
                    stored_by_query, research_axes or research_queries, request.public_service,
                    initial_document_queries,
                    **({"allow_fragmented": True} if settings.juris_linked_evidence_enabled
                       and request.public_service == "FPT" else {}),
                )
                if (settings.juris_persistent_graph_enabled and conn is not None
                        and any(stored_by_query) and not period_start and not period_end
                        and getattr(conn, "supports_parallel_corpus_reads", False) is True
                        and not (evidence_continuity and settings.juris_linked_evidence_enabled and graph_local)):
                    # Keep time for a confirmed local lead before querying the optional stored graph.
                    # Retain completed batches after a partial failure, but never
                    # extend the exhausted Neon deadline for optional graph I/O.
                    # A fast failure can still leave time for useful graph leads.
                    # Match the indexed reader's 250 ms cancellation/cleanup reserve.
                    index_remaining = max(0.0, JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS
                                          - 0.25 - (time.perf_counter() - index_start))
                    graph_budget = min(
                        index_remaining,
                        optional_ai_budget(1.0) if settings.juris_simple_pipeline_enabled
                        else remaining_stage_budget(0.5),
                    )
                    # The optional graph should not start a DB transaction
                    # with almost no time for acquisition, RLS or rollback.
                    graph_min_budget = 0.6 if settings.juris_corpus_crosscheck_enabled or evidence_continuity else 0.1
                    if graph_budget <= graph_min_budget:
                        logger.info("JURIS_PERSISTENT_GRAPH_SKIPPED request_id=%s reason=BUDGET_EXHAUSTED",
                                    request_id)
                    if (exact_link_priority and graph_budget > graph_min_budget
                            and (not stored_search_failed or (evidence_continuity and graph_local))):
                        previous_links_cached = _linked_cgfp_queries(
                            stored_by_query, research_queries, request.public_service, initial_document_queries,
                        ) if settings.juris_article_links_enabled else []
                        if any(_is_exact_neon_link(query) for query in (*graph_local, *previous_links_cached)):
                            # Reallocate only time already available to the optional
                            # persistent graph. No extra DB slot, deadline or model call.
                            graph_budget_for_links = graph_budget
                            logger.warning(
                                "JURIS_NEON_EXACT_PRIORITY request_id=%s reallocated_ms=%d",
                                request_id, round(graph_budget_for_links * 1000),
                            )
                    if graph_budget > graph_min_budget and not graph_budget_for_links:
                        candidates = (
                            item for batch in stored_by_query for item in batch
                            if isinstance(item, dict) and not _is_private_test_source(item)
                            and _citation_is_valid(item)
                            and _source_relevant_for_target(
                                research_axes or research_queries, item, request.public_service,
                            )
                        )
                        graph_started = time.perf_counter()
                        try:
                            persistent_local, persistent_code, persistent_regulatory = await asyncio.wait_for(
                                stored_reference_queries(conn, candidates,
                                    searched=(*initial_document_queries, *graph_local, *graph_code, *graph_regulatory),
                                    **({"statement_timeout_ms": max(1, int((graph_budget - 0.35) * 1000))}
                                       if settings.juris_corpus_crosscheck_enabled or evidence_continuity else {})),
                                timeout=graph_budget,
                            )
                        except Exception as exc:
                            logger.warning("JURIS_PERSISTENT_GRAPH_FALLBACK request_id=%s error_type=%s elapsed_ms=%d budget_ms=%d",
                                           request_id, type(exc).__name__, round((time.perf_counter() - graph_started) * 1000),
                                           round(graph_budget * 1000))
                        else:
                            graph_local = list(dict.fromkeys([*graph_local, *persistent_local]))[:3]
                            merged_code = list(dict.fromkeys([*graph_code, *persistent_code]))
                            exact_id = next((query for query in merged_code
                                             if re.fullmatch(r"LEGIARTI\d{12}", query)), None)
                            graph_code = ([query for query in merged_code if query != exact_id][:2] + [exact_id]
                                          if exact_id else merged_code[:3])
                            graph_regulatory = list(dict.fromkeys([*graph_regulatory, *persistent_regulatory]))[:3]
                            logger.warning("JURIS_PERSISTENT_GRAPH request_id=%s local=%d code=%d regulatory=%d",
                                           request_id, len(persistent_local), len(persistent_code), len(persistent_regulatory))
                logger.info("JURIS_LEGAL_GRAPH request_id=%s local=%d code=%d regulatory=%d",
                            request_id, len(graph_local), len(graph_code), len(graph_regulatory))
            if ((settings.juris_article_links_enabled or settings.juris_legal_graph_enabled)
                    and (not stored_search_failed or (evidence_continuity and graph_local))
                    and not period_start and not period_end):
                link_cap = 1.0 + graph_budget_for_links
                spare = min(link_cap, JURIS_INDEXED_RETRIEVAL_TIMEOUT_SECONDS - (time.perf_counter() - index_start),
                            remaining_stage_budget(link_cap))
                if spare > 0.3:
                    previous_links = previous_links_cached
                    if previous_links is None:
                        previous_links = _linked_cgfp_queries(
                            stored_by_query, research_queries, request.public_service, initial_document_queries,
                        ) if settings.juris_article_links_enabled else []
                    links = (_prioritize_neon_links([*graph_local, *previous_links]) if exact_link_priority
                             else list(dict.fromkeys([*graph_local, *previous_links]))[:2])
                    if links:
                        link_start = time.perf_counter()
                        first_hop_offset = len(stored_by_query)
                        try:
                            await asyncio.wait_for(search_indexed_documents(
                                links, stored_by_query, include_vector=False, budget_seconds=spare,
                            ), timeout=spare)
                        except TimeoutError:
                            logger.info("JURIS_LINK_LOOKUP_TIMEOUT request_id=%s", request_id)
                        finally:
                            if exact_link_priority:
                                logger.warning(
                                    "JURIS_NEON_LINK_LOOKUP request_id=%s exact=%d budget_ms=%d elapsed_ms=%d hits=%d",
                                    request_id, sum(_is_exact_neon_link(query) for query in links),
                                    round(spare * 1000), round((time.perf_counter() - link_start) * 1000),
                                    sum(len(batch) for batch in stored_by_query[first_hop_offset:]),
                                )
                        if settings.juris_legal_graph_enabled:
                            # Only newly retrieved, relevant, identity-matched targets
                            # may supply a second-hop lead. Keep the same Neon deadline.
                            linked_candidates = [
                                item for batch in stored_by_query[first_hop_offset:] for item in batch
                                if isinstance(item, dict) and not _is_private_test_source(item)
                                and _citation_is_valid(item)
                                and _source_relevant_for_target(
                                    research_axes or research_queries, item, request.public_service,
                                )
                            ]
                            next_local, next_code, next_regulatory = second_hop_queries(
                                linked_candidates, links,
                                searched=(*initial_document_queries, *graph_local, *graph_code, *graph_regulatory),
                                **({"allow_fragmented": True} if settings.juris_linked_evidence_enabled
                                   and request.public_service == "FPT" else {}),
                            )
                            graph_code = list(dict.fromkeys([*graph_code, *next_code]))[:3]
                            graph_regulatory = list(dict.fromkeys([*graph_regulatory, *next_regulatory]))[:3]
                            remaining = min(spare - (time.perf_counter() - link_start),
                                            remaining_stage_budget(1.0))
                            if next_local and remaining > 0.3:
                                try:
                                    await asyncio.wait_for(search_indexed_documents(
                                        next_local, stored_by_query, include_vector=False,
                                        budget_seconds=remaining,
                                    ), timeout=remaining)
                                except TimeoutError:
                                    logger.info("JURIS_LINK_LOOKUP_TIMEOUT request_id=%s", request_id)
                            logger.warning(
                                "JURIS_LEGAL_GRAPH_HOP2 request_id=%s local=%d code=%d regulatory=%d",
                                request_id, len(next_local), len(next_code), len(next_regulatory),
                            )
            bip_reference_passages = [] if (settings.juris_corpus_crosscheck_enabled or corpus_review) else None
            if private_bip_cards is not None:
                private_bip_cards.extend(_private_bip_cards(
                    stored_by_query, research_axes or research_queries, request.public_service,
                    authorized=getattr(conn, '_include_private_cig', False) is True,
                    question=contextual_question, agent_status=legal_context.get("agent_status"),
                    **({"passage_priorities": True} if evidence_continuity else {}),
                    **({"reference_passages": bip_reference_passages}
                       if bip_reference_passages is not None else {}),
                ))
            bip_article_leads, bip_regulatory_leads = _corpus_reference_leads(
                stored_by_query, research_axes or research_queries, request.public_service,
                private_cards=(private_bip_cards or ()) if bip_reference_passages is None else (),
            )
            if bip_reference_passages:
                private_articles, private_instruments = _private_bip_public_leads(bip_reference_passages)
                bip_article_leads = _merge_bip_public_leads(bip_article_leads, private_articles)
                bip_regulatory_leads = _merge_bip_public_leads(bip_regulatory_leads, private_instruments)
                logger.info("JURIS_BIP_REFERENCE_DISCOVERY request_id=%s cards=%d articles=%d instruments=%d",
                            request_id, len(bip_reference_passages), len(private_articles), len(private_instruments))
                bip_reference_passages.clear()
            # Skip only redundant graph lookups, not explicit user searches,
            # historical comparisons or independently planned legal axes.
            if not stored_search_failed and parsed_date is None and not period_start and not period_end:
                graph_code = _uncovered_graph_code_leads(
                    stored_by_query, graph_code, request.public_service,
                )
            # Precise article edges supplement, never replace, the old discovery leads.
            bip_article_leads = list(dict.fromkeys([*graph_code, *bip_article_leads]))
            bip_regulatory_leads = list(dict.fromkeys([*graph_regulatory, *bip_regulatory_leads]))
            logger.info("JURIS_CORPUS_REFERENCE_LEADS request_id=%s articles=%d instruments=%d", request_id, len(bip_article_leads), len(bip_regulatory_leads))
            # Private PDF content must never enter planning, synthesis or claim validation.
            stored_by_query[:] = [[item for item in batch if not _is_private_test_source(item)] for batch in stored_by_query]
            if targeted and not stored_search_failed and not (parsed_date or period_start or period_end):
                # Preserve the primary search, exact references and all case-law searches.
                # Remove only secondary normative queries already supported by a local passage.
                local_norms = list(_verified_local_norms(stored_by_query, request.public_service,
                                                       agent_status=legal_context.get("agent_status")))
                missing = _missing_local_points(local_norms,
                                                research_queries[1:], request.public_service, require_passage=True)
                normative_queries = [*research_queries[:1], *missing]
                logger.info("JURIS_PISTE_NORMATIVE_PLAN request_id=%s planned=%d retained=%d",
                            request_id, len(research_queries), len(normative_queries))
            skip_live = (
                not live_required
                and not stored_search_failed
                and not graph_code
                and (not targeted or not (regulatory_leads or rule_leads))
                and (not targeted or not _uncovered_graph_code_leads(
                    stored_by_query, [*bip_article_leads, *discovery_articles], request.public_service))
                and not _uncovered_regulatory_leads(stored_by_query, bip_regulatory_leads, request.public_service)
                and _local_normative_coverage(
                    stored_by_query, research_axes or research_queries, request.public_service,
                    **({"require_passage": True, "agent_status": legal_context.get("agent_status")} if targeted else {}),
                )
            )
            if skip_live:
                official_result = ([], [], [], None, None, None, None, [])
                logger.info("JURIS_CORPUS_FIRST_PISTE_SKIPPED request_id=%s", request_id)
            else:
                logger.info("JURIS_CORPUS_FIRST_PISTE_COMPLEMENT request_id=%s", request_id)
                official_result = await search_official_pillars_with_deadline(snapshot_task=snapshot_task)
        found, cgfp_issue = snapshot_task.result()
        cgfp_partial_issue = found.get("partial_issue") if isinstance(found, dict) else None
        (
            live_sources, regulatory_sources, case_law_sources,
            live_issue, regulatory_issue, case_law_issue, temporal_issue, search_warnings,
        ) = official_result

        # Discovery coverage must also consider actual searches, not just lexical
        # fallback axes. These leads remain advisory and never become claim axes.
        refinement_axes = (
            research_axes if unified_coverage else unique_research_queries([*fallback_axes, *research_queries])
            if unified_coverage or settings.juris_answer_completeness_enabled else fallback_axes
        )
        # One bounded evidence-guided refinement pass: Gemini reviews what the
        # official searches actually returned, identifies uncovered legal issues,
        # and may request a small number of genuinely new searches. It cannot
        # promote a result to evidence; the same official verification path runs again.
        # Definitions use the initial evidence pass; reserve AI refinement for
        # legal frameworks and individual cases where coverage may be complex.
        if (
            research_plan is not None
            and not general_tpt_framework_question
            and legal_context.get("requested_response_mode") != "GENERAL_DEFINITION"
            # Avoid a second planning/network cycle for ordinary questions
            # when the initial indexed search already returned candidates.
            # Compound cases retain refinement; all evidence checks remain downstream.
            and (question_intent == "PERSONAL_CASE" or len(fallback_axes) > 1)
            and (not gemini_primary_in_cooldown() or groq_optional_available(
                contextual_question, standard_request=groq_standard_scope,
            ))
            and remaining_stage_budget(30.0) >= 30.0
            # Keep the existing generation/verification reserve when expanding
            # the discovery coverage check. No extra refinement round.
            and (not (unified_coverage or evidence_continuity or settings.juris_answer_completeness_enabled)
                 or optional_ai_budget(15.0) >= 15.0)
            and _needs_research_refinement(
                stored_by_query, refinement_axes, request.public_service,
                [*live_sources, *regulatory_sources, *case_law_sources],
                **({"unified_coverage": True} if unified_coverage or evidence_continuity else {}),
                **({"request_grounded": True} if request_grounded or evidence_continuity else {}),
            )
        ):
            defense_decisions = (
                _defense_refinement_case_law(
                    case_law_sources, stored_by_query, research_axes or research_queries,
                    context=legal_context,
                ) if settings.juris_legal_playbooks_enabled else []
            )
            first_pass_evidence = [
                # Reuse the six existing public slots; never send local/private pieces.
                *_refinement_public_evidence(
                    [*live_sources, *regulatory_sources], stored_by_query,
                    limit=6 - len(defense_decisions),
                    include_indexed=unified_coverage or settings.juris_answer_completeness_enabled,
                ),
                *defense_decisions,
                *(
                    [{"source_type": "CGFP_SNAPSHOT", **item}
                     for item in (found or {}).get("results", [])[:4]]
                    if isinstance(found, dict) else []
                ),
            ]
            try:
                refinement = await asyncio.wait_for(
                    plan_legal_research(
                        question=contextual_question,
                        employer=_effective_employer_for_versant(request.public_service, conversation_employer),
                        facts_period=temporal_context,
                        legal_context=legal_context,
                        conversation_history=provider_history,
                        previous_queries=research_queries,
                        retrieved_evidence=first_pass_evidence,
                        **_provider_usage_kwargs(plan_legal_research, ai_usage_events),
                    ),
                    timeout=min(7.0, settings.ai_timeout_seconds),
                )
            except (AIProviderUnavailable, asyncio.TimeoutError) as exc:
                refinement = None
                logger.warning(
                    "Affinage IA indisponible ou trop lent ; conservation des résultats initiaux (request_id=%s, error_type=%s).",
                    request_id, type(exc).__name__,
                )
            if refinement is not None:
                additional_queries = unique_research_queries(
                    refinement.queries, excluding=research_queries,
                )[:2]
                # Model-generated issue labels are advisory only. Mandatory
                # coverage axes remain the deterministic axes derived from the
                # user's question; an LLM refinement cannot invent obligations.
                if additional_queries:
                    research_queries = [*research_queries, *additional_queries][:7]
                    normative_queries = [*normative_queries, *(q for q in additional_queries if q in research_queries)]
                    logger.info(
                        "Recherche juridique affinée par IA : %d requête(s) complémentaire(s).",
                        len(additional_queries),
                    )
                    async def refine_official_sources():
                        second_found, second_issue = await search_cgfp_index(additional_queries)
                        article_queries = _cgfp_article_discovery_queries(second_found, request.public_service)
                        result = await search_official_pillars_with_deadline(article_queries)
                        return second_found, second_issue, result

                    async def refine_indexed_sources():
                        refinement_budget = remaining_stage_budget(6.0)
                        additional_document_queries = [
                            query for query in additional_queries if query not in initial_document_queries
                        ]
                        if conn is None or not additional_document_queries or refinement_budget <= 0.25:
                            return False
                        try:
                            return await asyncio.wait_for(
                                search_indexed_documents(
                                    additional_document_queries, stored_by_query, include_vector=False,
                                    budget_seconds=refinement_budget,
                                ),
                                timeout=refinement_budget,
                            )
                        except asyncio.TimeoutError:
                            logger.warning(
                                "JURIS_NEON_REFINEMENT_TIMEOUT request_id=%s", request_id,
                            )
                            return True

                    refinement_result, refined_failed = await asyncio.gather(
                        refine_official_sources(), refine_indexed_sources(),
                    )
                    stored_search_failed = stored_search_failed or refined_failed
                    second_found, second_cgfp_issue, second_result = refinement_result
                    if isinstance(second_found, dict):
                        merged_snapshot = {
                            str(item.get("article") or ""): item
                            for item in (found or {}).get("results", [])
                            if isinstance(item, dict)
                        } if isinstance(found, dict) else {}
                        for item in second_found.get("results", []):
                            if isinstance(item, dict):
                                merged_snapshot[str(item.get("article") or "")] = item
                        found = {**(found or {}), **second_found, "results": list(merged_snapshot.values())}
                        cgfp_issue = None
                    elif not isinstance(found, dict):
                        cgfp_issue = second_cgfp_issue or cgfp_issue
                    cgfp_partial_issue = found.get("partial_issue") if isinstance(found, dict) else cgfp_partial_issue
                    (
                        live_sources_2, regulatory_sources_2, case_law_sources_2,
                        live_issue_2, regulatory_issue_2, case_law_issue_2, temporal_issue_2, warnings_2,
                    ) = second_result
                    def merge_sources(existing, additions):
                        merged = {str(item.get("source_id") or id(item)): item for item in existing}
                        for item in additions:
                            merged[str(item.get("source_id") or id(item))] = item
                        return list(merged.values())
                    had_live = bool(live_sources_2)
                    had_regulatory = bool(regulatory_sources_2)
                    had_case_law = bool(case_law_sources_2)
                    live_sources = merge_sources(live_sources, live_sources_2)
                    regulatory_sources = merge_sources(regulatory_sources, regulatory_sources_2)
                    case_law_sources = merge_sources(case_law_sources, case_law_sources_2)
                    live_issue = None if had_live else (live_issue_2 or live_issue)
                    regulatory_issue = None if had_regulatory else (regulatory_issue_2 or regulatory_issue)
                    case_law_issue = None if had_case_law else (case_law_issue_2 or case_law_issue)
                    temporal_issue = temporal_issue_2 or temporal_issue
                    search_warnings = list(dict.fromkeys([*(search_warnings or []), *(warnings_2 or [])]))

        mark_stage("initial_retrieval")
        period_version_comparison = None
        comparison_end_date = period_end or effective_date
        if period_start and period_start < comparison_end_date:
            period_version_comparison = _compare_official_period_versions(
                live_sources, regulatory_sources, period_start, comparison_end_date,
            )
            # Keep every date-scoped version found at START, END or CURRENT.
            # A source found at only one facts-period endpoint may still protect
            # the agent for that part of the period; absence at the other endpoint
            # is not proof of repeal or non-applicability.
            for version_source in [*live_sources, *regulatory_sources]:
                version_source["period_endpoint_match"] = version_source.get("version_endpoint") in {
                    "START", "END", "CURRENT",
                }
            temporal_context["version_comparison"] = {
                key: value for key, value in period_version_comparison.items()
                if key != "matched_source_ids"
            }

        # CETAT search hits are metadata only. If the full-text route has not
        # been explicitly enabled and validated, never pass those hits to the model.
        if case_law_sources:
            if not settings.legifrance_cetat_fulltext_enabled:
                case_law_fulltext_issue = (
                    "Des décisions CETAT ont été repérées, mais leur consultation intégrale officielle "
                    "est désactivée ; les métadonnées ne peuvent pas fonder une analyse IA."
                )
            else:
                # Case-law consultation is optional retrieval, not a second
                # unrestricted network stage. Reserve generation and validation time.
                consultation_budget = max(
                    0.0, remaining_stage_budget(JURIS_PIPELINE_WORK_BUDGET_SECONDS)
                    - JURIS_AI_GENERATION_TIMEOUT_SECONDS - JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS,
                )
                consultation_results = await _bounded_case_law_consultations(
                    [item["source_id"]
                     for item in case_law_sources[:min(6, len(research_queries))]
                     if item.get("source_id")],
                    budget_seconds=min(8.0, consultation_budget),
                )
                for result in consultation_results:
                    if isinstance(result, BaseException):
                        logger.warning("Consultation intégrale CETAT indisponible (request_id=%s, error_type=%s).", request_id, type(result).__name__)
                        case_law_fulltext_issue = (
                            "Au moins une décision CETAT n'a pas pu être consultée en texte intégral ; "
                            "son résultat de recherche reste une métadonnée non probante."
                        )
                        continue
                    # A decision rendered after the facts may still interpret
                    # the law applicable to them. Keep it, but label its timing.
                    temporal_status = decision_temporal_status(
                        result.get("decision_date"), facts_reference_date
                    )
                    result["temporal_status"] = temporal_status
                    if temporal_status == "DECISION_POSTERIOR_TO_FACTS":
                        result["temporal_explanation"] = (
                            "Décision postérieure aux faits : elle peut éclairer l'interprétation du droit, "
                            "mais ne prouve pas à elle seule la règle applicable à la date des faits."
                        )
                    elif temporal_status == "DECISION_DATE_UNKNOWN":
                        result["temporal_explanation"] = (
                            "Date de décision non vérifiée : ne pas lui attribuer de portée temporelle certaine."
                        )
                    result["content_kind"] = "FULL_TEXT"
                    decision_text = str(result.get("text") or "")
                    if len(decision_text) <= 12000:
                        result["excerpt"] = decision_text
                        result["retrieval_scope"] = "FULL_TEXT"
                    else:
                        result["excerpt"] = _case_law_relevant_excerpt(
                            decision_text, contextual_question, research_axes or research_queries,
                        )
                        result["retrieval_scope"] = "RELEVANT_LITERAL_PASSAGE_FROM_VERIFIED_FULL_TEXT"
                    # Determine the jurisdictional scope from the verified
                    # decision itself, not the shortened display excerpt.
                    scope = classify_public_service_scope(
                        {**result, "excerpt": None}, target_versant=request.public_service,
                        agent_status=legal_context.get("agent_status"),
                        agent_working_time_status=legal_context.get("agent_working_time_status"),
                        allow_general_framework_claims=general_tpt_framework_question,
                    )
                    result["public_service_scope"] = scope["scope"]
                    result["scope_evidence"] = scope["evidence"]
                    result["analysis_eligible"] = scope["analysis_eligible"]
                    result["claim_eligible"] = scope.get("claim_eligible", scope["analysis_eligible"])
                    if not scope["analysis_eligible"] or (not public_review and not semantic_plan_active and not _source_relevant_for_target(research_queries, result, request.public_service)):
                        logger.info(
                            "Décision CETAT écartée du dossier IA : périmètre ou thème non confirmé (source=%s, scope=%s)",
                            result.get("source_id"), scope["scope"],
                        )
                        case_law_fulltext_issue = (
                            "Une décision CETAT consultée a été écartée car son lien avec la fonction publique territoriale ou le sujet posé n'est pas suffisamment établi."
                        )
                        continue
                    result["citation_integrity"] = {
                        "valid": bool(
                            result.get("source_id")
                            and result.get("source_status") == "OFFICIAL_FULL_TEXT_ID_MATCHED"
                            and result.get("full_text_retrieved") is True
                            and result.get("official_source") is True
                            and len(result.get("text") or "") >= 80
                        ),
                        "verification_scope": "PISTE_CETAT_CONSULT_ID_AND_FULL_TEXT_AND_DATE_AND_SCOPE",
                    }
                    if result["citation_integrity"]["valid"]:
                        case_law_full_text_sources.append(result)
                    else:
                        case_law_fulltext_issue = (
                            "Une décision CETAT consultée n'a pas satisfait tous les contrôles d'identifiant, de provenance et de texte intégral."
                        )
        mark_stage("case_law")
        local_sources: list[dict] = []
        local_issue = None
        explicitly_selected_local_sources = list(additional_local_sources or [])
        if (
            _should_search_local_employer_documents(
                request.public_service, request.employer, str(request.collectivity_id) if request.collectivity_id else None,
            )
        ):
            if conn is None:
                local_issue = "Les documents propres à l'employeur ne sont pas accessibles dans ce contexte."
            else:
                try:
                    local_sources = []
                    # Keep the search strictly tenant-scoped, but execute it for
                    # each deterministic legal sub-question. Sequential calls
                    # intentionally reuse the same asyncpg connection.
                    local_hits_by_id: dict[str, dict] = {}
                    local_failed_queries = []
                    # Local policy often uses concise statutory topic labels rather
                    # than the wording of national or AI-generated questions.
                    # Keep at most five lookups; never broaden the tenant predicate.
                    local_queries = (
                        unique_research_queries([contextual_question, *research_axes, *research_queries])[:5]
                        if corpus_review else
                        unique_research_queries([*research_axes, *research_queries])[:5]
                        if settings.juris_corpus_crosscheck_enabled else research_queries
                    )
                    sequential_queries = local_queries
                    if (settings.juris_local_batch_search_enabled or corpus_review) and 1 < len(local_queries) <= 5:
                        batch_started = time.perf_counter()
                        try:
                            batch_hits = await search_local_document_hits(
                                conn, organization_id, request.employer, local_queries,
                                effective_date, limit=5,
                                collectivity_id=str(request.collectivity_id) if request.collectivity_id else None,
                            )
                        except Exception as exc:
                            logger.warning(
                                "JURIS_LOCAL_BATCH request_id=%s status=FALLBACK axes=%d error_type=%s elapsed_ms=%d",
                                request_id, len(local_queries), type(exc).__name__,
                                round((time.perf_counter() - batch_started) * 1000),
                            )
                        else:
                            for hit in batch_hits:
                                key = str(hit.get("source_id") or "")
                                existing = local_hits_by_id.get(key)
                                if key and (existing is None or float(hit.get("relevance") or 0)
                                            > float(existing.get("relevance") or 0)):
                                    local_hits_by_id[key] = dict(hit)
                            sequential_queries = []
                            logger.warning(
                                "JURIS_LOCAL_BATCH request_id=%s status=COMPLETE axes=%d hits=%d elapsed_ms=%d",
                                request_id, len(local_queries), len(batch_hits),
                                round((time.perf_counter() - batch_started) * 1000),
                            )
                    for local_query in sequential_queries:
                        try:
                            query_hits = await search_local_documents(
                                conn, organization_id, request.employer,
                                local_query[:500], effective_date, limit=5,
                                collectivity_id=str(request.collectivity_id) if request.collectivity_id else None,
                            )
                        except Exception as exc:
                            logger.warning(
                                "Échec de la recherche locale pour un axe juridique (request_id=%s, query_length=%s, error_type=%s).",
                                request_id, len(local_query), type(exc).__name__,
                            )
                            local_failed_queries.append(local_query)
                            continue
                        for query_hit in query_hits:
                            source_key = str(query_hit.get("source_id") or "")
                            if not source_key:
                                continue
                            existing = local_hits_by_id.get(source_key)
                            if existing is None or float(query_hit.get("relevance") or 0) > float(existing.get("relevance") or 0):
                                local_hits_by_id[source_key] = dict(query_hit)
                    # Pending scans must not look like missing documents. Only
                    # report an aggregate count, never unscanned text or titles.
                    if not local_hits_by_id and not local_failed_queries:
                        diagnostic_budget = remaining_stage_budget(1.0)
                        if diagnostic_budget > 0.1:
                            try:
                                pending_count = await asyncio.wait_for(
                                    count_pending_local_documents(
                                        conn, organization_id,
                                        str(request.collectivity_id),
                                        local_queries,
                                    ),
                                    timeout=diagnostic_budget,
                                )
                                if pending_count:
                                    local_issue = (
                                        f"{pending_count} document(s) local(aux) correspondant "
                                        "à la recherche attendent un contrôle de sécurité. "
                                        "Leur contenu n'est pas utilisé pour une conclusion juridique."
                                    )
                            except Exception as exc:
                                logger.info(
                                    "Diagnostic documentaire local indisponible (request_id=%s, error_type=%s).",
                                    request_id, type(exc).__name__,
                                )
                    if local_failed_queries:
                        local_issue = (
                            "La recherche dans les documents locaux a échoué pour au moins une sous-question."
                        )
                    base_local_hits = sorted(
                        local_hits_by_id.values(),
                        key=lambda item: -float(item.get("relevance") or 0),
                    )[:15]
                    for local_date, local_endpoint in _local_document_reference_dates(
                        period_start, period_end, effective_date,
                    ):
                        for base_hit in base_local_hits:
                            hit = dict(base_hit)
                            original_id = str(hit.get("source_id") or "")
                            if not original_id:
                                continue
                            hit["source_id"] = f"{original_id}_V{local_date:%Y%m%d}"
                            hit["temporal_status"] = local_document_temporal_status(
                                hit.get("effective_from"), hit.get("effective_to"),
                                str(hit.get("validation_status") or "COLLECTED_UNVERIFIED"),
                                local_date,
                            )
                            hit["requested_effective_date"] = local_date.isoformat()
                            hit["version_endpoint"] = local_endpoint
                            hit["version_matches_facts_date"] = bool(
                                parsed_date and local_date == parsed_date
                            )
                            hit["version_role"] = (
                                "FACTS_DATE_VERSION"
                                if parsed_date and local_date == parsed_date
                                else "FACTS_PERIOD_START_VERSION"
                                if local_endpoint == "START"
                                else "FACTS_PERIOD_END_VERSION"
                                if local_endpoint == "END"
                                else "CURRENT_LAW_VERSION"
                            )
                            hit["title"] = (
                                f"{hit.get('title') or 'Document local'} — situation au {local_date.isoformat()}"
                            )
                            local_sources.append(hit)
                except Exception as exc:
                    logger.warning(
                        "Échec de la recherche dans le corpus local tenant-scoped (request_id=%s, error_type=%s).",
                        request_id, type(exc).__name__,
                    )
                    local_issue = "La recherche dans les documents de l'employeur n'a pas pu être exécutée."


        mark_stage("local_documents")
        personal_sources: list[dict] = []
        if conn is not None and personal_user_id:
            try:
                personal_hits_by_id: dict[str, dict] = {}
                rows = await search_personal_document_hits(conn, personal_user_id, research_queries)
                for row in rows:
                    key = str(row["id"])
                    candidate = dict(row)
                    existing = personal_hits_by_id.get(key)
                    if existing is None or float(candidate.get("relevance") or 0) > float(existing.get("relevance") or 0):
                        personal_hits_by_id[key] = candidate
                for hit in sorted(
                    personal_hits_by_id.values(),
                    key=lambda item: -float(item.get("relevance") or 0),
                )[:10]:
                    excerpt = re.sub(r"</?b>", "", str(hit.get("excerpt") or ""), flags=re.IGNORECASE)
                    if not excerpt.strip():
                        continue
                    personal_sources.append({
                        "source_type": "PERSONAL_DOCUMENT",
                        "source_id": str(hit["id"]),
                        "title": str(hit.get("title") or "Document personnel"),
                        "document_type": str(hit.get("document_type") or "PERSONAL_REFERENCE"),
                        "collectivity_scope": str(hit.get("collectivity_scope") or "UNCLASSIFIED"),
                        "validation_status": str(hit.get("validation_status") or "COLLECTED_UNVERIFIED"),
                        "extraction_status": str(hit.get("extraction_status") or "UNKNOWN"),
                        "effective_from": hit["effective_from"].isoformat() if hit.get("effective_from") else None,
                        "effective_to": hit["effective_to"].isoformat() if hit.get("effective_to") else None,
                        "excerpt": excerpt[:2500],
                        "content_kind": "EXCERPT",
                        "source_status": "USER_UPLOADED_PRIVATE_UNVERIFIED",
                        "temporal_status": "PERSONAL_DOCUMENT_VALIDITY_UNVERIFIED",
                        "reference_role": "PERSONAL_CONTEXT_ONLY",
                        "claim_eligible": False,
                        "official_source": False,
                        "transfer_status": (
                            "TRANSMITTED_FOR_THIS_REQUEST"
                            if allow_local_documents else "NOT_TRANSMITTED"
                        ),
                        "legal_assurance": {
                            "authority_label": "Document personnel non vérifié",
                            "usable_for_conclusion": False,
                            "usable_for_interpretation": False,
                            "reference_role": "PERSONAL_CONTEXT_ONLY",
                        },
                    })
            except Exception as exc:
                logger.warning(
                    "Échec de la recherche dans le corpus documentaire personnel (request_id=%s, error_type=%s).",
                    request_id, type(exc).__name__,
                )

        mark_stage("personal_documents")
        documentary_leads = list(rule_leads)
        permanent_sources: list[dict] = []
        permanent_issue = None
        if conn is not None:
            try:
                stored = select_multi_source_chunks(
                    stored_by_query, limit=30 if public_review else LEGAL_CORPUS_INTERLEAVED_LIMIT,
                    **({"passage_points": lambda item: _indexed_passage_points(item, research_axes, request.public_service)}
                       if evidence_continuity and research_axes else {}),
                    **({"optimize_variants": True} if evidence_continuity and research_axes
                       and settings.juris_corpus_marginal_passage_enabled else {}),
                )
                indexed_hits = [item for batch in stored_by_query for item in batch]
                _log_documentary_stage(request_id, "neon_retrieved", indexed_hits)
                exact_identifiers = {lead[3] for lead in documentary_leads}
                selected_versions = {item.get("version_id") for item in stored}
                for item in indexed_hits:
                    if (
                        item.get("source_version_id") in exact_identifiers
                        and item.get("version_id") not in selected_versions
                        and is_verified_stored_normative_version(item)
                        and not _is_private_test_source(item)
                    ):
                        stored.append(item)
                        selected_versions.add(item.get("version_id"))
                _log_documentary_stage(request_id, "neon_interleaved", stored)
                if stored_search_failed:
                    permanent_issue = (
                        "La recherche dans le corpus juridique permanent a échoué "
                        "pour au moins un axe ; les résultats disponibles sont partiels."
                    )
                for item in stored:
                    source_document_kind = item.get("document_kind")
                    source_decision_date = item.get("signature_date")
                    # Imported administrative decisions are searched in the
                    # permanent corpus through today. Reclassify their date
                    # against the facts period so later judgments remain
                    # available but are explicitly marked as interpretative.
                    source_temporal_status, source_temporal_explanation = (
                        _permanent_source_temporal_metadata(item, facts_reference_date)
                    )
                    official_source_id = item.get("source_id")
                    version_id = item.get("version_id")
                    permanent_sources.append({
                        "source_type": item.get("source_type"),
                        "source_id": corpus_version_citation_id(official_source_id, version_id),
                        "official_source_id": official_source_id,
                        "source_version_id": item.get("source_version_id"),
                        "version_id": str(version_id) if version_id is not None else None,
                        "version_key": item.get("version_key"),
                        "text_sha256": item.get("text_sha256"),
                        "title": item.get("title"), "official_number": item.get("official_number"),
                        "article": _source_metadata(item).get("article"),
                        "case_number": item.get("official_number"),
                        "document_kind": source_document_kind, "jurisdiction": item.get("jurisdiction"),
                        "raw_metadata": item.get("raw_metadata") or {},
                        "jurisprudential_publication_code": _source_metadata(item).get("publication_code"),
                        "signature_date": source_decision_date, "decision_date": source_decision_date,
                        "publication_date": item.get("publication_date"),
                        "valid_from": item.get("valid_from"), "valid_to": item.get("valid_to"),
                        "requested_effective_date": item.get("requested_date"),
                        "temporal_status": source_temporal_status,
                        "temporal_explanation": source_temporal_explanation,
                        "source_status": item.get("source_status"),
                        "source_key": item.get("source_key"),
                        "source_registry_status": item.get("source_registry_status"),
                        "source_license_name": item.get("source_license_name"),
                        "source_full_text_ingestion_allowed": item.get("source_full_text_ingestion_allowed"),
                        "version_status": item.get("version_status"),
                        "content_kind": item.get("content_kind"), "excerpt": item.get("excerpt"),
                        # Preserve selected PDF page citations in the API evidence.
                        "page_start": item.get("page_start"), "page_end": item.get("page_end"),
                        "page_numbers": item.get("page_numbers"),
                        "retrieval_scope": item.get("retrieval_scope"),
                        "text": item.get("excerpt") or "", "full_text": item.get("full_text") or "",
                        "official_url": item.get("official_url"),
                        "official_source": item.get("official_source"),
                        "citation_integrity": item.get("citation_integrity"),
                        # Current CGFP snapshot articles are usable for general questions
                        # when no repeal is explicitly recorded; never infer historical effect.
                        "general_info_eligible": parsed_date is None,
                        "reference_role": (
                            "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
                            if item.get("source_type") == "CGFP_SNAPSHOT" and parsed_date is None
                            else item.get("reference_role")
                        ),
                    })
            except Exception as exc:
                logger.warning(
                    "Échec de la recherche dans le corpus juridique national (request_id=%s, error_type=%s).",
                    request_id, type(exc).__name__,
                )
                permanent_issue = "Le corpus juridique permanent n'a pas pu être interrogé."
        else:
            permanent_issue = "Le corpus juridique permanent n'est pas connecté à cette analyse."

        mark_stage("corpus_merge")
        # If the live CGFP article endpoint is unavailable, the indexed official
        # CGFP snapshot may support a bounded explanation for general questions.
        # It is never represented as a live Légifrance verification and is not
        # used to reconstruct the version applicable to historical facts.
        cgfp_snapshot_fallback = should_use_cgfp_snapshot_fallback(
            live_issue, found, research_queries,
            target_versant=request.public_service,
            # A successfully retrieved regulatory LODA source means the live
            # legal search is available; keep the CGFP snapshot as discovery,
            # not as an additional evidence source in this case.
            live_sources=live_sources if not regulatory_sources else None,
        )

        sources: list[dict] = []
        _log_documentary_stage(request_id, "piste_retrieved", [*live_sources, *regulatory_sources])
        # Official API articles have priority, and are included only after a successful
        # search -> getArticle round-trip with matching LEGIARTI identifier and text.
        for item in live_sources:
            if item.get("requested_effective_date"):
                item["title"] = (
                    f"{item.get('title') or 'Article du CGFP'} — version consultée au "
                    f"{item['requested_effective_date']}"
                )
            scope_check = classify_public_service_scope(
                item, target_versant=request.public_service,
                agent_status=legal_context.get("agent_status"),
                        agent_working_time_status=legal_context.get("agent_working_time_status"),
                allow_general_framework_claims=general_tpt_framework_question,
                disciplinary_scope_enabled=disciplinary_scope_enabled,
                disciplinary_subject_functionary=disciplinary_subject_functionary,
            )
            item["public_service_scope"] = scope_check["scope"]
            item["scope_evidence"] = scope_check["evidence"]
            item["analysis_eligible"] = scope_check["analysis_eligible"]
            item["claim_eligible"] = scope_check.get("claim_eligible", scope_check["analysis_eligible"])
            sources.append({**item, "source_status": "OFFICIAL_API_RESPONSE",
                "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
                "version_matches_facts_date": bool(
                    parsed_date and item.get("requested_effective_date") == parsed_date.isoformat()
                ),
                "version_role": (
                    "FACTS_DATE_VERSION"
                    if parsed_date and item.get("requested_effective_date") == parsed_date.isoformat()
                    else "FACTS_PERIOD_START_VERSION"
                    if item.get("version_endpoint") == "START"
                    else "FACTS_PERIOD_END_VERSION"
                    if item.get("version_endpoint") == "END"
                    else "CURRENT_LAW_VERSION"
                ),
                "page_start": None, "page_end": None, "content_kind": "FULL_TEXT",
                "general_info_eligible": parsed_date is None,
                "citation_integrity": {
                    "valid": _live_code_citation_is_valid(item),
                    "verification_scope": "PISTE_CODE_DATE_ID_AND_FULL_TEXT",
                }})

        for item in regulatory_sources:
            if item.get("requested_effective_date"):
                item["title"] = (
                    f"{item.get('title') or 'Texte réglementaire'} — version consultée au "
                    f"{item['requested_effective_date']}"
                )
            full_text = item.get("full_text") or ""
            scope_check = classify_public_service_scope(
                item, target_versant=request.public_service,
                agent_status=legal_context.get("agent_status"),
                        agent_working_time_status=legal_context.get("agent_working_time_status"),
                allow_general_framework_claims=general_tpt_framework_question,
                disciplinary_scope_enabled=disciplinary_scope_enabled,
                disciplinary_subject_functionary=disciplinary_subject_functionary,
            )
            item["public_service_scope"] = scope_check["scope"]
            item["scope_evidence"] = scope_check["evidence"]
            item["analysis_eligible"] = scope_check["analysis_eligible"]
            item["claim_eligible"] = scope_check.get("claim_eligible", scope_check["analysis_eligible"])
            sources.append({
                **item,
                "excerpt": item.get("excerpt") or full_text[:1800],
                "text": full_text,
                "content_kind": "FULL_TEXT",
                "temporal_status": "VERSION_RETRIEVED_AT_REQUESTED_DATE",
                "version_matches_facts_date": bool(
                    parsed_date and item.get("requested_effective_date") == parsed_date.isoformat()
                ),
                "version_role": (
                    "FACTS_DATE_VERSION"
                    if parsed_date and item.get("requested_effective_date") == parsed_date.isoformat()
                    else "FACTS_PERIOD_START_VERSION"
                    if item.get("version_endpoint") == "START"
                    else "FACTS_PERIOD_END_VERSION"
                    if item.get("version_endpoint") == "END"
                    else "CURRENT_LAW_VERSION"
                ),
                "general_info_eligible": parsed_date is None,
                "citation_integrity": {
                    "valid": bool(item.get("source_id") and len(full_text) >= 80),
                    "verification_scope": "PISTE_LODA_DATE_CONSULT_ID_AND_FULL_TEXT",
                },
            })

        for item in permanent_sources:
            # Founder-only import checks may retrieve private corpus records.
            # Juris never includes those records in provider or response data.
            if _is_private_test_source(item):
                continue
            response_source = {**item, "source_url": item.get("official_url")}
            # Apply the same French public-service perimeter as live sources.
            scope_check = _classify_permanent_source_scope(
                response_source, request.public_service,
                agent_status=legal_context.get("agent_status"),
                agent_working_time_status=legal_context.get("agent_working_time_status"),
                allow_general_framework_claims=general_tpt_framework_question,
                disciplinary_scope_enabled=disciplinary_scope_enabled,
                disciplinary_subject_functionary=disciplinary_subject_functionary,
            )
            response_source["public_service_scope"] = scope_check["scope"]
            response_source["scope_evidence"] = scope_check["evidence"]
            response_source["analysis_eligible"] = scope_check["analysis_eligible"]
            response_source["claim_eligible"] = scope_check.get("claim_eligible", scope_check["analysis_eligible"])
            response_source["general_info_eligible"] = (
                parsed_date is None
                and response_source.get("version_status") not in {"REPEALED", "NOT_IN_FORCE"}
            )
            if response_source.get("source_type") in {"SERVICE_PUBLIC_PART", "INSTITUTIONAL_GUIDANCE"}:
                response_source["claim_eligible"] = False
                response_source["reference_role"] = "NON_NORMATIVE_CONTEXT_ONLY"
            if response_source.get("source_type") == "CGFP_SNAPSHOT":
                response_source["reference_role"] = "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
                response_source["snapshot_modified_at"] = (
                    _source_metadata(response_source).get("snapshot_modified_at")
                    or _source_metadata(response_source).get("generated_at")
                )
                response_source["snapshot_verification_status"] = (
                    _source_metadata(response_source).get("verification_status")
                )
            sources.append(response_source)

        # Explicitly attached but not yet human-verified documents may inform the factual
        # narrative only. They are never admitted as evidence for legal conclusions.
        selected_fact_context = [
            {
                **source,
                "source_type": "LOCAL_COLLECTIVITY_DOCUMENT",
                "claim_eligible": False,
                "reference_role": "FACTUAL_CONTEXT_ONLY",
                "transfer_status": "TRANSMITTED_FOR_THIS_REQUEST",
            }
            for source in explicitly_selected_local_sources
            if source.get("temporal_status") != "VERIFIED_APPLICABLE"
        ]
        if selected_fact_context:
            notice = (
                "Les documents de séance non validés humainement ou dont la période d'effet "
                "n'est pas établie ont été transmis uniquement comme contexte factuel ; "
                "ils ne peuvent pas fonder une conclusion juridique."
            )
            local_issue = f"{local_issue} {notice}" if local_issue else notice
        local_sources.extend(
            source for source in explicitly_selected_local_sources
            if source.get("temporal_status") == "VERIFIED_APPLICABLE"
        )
        personal_sources.extend(selected_fact_context)
        sources.extend(local_sources)
        sources.extend(personal_sources)

        if found and cgfp_snapshot_fallback and parsed_date is None:
            for hit in found["results"]:
                article = get_cgfp_article(hit["article"])
                article_text = str((article or {}).get("text") or "")
                article_ref = re.sub(r"\s+", "", str(hit["article"])).upper()
                candidate = {
                    **hit,
                    "source_type": "CGFP_SNAPSHOT",
                    "title": f"Code général de la fonction publique — article {article_ref}",
                    "text": article_text,
                }
                # Relevance must be checked against the actual article text,
                # not only the short discovery-index excerpt.
                if not public_review and not semantic_plan_active and not _source_relevant_for_target(
                    research_queries, candidate, request.public_service,
                ):
                    continue
                citation = {"source_id": hit["source_id"], "article": hit["article"],
                    "page_start": hit["page_start"], "page_end": hit["page_end"], "excerpt": hit["excerpt"]}
                integrity = validate_snapshot_citation(citation, article or {})
                if integrity["valid"] and _cgfp_article_fpt_eligible(hit["article"], request.public_service):
                    article_text = str((article or {}).get("text") or "")
                    article_ref = re.sub(r"\s+", "", str(hit["article"])).upper()
                    snapshot_title = f"Code général de la fonction publique — article {article_ref}"
                    snapshot_scope = classify_public_service_scope({
                        "source_type": "CGFP_SNAPSHOT",
                        "title": snapshot_title,
                        "article": article_ref,
                        "text": article_text,
                        "document_kind": "CODE",
                    }, target_versant=request.public_service,
                       disciplinary_scope_enabled=disciplinary_scope_enabled,
                       disciplinary_subject_functionary=disciplinary_subject_functionary)
                    sources.append({
                        "source_type": "CGFP_SNAPSHOT",
                        "source_id": f"{hit['source_id']}:{article_ref}",
                        "snapshot_document_id": hit["source_id"],
                        "title": snapshot_title,
                        "article": article_ref,
                        "page_start": hit["page_start"], "page_end": hit["page_end"],
                        "excerpt": article_text[:12000],
                        "text": article_text,
                        "content_kind": "SNAPSHOT_EXCERPT",
                        "snapshot_modified_at": found["source"]["snapshot_modified_at"],
                        "requested_effective_date": found["source"]["snapshot_modified_at"],
                        "source_status": found["source"]["verification_status"],
                        "public_service_scope": snapshot_scope["scope"],
                        "scope_evidence": snapshot_scope["evidence"],
                        "analysis_eligible": snapshot_scope["analysis_eligible"],
                        "claim_eligible": snapshot_scope.get(
                            "claim_eligible", snapshot_scope["analysis_eligible"]
                        ),
                        "research_axis_relevant": True,
                        "reference_role": "CGFP_SNAPSHOT_FALLBACK_EVIDENCE",
                        "general_info_eligible": parsed_date is None,
                        "temporal_status": "SNAPSHOT_ONLY_NOT_TEMPORALLY_VERIFIED",
                        "citation_integrity": integrity,
                        "document": found["source"]["source_file"],
                    })

        for decision in case_law_sources:
            # A CETAT search hit is metadata only; it is never passed as legal evidence to AI.
            sources.append({
                **decision,
                "page_start": None,
                "page_end": None,
                "content_kind": "METADATA",
                "citation_integrity": {
                    "valid": False,
                    "verification_scope": "OFFICIAL_SEARCH_RESULT_ID_ONLY_NOT_FULL_TEXT",
                },
            })

        for decision in case_law_full_text_sources:
            # CETAT full text already passed scope and integrity checks at consultation.
            sources.append({**decision, "page_start": None, "page_end": None})

        mark_stage("source_preparation")
        if settings.juris_source_dedup_enabled:
            sources_before_dedup = len(sources)
            sources[:] = dedupe_versioned_sources(sources)
            if len(sources) != sources_before_dedup:
                logger.warning("JURIS_SOURCE_DEDUP request_id=%s removed=%d",
                               request_id, sources_before_dedup - len(sources))
        single_early_rerank = False
        if settings.juris_cross_encoder_early_enabled and should_run_cross_encoder(
            globally_enabled=settings.legal_cross_encoder_enabled,
            founder_entitled=founder_cross_encoder_access,
            open_to_all_users=settings.legal_cross_encoder_all_users,
        ):
            early_candidates = sources
            early_budget = optional_ai_budget(JURIS_CROSS_ENCODER_TIMEOUT_SECONDS)
            bounded_trial = settings.juris_explicit_coverage_enabled and request.public_service == "FPT"
            if bounded_trial:
                early_candidates = _early_public_rerank_candidates(
                    sources, contextual_question, research_axes or research_queries,
                    settings.legal_cross_encoder_top_k,
                )
                single_early_rerank = len(early_candidates) >= 2 and early_budget > 0
                logger.warning(
                    "JURIS_CROSS_ENCODER_EARLY_PLAN request_id=%s candidates=%d budget_ms=%d single_pass=%s",
                    request_id, len(early_candidates), round(early_budget * 1000), single_early_rerank,
                )
            if not bounded_trial or single_early_rerank:
                with measure_stage("cross_encoder_early"):
                    await _early_cross_encoder_scoring(
                        early_candidates, question=contextual_question,
                        budget_seconds=early_budget,
                        request_id=request_id,
                    )
        # First establish a deterministic, source-family-aware relevance baseline.
        # The semantic evaluator may refine relevance, but never legal admissibility,
        # citation integrity, temporal applicability or public-service scope.
        for source in sources:
            source_type = source.get("source_type")
            topic_evidence = SourceTopicEvidence(source)
            source_queries = (
                regulatory_queries if source_type == "LEGIFRANCE_LODA"
                else code_research_queries if source_type == "LEGIFRANCE_API"
                else research_queries
            )
            if not fallback_axes and not semantic_plan_active:
                # Use the resolved user wording for validated short follow-ups.
                # Model-generated query expansions remain discovery hints.
                source["research_axis_relevant"] = (
                    is_topic_relevant_source(
                        contextual_question, source, target_versant=request.public_service, topic_evidence=topic_evidence,
                    )
                    and is_ihts_relevant_source(
                        contextual_question, source, target_versant=request.public_service,
                    )
                )
            else:
                source["research_axis_relevant"] = _source_relevant_for_target(
                    source_queries, source, request.public_service, topic_evidence=topic_evidence,
                )

            # Reuse the same source classification to bind each mandatory axis.
            if research_axes:
                source["research_axis_matches"] = [
                    axis for axis in research_axes
                    if _source_relevant_for_target(
                        [axis], source, request.public_service, topic_evidence=topic_evidence,
                    )
                ]
            if indemnity_definition_axes and source.get("public_service_scope") == "FPT_REFERENCE":
                # A State reference alone cannot cover the separately requested
                # territorial basis, even if it mentions the public service.
                regional_axis = indemnity_definition_axes[-1]
                source["research_axis_matches"] = [
                    axis for axis in source.get("research_axis_matches", []) if axis != regional_axis
                ]
            if (request_grounded or evidence_continuity or targeted) and research_axes:
                passage = source.get("analysis_excerpt") or source.get("excerpt") or ""
                source["research_axis_evidence_matches"] = [
                    point for point in source["research_axis_matches"]
                    if _passage_supports_research_point(point, passage)
                ]
            # Cross-encoder protection lifts only the lexical topic exclusion. The
            # temporal, scope, citation and privacy gates below remain authoritative,
            # and per-claim quote and entailment checks still decide what is asserted.
            if source.get("cross_encoder_guard_protected") is True:
                source["research_axis_relevant"] = True
                # Never infer coverage of an axis from a reranking score alone.

        if partial_sources is not None:
            _save_public_documentary_sources(partial_sources, sources, request.question)

        mark_stage("deterministic_relevance")
        exact_documentary = _exact_documentary_sources(
            sources, documentary_leads, contextual_question, request.public_service, parsed_date or effective_date,
        )
        exact_ids = frozenset(exact_documentary)
        if exact_documentary:
            sources = [exact_documentary.get(source.get("source_id"), source) for source in sources]
            _log_documentary_stage(request_id, "exact_admitted", list(exact_documentary.values()))
        # Activate semantic relevance triage after deterministic topic/versant
        # checks. It can restore a semantically relevant source or reject a
        # lexically misleading hit; downstream legal, temporal, citation and
        # claim-eligibility gates remain authoritative. Local documents are never
        # sent to the external evaluator by this pass.
        # Run semantic recovery only when deterministic sources leave a gap.
        statutory_sources = [
            source for source in sources
            if source.get("source_type") in {"LEGIFRANCE_API", "LEGIFRANCE_LEGI", "LEGIFRANCE_LODA"}
            and source.get("analysis_eligible") is True
            and source.get("claim_eligible", True) is not False
            and source.get("research_axis_relevant") is True
            and _citation_is_valid(source)
            and (
                source.get("applicability_verified_for_date") is True
                or is_verified_stored_normative_version(source)
            )
            and _ai_source_temporally_eligible(source)
        ]
        passage_backed_recovery = settings.juris_explicit_coverage_enabled and (
            request_grounded or evidence_continuity
        )
        covered_axes = _statutory_discovery_coverage(
            statutory_sources, passage_backed=passage_backed_recovery,
        )
        recovery_axes = research_axes if passage_backed_recovery and research_axes else deterministic_axes
        groq_relevance_scope = (
            groq_public_request and not personal_sources
            and _groq_only_local_documentary_cards(local_sources)
            and _groq_public_employer_context(
                conversation_employer, contextual_question,
                {**legal_context, "relevance_axes": research_axes or research_queries},
            ) is not None
        )
        semantic_budget = (
            optional_ai_budget(JURIS_SEMANTIC_RELEVANCE_TIMEOUT_SECONDS)
            if (not gemini_primary_in_cooldown() or groq_optional_available(
                contextual_question, public_request=groq_relevance_scope,
                standard_request=groq_standard_scope,
            ))
            and (semantic_plan_active or not statutory_sources or not set(recovery_axes).issubset(covered_axes))
            else 0.0
        )
        if passage_backed_recovery:
            logger.warning(
                "JURIS_SEMANTIC_RECOVERY_GATE request_id=%s requested=%d documented=%d budget_ms=%d",
                request_id, len(set(recovery_axes)), len(set(recovery_axes) & covered_axes),
                round(semantic_budget * 1000),
            )
        await apply_semantic_source_relevance(
            question=contextual_question,
            research_axes=research_axes or research_queries,
            sources=sources,
            target_versant=request.public_service,
            allow_local_documents=False,
            usage_events=ai_usage_events,
            remaining_budget=semantic_budget,
            exact_ids=exact_ids,
            **({"groq_public_request": True} if groq_relevance_scope else {}),
            **({"groq_standard_request": True} if groq_standard_scope else {}),
            **({"semantic_priority": True} if semantic_plan_active else {}),
        )

        mark_stage("semantic_relevance")
        if settings.juris_institutional_scope_observation_enabled:
            # Observation only: do not modify source records, rankings or eligibility.
            # Only public, authenticated normative references; never text in telemetry.
            observed = [
                source for source in sources
                if _is_public_documentary_source(source) and _citation_is_valid(source)
                and source.get("source_type") in {"LEGIFRANCE_API", "LEGIFRANCE_LODA", "LEGIFRANCE_LEGI"}
                and institutional_scope_candidate(current_question, " ".join(
                    str(source.get(key) or "") for key in ("title", "excerpt", "text")
                ))
            ]
            _log_documentary_stage(request_id, "institutional_scope_observation", observed)
        # A direct request for the text/content of a numbered CGFP article is an
        # exact-reference lookup. If that article was not independently retrieved,
        # do not let lexical CGFP hits, unrelated decrees or CETAT metadata create
        # a misleading partially-verified answer.
        missing_article = missing_direct_article_reference(request.question, sources)
        if missing_article:
            if settings.juris_structured_documentary_fallback_enabled:
                exact_leads = _temporal_documentary_cards(
                    exact_temporal_cgfp_candidates(request.question, sources, missing_article),
                    research_axes, limit=1,
                )
                if exact_leads:
                    return AskResponse(
                        request_id=request_id,
                        verification_status="NON_VERIFIE",
                        diagnostic_reason="EXACT_ARTICLE_TEMPORAL_DOCUMENTARY_ONLY",
                        answer=(
                            f"Un passage officiel de l'article {missing_article} du CGFP a été retrouvé. "
                            "Sa version applicable à la date recherchée n'est pas confirmée.\n\n"
                            + render_documentary_evidence(exact_leads[0])
                            + "\n\nCe passage est fourni pour consultation documentaire ; "
                            "aucune conclusion juridique ni reproduction intégrale de l'article n'est garantie."
                        ),
                        sources=exact_leads,
                        missing_information=[
                            f"Confirmer sur Légifrance la version de l'article {missing_article} applicable à la date recherchée."
                        ],
                        ai_usage_events=ai_usage_events,
                    )
            return AskResponse(
                request_id=request_id,
                verification_status="NON_VERIFIE",
                diagnostic_reason="MISSING_EXACT_ARTICLE",
                answer=(
                    (
                        f"La recherche officielle n'a pas abouti : {live_issue} "
                        if live_issue else
                        f"Je n'ai pas retrouvé de source officielle vérifiable correspondant exactement "
                        f"à l'article {missing_article} du Code général de la fonction publique. "
                    )
                    + "Je ne peux donc ni en reproduire le contenu ni en déduire des conséquences juridiques. "
                    "Aucune conclusion juridique n'est formulée. Les résultats documentaires sans correspondance exacte sont écartés pour éviter toute confusion."
                ),
                sources=[],
                missing_information=[
                    (
                        f"Recherche officielle indisponible : la référence {missing_article} n'a pas pu être vérifiée."
                        if live_issue else
                        f"Référence exacte {missing_article} non retrouvée dans les sources CGFP vérifiées."
                    ),
                    *([live_issue] if live_issue else []),
                    "Vérifier la référence ou transmettre le lien officiel Légifrance de l'article recherché.",
                ],
            )

        # Classification is computed before the model call so the prompt receives
        # the legal-source family and the limitations attached to each document.
        sources = assess_source_set(sources)["sources"]
        mark_stage("source_assessment")
        # Record why official candidates are excluded before the display filter
        # removes them. Logs contain IDs and reason codes only, never source text.
        _log_documentary_stage(request_id, "retrieved", sources)
        _log_source_exclusions(sources, "pre_display_filter", request_id)
        if disciplinary_scope_enabled:
            logged = 0
            for source in sources:
                if _is_private_test_source(source) or source.get("source_type") not in {
                    "LEGIFRANCE_API", "LEGIFRANCE_LEGI", "LEGIFRANCE_LODA",
                }:
                    continue
                official_id = source.get("source_version_id") or source.get("source_id")
                reason = _verified_source_exclusion_reason(source)
                if reason and isinstance(official_id, str) and re.fullmatch(r"(?:LEGIARTI|LEGITEXT)\d{12}", official_id):
                    logger.warning("JURIS_NORMATIVE_FILTER request_id=%s id=%s reason=%s",
                                   request_id, official_id, reason)
                    logged += 1
                    if logged >= 20:
                        break
        documentary_pool = _verified_documentary_candidates(sources, request_id=request_id)
        _log_documentary_stage(request_id, "documentary_pool", documentary_pool)
        # Approved municipal documents remain in their tenant-scoped, non-provider
        # documentary lane. A literal passage may override a topic veto, not a
        # legal, temporal, integrity or transfer restriction.
        if corpus_review:
            sources = _restore_local_review_candidates(sources, research_axes or [contextual_question])
            logger.warning("JURIS_CORPUS_REVIEW_LOCAL request_id=%s restored=%d", request_id,
                           sum(source.get("local_review_candidate") is True for source in sources))
        # Retain the original public documentary fallback, independent of the experiment.
        baseline_sources = filter_irrelevant_sources_for_display(sources)
        if public_review:
            candidates = (_corpus_review_candidates(sources) if corpus_review
                          else _public_relevance_trial_candidates(sources))
            # Reserve slots for both retained and topic-rejected candidates.
            candidates = _public_relevance_trial_shortlist(
                candidates, question=contextual_question, research_axes=research_queries,
                limit=settings.legal_cross_encoder_top_k,
            )
            ranked = candidates
            if public_relevance_trial or should_run_cross_encoder(
                globally_enabled=settings.legal_cross_encoder_enabled,
                founder_entitled=founder_cross_encoder_access,
                open_to_all_users=settings.legal_cross_encoder_all_users,
            ):
                ranked = await _bounded_cross_encoder_rerank(
                    candidates, question=contextual_question,
                    budget_seconds=optional_ai_budget(JURIS_CROSS_ENCODER_TIMEOUT_SECONDS),
                    request_id=request_id,
                )
            # No additional model access when a user is not entitled. If local
            # reranking is unavailable, reopen only literal passage matches.
            review_ranked = (ranked if ranked is not candidates else [
                source for source in candidates
                if _review_passage_matches(source, research_axes or [contextual_question])
            ] if corpus_review else [])
            if review_ranked:
                trial_order = {str(source.get("source_id")): index for index, source in enumerate(ranked)}
                sources = _reopen_ranked_public_candidates(sources, review_ranked)
                logger.warning(
                    "JURIS_PUBLIC_RELEVANCE_TRIAL request_id=%s ranked=%d reopened=%d",
                    request_id, len(review_ranked),
                    sum(source.get("relevance_trial_candidate") is True for source in sources),
                )
            else:
                logger.warning("JURIS_PUBLIC_RELEVANCE_TRIAL request_id=%s status=FALLBACK", request_id)
        # Keep normal topic rejection for all other documents and all other accounts.
        sources = filter_irrelevant_sources_for_display(sources)
        if partial_sources is not None:
            _save_public_documentary_sources(partial_sources, [*documentary_pool, *baseline_sources], request.question)
        permanent_source_ids = {s.get("source_id") for s in permanent_sources if s.get("source_id")}
        usable_permanent = [
            s for s in sources if _is_usable_permanent_source(s, permanent_source_ids)
        ]
        usable_official = [
            s for s in sources
            if s.get("source_type") in {
                "LEGIFRANCE_API", "LEGIFRANCE_LODA", "LEGIFRANCE_CETAT_FULL_TEXT",
            }
            and s.get("content_kind") != "METADATA"
            and _citation_is_valid(s)
            and s.get("analysis_eligible") is True
            and s.get("claim_eligible", True) is not False
            and s.get("research_axis_relevant", True) is not False
        ]
        usable_local = [
            s for s in sources
            if allow_local_documents
            and s.get("source_type") in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}
            and s.get("content_kind") == "FULL_TEXT"
            and s.get("validation_status") in {"VERIFIED_APPLICABLE", "VERIFIED_HISTORICAL"}
            and s.get("temporal_status") == "VERIFIED_APPLICABLE"
            and s.get("analysis_eligible") is not False
            and s.get("claim_eligible") is not False
            and _citation_is_valid(s)
        ]
        usable_snapshot_fallback = [
            s for s in sources
            if s.get("source_type") == "CGFP_SNAPSHOT"
            and s.get("reference_role") == "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
            and s.get("general_info_eligible") is True
            and s.get("research_axis_relevant") is True
            and _citation_is_valid(s)
        ]
        # Without claim evidence, eligible guidance stays documentary context.
        usable_general_guidance = [
            s for s in sources if _is_usable_general_guidance_source(s)
        ]
        if (
            not usable_official and not usable_permanent and not usable_local
            and not usable_snapshot_fallback and not usable_general_guidance
        ):
            missing = ["Aucune disposition législative ou réglementaire exploitable n'a été récupérée.",
                "Recherche officielle Légifrance/PISTE et vérification des textes réglementaires complémentaires.",
                "Recherche de jurisprudence pertinente et vérification des sources locales applicables."]
            missing.extend(_temporal_reservation_messages(sources))
            if parsed_date is not None:
                missing.insert(0, f"Date des faits déclarée : {parsed_date.isoformat()}.")
            else:
                missing.insert(0, "La date exacte des faits n'a pas été fournie ; la recherche du droit actuel reste effectuée. La version applicable à une date passée sera vérifiée si cela devient déterminant.")
            if permanent_issue:
                missing.insert(0, permanent_issue)
            if cgfp_issue:
                missing.insert(0, cgfp_issue)
            if cgfp_partial_issue:
                missing.insert(0, cgfp_partial_issue)
            missing.extend(search_warnings)
            missing.insert(0, "Le snapshot CGFP seul, lorsqu'il existe, reste un repère documentaire et ne peut pas justifier une analyse IA contextualisée.")
            if local_issue:
                missing.insert(0, local_issue)
            elif (
                _should_search_local_employer_documents(
                    request.public_service, request.employer, str(request.collectivity_id) if request.collectivity_id else None,
                )
                and (request.collectivity_id is not None or _question_mentions_saint_etienne(request.question))
                and not local_sources
            ):
                missing.insert(0, "Aucun document local correspondant n'a été trouvé pour cet employeur ; vérifier le code de collectivité et les pièces déposées.")
            if any(
                s.get("source_type") == "LOCAL_DOCUMENT"
                and (s.get("validation_status") != "VERIFIED_APPLICABLE"
                     or s.get("temporal_status") != "VERIFIED_APPLICABLE")
                for s in local_sources
            ):
                missing.insert(
                    0,
                    "Des documents locaux ont été retrouvés, mais leur validation humaine ou leur période d'effet ne permet pas de les utiliser pour une conclusion.",
                )
            if live_issue:
                missing.insert(0, live_issue)
            if regulatory_issue:
                missing.insert(0, regulatory_issue)
            if case_law_issue:
                missing.insert(0, case_law_issue)
            if case_law_fulltext_issue:
                missing.insert(0, case_law_fulltext_issue)
            if temporal_issue:
                missing.insert(0, temporal_issue)
            if (not found or not found.get("results")) and not cgfp_issue:
                missing.insert(0, "L'index CGFP a été interrogé mais aucun article pertinent n'a été retrouvé.")
            temporal_cards = _temporal_documentary_cards(sources, research_axes)
            if temporal_cards:
                _log_documentary_stage(request_id, "documentary_temporal_reserve", temporal_cards)
                lines = [
                    "La version applicable à la date recherchée n'a pas pu être confirmée. "
                    "Voici les passages officiels pertinents disponibles, sous réserve d'applicabilité :"
                ]
                for card in temporal_cards:
                    if settings.juris_structured_documentary_fallback_enabled:
                        lines.append(render_documentary_evidence(card))
                        continue
                    title = " ".join(str(card.get("title") or "Source juridique").split())[:250]
                    lines.append(f"• {title} : « {card['excerpt']} »"
                                 + (" (passage tronqué ; consulter le texte complet)" if card.get("excerpt_truncated") else ""))
                lines.append("Ces citations documentaires ne constituent pas une conclusion juridique sur votre situation.")
                return AskResponse(
                    request_id=request_id,
                    verification_status="NON_VERIFIE",
                    diagnostic_reason="NO_ADMISSIBLE_SOURCE",
                    answer="\n".join(lines) + defense_documentary_support + _approved_local_documentary_section(sources),
                    sources=_merge_approved_local_cards(temporal_cards, _approved_local_documentary_cards(sources)),
                    missing_information=missing,
                    clarification_question=None,
                )
            return AskResponse(
                request_id=request_id,
                verification_status="NON_VERIFIE",
                diagnostic_reason="NO_ADMISSIBLE_SOURCE",
                answer=(
                    "Les textes officiels récupérés ne permettent pas de répondre avec certitude sur ce point précis. Aucune conclusion juridique n'est formulée."
                    + defense_documentary_support + _approved_local_documentary_section(sources)
                ),
                sources=_merge_approved_local_cards(
                    _documentary_source_cards(sources, limit=len(sources)),
                    _approved_local_documentary_cards(sources),
                ),
                missing_information=missing,
                clarification_question=None,
            )

        missing = ["Vérifier l'existence d'une abrogation ou d'un remplacement explicite du texte retenu.",
            "Vérifier les dispositions réglementaires, décrets et textes spéciaux liés à la question.",
            "Rechercher et vérifier la jurisprudence pertinente si elle peut modifier l'analyse.",
            "Vérifier les actes locaux, délibérations et accords applicables à l'employeur concerné."]
        missing.extend(_temporal_reservation_messages(sources))
        if permanent_issue:
            missing.insert(0, permanent_issue)
        if cgfp_issue:
            missing.insert(0, cgfp_issue)
        if cgfp_partial_issue:
            missing.insert(0, cgfp_partial_issue)
        missing.extend(search_warnings)
        if local_issue:
            missing.insert(0, local_issue)
        elif (
            _should_search_local_employer_documents(
                request.public_service, request.employer, str(request.collectivity_id) if request.collectivity_id else None,
            )
            and (request.collectivity_id is not None or _question_mentions_saint_etienne(request.question))
            and not local_sources
        ):
            missing.insert(0, "Aucun document local correspondant n'a été trouvé pour cet employeur ; vérifier le code de collectivité et les pièces déposées.")
        if any(s.get("source_type") == "LOCAL_DOCUMENT" and s.get("temporal_status") != "VERIFIED_APPLICABLE"
               for s in local_sources):
            missing.insert(0, "Des documents locaux correspondent à la recherche mais leur validation humaine ou leur période d'effet ne permet pas de les utiliser pour une conclusion.")
        if any(s.get("content_kind") == "METADATA" for s in permanent_sources):
            missing.insert(0, "Certaines circulaires ou textes ne sont présents qu'au stade des métadonnées : ils ne sont pas utilisés pour produire une analyse IA.")
        if any(
            s.get("temporal_status") == "TEMPORAL_SCOPE_INCOMPLETE"
            and s.get("general_info_eligible") is not True
            for s in permanent_sources
        ):
            missing.insert(0, "Certaines sources ne permettent pas de vérifier une version applicable à la date demandée ; elles sont écartées des conclusions historiques.")
        if temporal_issue:
            missing.insert(0, temporal_issue)
        if live_issue:
            missing.insert(0, live_issue)
        if cgfp_snapshot_fallback:
            missing.insert(
                0,
                "Mode de secours CGFP activé : utilisation du PDF Légifrance local consolidé au 31 octobre 2026. "
                "Cette copie permet de consulter les articles et leur rédaction dans ce snapshot, "
                "mais ne confirme pas leur version applicable à la date des faits ni les modifications postérieures. "
                "Les décrets, textes complémentaires et la jurisprudence doivent toujours être vérifiés séparément.",
            )
        if regulatory_issue:
            missing.insert(0, regulatory_issue)
        if case_law_issue:
            missing.insert(0, case_law_issue)
        if case_law_fulltext_issue:
            missing.insert(0, case_law_fulltext_issue)
        if any(item.get("temporal_status") == "DECISION_POSTERIOR_TO_FACTS"
               for item in [*case_law_full_text_sources, *permanent_sources]):
            missing.insert(
                0,
                "Une décision postérieure aux faits a été conservée car elle peut éclairer l'interprétation du droit antérieur ; sa date et sa portée temporelle doivent être distinguées de la règle applicable au jour des faits.",
            )
        if case_law_sources and not case_law_full_text_sources:
            missing.insert(0, "Les résultats CETAT restent des métadonnées : aucun texte intégral de décision n'est utilisé pour l'analyse IA.")
        if not case_law_sources and not case_law_issue:
            missing.insert(0, "La recherche CETAT a été exécutée sans retrouver de décision pertinente pour cette requête.")
        if temporal_context["period_start"] or temporal_context["period_end"]:
            missing.insert(0, f"Période déclarée : du {temporal_context['period_start'] or 'début non précisé'} au {temporal_context['period_end'] or ('aujourd’hui' if temporal_context['ongoing'] else 'fin non précisée')}.")
        if temporal_context["ongoing"]:
            missing.insert(0, "Situation déclarée toujours en cours : les sources sont interrogées à la date actuelle. Si les règles ont changé pendant la période, une comparaison des versions successives reste nécessaire.")
            if not temporal_context["period_start"]:
                missing.insert(1, "Début de la situation non précisé : l'analyse porte sur les règles vérifiées à la date actuelle et ne permet pas de reconstituer toute l'histoire antérieure.")
        if period_version_comparison:
            missing.insert(0, (
                "Comparaison Légifrance aux deux bornes : "
                f"{period_version_comparison['changed_text_count']} rédaction(s) différente(s), "
                f"{period_version_comparison['same_text_count']} identique(s), "
                f"{period_version_comparison['start_only_search_count']} résultat(s) uniquement au début "
                f"et {period_version_comparison['end_only_search_count']} uniquement à la fin. "
                "Les résultats non retrouvés à une borne ne prouvent pas une abrogation. "
                "Cette comparaison ne reconstitue pas toutes les modifications intermédiaires ; "
                "les dates d'effet et éventuelles versions entre ces bornes restent à contrôler."
            ))
            missing.insert(1, (
                "La jurisprudence CETAT a été recherchée jusqu'à la date actuelle, y compris les décisions postérieures à la période des faits. "
                "Ces décisions peuvent éclairer l'interprétation du droit antérieur, mais ne prouvent pas à elles seules la règle applicable à chaque date de la période."
            ))

        ai_sources: list[dict] = []
        supporting_quotes: dict[str, str] = {}
        final_validated_claims: list[dict] = []
        reasoning_batch: list[tuple[dict, dict]] = []
        reasoning_supported_indices: list[int] = []
        reasoning_primary_count = 0
        ai_usage = None
        has_supported_condition = False
        deadline_exceeded = False
        diagnostic_reason = "NO_ADMISSIBLE_SOURCE"
        # Explicit founder-only public trial; never infer permission from a provider error.
        # Report exclusions individually without revealing any question or
        # private-document content. Do not broaden consent to case files.
        groq_public_context = _groq_public_employer_context(
            conversation_employer, contextual_question, legal_context,
        )
        groq_local_checks = {
            "collectivity_selection": _groq_public_local_selection(
                conversation_employer, contextual_question, request.collectivity_id,
            ),
            "document_selection": not request.local_document_ids,
            "transfer_consent": not request.confirm_local_document_ai_transfer,
            "local_document_permission": not allow_local_documents,
        }
        groq_scope_checks = {
            "enabled": settings.groq_public_benchmark_enabled,
            "founder": founder_cross_encoder_access,
            "fpt_public_scope": request.public_service == "FPT" and groq_public_context is not None,
            "general_information": question_intent == "GENERAL_INFORMATION" or fictional_public,
            "no_history": not history and not provider_history,
            "no_personal_period": not current_period_provided and not inherited_period_used,
            "not_followup": not is_followup,
            "no_local_documents": all(groq_local_checks.values()),
            # Private BIP and hash-bound local cards stay local. The provider
            # independently rejects any private or unapproved source in its payload.
            "no_private_payload": not additional_local_sources and not personal_sources
                                  and _groq_only_local_documentary_cards(local_sources),
            "standalone_question": _groq_same_standalone_question(current_question, contextual_question),
            "no_attachments": "PIÈCES JOINTES TRANSMISES" not in current_question.upper(),
        }
        # Do not rewrite ordinary employer/history to fit the legacy trial.
        temporal_context["groq_public_benchmark"] = all(groq_scope_checks.values()) and not groq_standard_scope
        if settings.juris_groq_standard_enabled:
            logger.warning("JURIS_GROQ_STANDARD_SCOPE request_id=%s eligible=%s", request_id, groq_standard_scope)
        if fictional_public:
            temporal_context["groq_fictional_case"] = temporal_context["groq_public_benchmark"]
        if settings.groq_public_benchmark_enabled:
            logger.warning("JURIS_GROQ_SCOPE request_id=%s eligible=%s exclusions=%s local_blockers=%s",
                           request_id, temporal_context["groq_public_benchmark"],
                           ",".join(key for key, passed in groq_scope_checks.items() if not passed) or "none",
                           ",".join(key for key, passed in groq_local_checks.items() if not passed) or "none")
        if not (usable_official or usable_permanent or usable_local or usable_snapshot_fallback):
            ai_answer = None
            missing.insert(
                0,
                "Les guides retrouvés apportent un contexte documentaire. Aucun texte applicable "
                "n’a pu être admis pour appuyer une conclusion juridique.",
            )
        else:
            # Provider catalog verification is advisory and must not monopolize
            # the request before inference even begins.
            try:
                provider_status = await asyncio.wait_for(
                    check_provider_availability(),
                    timeout=min(2.5, max(0.1, remaining_stage_budget(2.5))),
                )
            except (asyncio.TimeoutError, AIProviderUnavailable):
                provider_status = {"status": "UNAVAILABLE"}
            # The provider check is catalog-only: it confirms the configured model is
            # listed and generative, not that a live inference request will succeed.
            # A transient catalog transport failure is not proof that inference
            # is unavailable. Permit the existing bounded inference path only
            # for this uncertain status; explicit quota, auth, model and paid
            # plan refusals still block it.
            allow_public_rescue = (
                provider_status.get("status") in {"QUOTA_OR_RATE_LIMIT", "HTTP_ERROR"}
                and ((groq_standard_allowed(
                    contextual_question, None, temporal_context,
                    allow_local_documents=allow_local_documents, history=provider_history,
                ) and any(_groq_standard_source(source) for source in
                          [*usable_official, *usable_permanent, *usable_snapshot_fallback]))
                     or groq_public_benchmark_allowed(
                    contextual_question, [*usable_official, *usable_permanent, *usable_snapshot_fallback],
                    temporal_context, allow_local_documents=allow_local_documents,
                ))
            )
            if not _provider_catalog_allows_inference(provider_status, allow_public_rescue=allow_public_rescue):
                diagnostic_reason = "PROVIDER_PRECHECK_REFUSAL"
                ai_answer = None
                if provider_status.get("status") == "MODEL_DISABLED" and provider_status.get("reason") == "paid_plan_required":
                    missing.insert(
                        0,
                        "Le fournisseur IA configuré refuse actuellement l'accès au modèle (accès ou crédits non activés sur le compte). Aucune inférence n'a été envoyée ; la réponse reste documentaire. Vérifiez l'accès au fournisseur ou configurez un endpoint IA autorisé.",
                    )
                else:
                    status_label = str(provider_status.get("status") or "UNKNOWN")[:60]
                    missing.insert(
                        0,
                        f"Le fournisseur IA n'a pas confirmé la disponibilité du modèle (statut : {status_label}). Aucune inférence n'a été envoyée ; la réponse reste documentaire.",
                    )
            else:
                try:
                    # A dated CGFP snapshot may support a bounded fallback explanation
                    # when PISTE cannot return a relevant article. It is never promoted
                    # to proof of current or historical applicability.
                    context_guidance_sources = [
                        s for s in sources
                        if s.get("source_type") in {"SERVICE_PUBLIC_PART", "INSTITUTIONAL_GUIDANCE"}
                        and s.get("reference_role") == "NON_NORMATIVE_CONTEXT_ONLY"
                        and (s.get("legal_assurance") if isinstance(s.get("legal_assurance"), dict) else {}).get("usable_for_interpretation") is True
                        and s.get("content_kind") == "FULL_TEXT"
                        and _citation_is_valid(s)
                        and s.get("research_axis_relevant", True) is not False
                    ]
                    # The verified and contextual paths can select the same
                    # guide. Keep its explicit context-only record once.
                    guidance_records = {id(source) for source in context_guidance_sources}
                    verified_sources = [
                        _generation_reference_role(s)
                        for s in sources
                        if id(s) not in guidance_records
                        and s.get("source_type") not in {"LEGIFRANCE_CETAT_SEARCH", "CGFP_SNAPSHOT"}
                        and s.get("research_axis_relevant", True) is not False
                        and s.get("content_kind") != "METADATA"
                        and _citation_is_valid(s)
                        and _ai_source_temporally_eligible(s)
                        and (
                            allow_local_documents or s.get("source_type") not in {
                                "LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT", "PERSONAL_DOCUMENT",
                            }
                        )
                        and (
                            s in usable_local
                            if s.get("source_type") in {"LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}
                            else s.get("analysis_eligible") is True
                        )
                        and _source_allowed_for_period_analysis(
                            s, bool(period_version_comparison), period_start,
                            comparison_end_date,
                        )
                    ]
                    cgfp_fallback_sources = [
                        s for s in sources
                        if s.get("source_type") == "CGFP_SNAPSHOT"
                        and s.get("reference_role") == "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
                        and s.get("general_info_eligible") is True
                        and s.get("research_axis_relevant") is True
                        and _citation_is_valid(s)
                    ]
                    base_ai_sources = (
                        cgfp_fallback_sources + verified_sources + context_guidance_sources
                        if verified_sources or cgfp_fallback_sources or context_guidance_sources else []
                    )
                    if fictional_public:
                        # The explicit fictional mode uses only public legal documents.
                        # Private BIP stays in its separately authorized local display.
                        base_ai_sources = [source for source in base_ai_sources if _groq_public_source(source)]
                    _log_documentary_stage(request_id, "generation_eligible", base_ai_sources)
                    # Deterministic reranking happens only after all admissibility,
                    # temporal, citation-integrity and FPT-scope filters. It changes
                    # evidence order, never source eligibility or legal authority.
                    with measure_stage("reranking"):
                        base_ai_sources = rerank_legal_evidence_sources(
                            base_ai_sources,
                            question=contextual_question,
                            research_axes=research_queries,
                        )
                        # Optional local cross-encoder: scores question/document pairs
                        # on CPU. It only changes order; deterministic eligibility,
                        # temporal and citation-integrity gates remain authoritative.
                        cross_encoder_budget = optional_ai_budget(JURIS_CROSS_ENCODER_TIMEOUT_SECONDS)
                        cross_encoder_allowed = should_run_cross_encoder(
                            globally_enabled=settings.legal_cross_encoder_enabled,
                            founder_entitled=founder_cross_encoder_access,
                            open_to_all_users=settings.legal_cross_encoder_all_users,
                        )
                        logger.warning(
                            "JURIS_CROSS_ENCODER_DECISION request_id=%s enabled=%s entitled=%s "
                            "allowed=%s candidates=%d budget_ms=%d top_k=%d",
                            request_id, settings.legal_cross_encoder_enabled,
                            founder_cross_encoder_access, cross_encoder_allowed,
                            len(base_ai_sources), round(cross_encoder_budget * 1000),
                            settings.legal_cross_encoder_top_k,
                        )
                        if trial_order:
                            base_ai_sources.sort(
                                key=lambda source: trial_order.get(str(source.get("source_id")), len(trial_order)),
                            )
                        elif cross_encoder_allowed:
                            # Reuse a partial early batch when relevance filtering
                            # removed some scored sources. Unscored sources keep
                            # their hybrid rank and remain available for coverage.
                            reordered = order_by_cross_encoder_scores(base_ai_sources, preserve_unscored_positions=True)
                            if reordered is not None:
                                base_ai_sources = reordered
                                logger.warning("JURIS_CROSS_ENCODER status=reused_early_scores request_id=%s", request_id)
                            elif single_early_rerank:
                                # Early scoring already consumed this turn's inference
                                # opportunity, even if its scores expired or were filtered.
                                logger.warning(
                                    "JURIS_CROSS_ENCODER status=skipped request_id=%s reason=early_single_pass",
                                    request_id,
                                )
                            else:
                                base_ai_sources = await _bounded_cross_encoder_rerank(
                                    base_ai_sources,
                                    question=contextual_question,
                                    budget_seconds=cross_encoder_budget,
                                    request_id=request_id,
                                )
                    _log_documentary_stage(request_id, "generation_reranked", base_ai_sources)
                    personal_context_sources = [
                        source for source in personal_sources
                        if allow_local_documents
                        and source.get("transfer_status") == "TRANSMITTED_FOR_THIS_REQUEST"
                    ]
                    # Personal files can supply local factual context only. They
                    # remain explicitly ineligible as legal claim evidence.
                    ai_sources = _bound_generation_sources(
                        base_ai_sources + personal_context_sources if base_ai_sources else [],
                        research_axes,
                        limit=12,
                        exact_ids=exact_ids,
                        coverage_aspects=coverage_aspects,
                        **({"request_grounded": True} if request_grounded else {}),
                        **({"passage_priorities": True} if evidence_continuity or targeted else {}),
                        **({"reserve_linked_norms": True} if settings.juris_linked_evidence_enabled
                           and request.public_service == "FPT" else {}),
                        reserve_defense_case_law=(request.public_service == "FPT"
                            and question_intent == "PERSONAL_CASE"
                            and "RECOURS" in (legal_context.get("aspects_demandes") or ())),
                    )
                    if coverage_aspects:
                        selected_aspects = set().union(*(
                            framework_evidence_labels(s, coverage_aspects) for s in ai_sources
                            if _can_ground_claim(s)
                        ))
                        logger.warning("JURIS_FRAMEWORK_EVIDENCE request_id=%s selected=%d planned=%d",
                                       request_id, len(selected_aspects), len(coverage_aspects))
                    if ai_sources:
                        _log_documentary_stage(request_id, "generation_selected", ai_sources)
                        ai_stage = "answer_generation"
                        answer_started_at = time.perf_counter()
                        generation_budget = remaining_stage_budget(
                            JURIS_AI_GENERATION_TIMEOUT_SECONDS,
                        )
                        if generation_budget < 1.0:
                            raise asyncio.TimeoutError()
                        logger.warning(
                            "JURIS_STAGE_BEGIN request_id=%s stage=answer_generation "
                            "source_count=%d remaining_budget_ms=%d",
                            request_id, len(ai_sources), round(generation_budget * 1000),
                        )
                        with measure_stage("answer_generation"):
                            ai_result = await asyncio.wait_for(
                                analyze_question(
                                    question=contextual_question,
                                    employer=("NATIONAL" if temporal_context["groq_public_benchmark"]
                                              else _effective_employer_for_versant(request.public_service, conversation_employer)),
                                    facts_date=effective_date.isoformat(),
                                    facts_period=temporal_context,
                                    sources=ai_sources,
                                    conversation_history=provider_history,
                                    legal_context=(groq_public_context if temporal_context["groq_public_benchmark"]
                                                   else legal_context),
                                    allow_local_documents=allow_local_documents,
                                    require_claim_evidence=True,
                                    generation_budget_seconds=generation_budget,
                                    **({"diagnostic_request_id": request_id} if (settings.juris_generation_format_recovery_enabled
                                        or settings.juris_strict_citable_evidence_enabled) else {}),
                                    **(_provider_usage_kwargs(analyze_question, ai_usage_events) if settings.juris_generation_format_recovery_enabled else {}),
                                    on_evidence_prepared=lambda prepared: _log_documentary_stage(
                                        request_id, "provider_payload", prepared,
                                    ),
                                ),
                                # A single slow provider cannot consume the full
                                # request; a conservative documentary response remains.
                                timeout=generation_budget,
                            )
                        if isinstance(ai_result, AIAnalysisResult):
                            raw_ai_content = ai_result.content
                            if ai_result.reported_model and observed_answer_models is not None:
                                observed_answer_models.append(ai_result.reported_model)
                            if ai_result.transmitted_source_ids is not None:
                                transmitted = set(ai_result.transmitted_source_ids)
                                ai_sources = [source for source in ai_sources if source.get("source_id") in transmitted]
                                _log_documentary_stage(request_id, "transmitted", ai_sources)
                            if ai_result.citable_source_count is not None:
                                logger.warning(
                                    "JURIS_GENERATION_EVIDENCE request_id=%s citable=%d ambiguous=%d",
                                    request_id, ai_result.citable_source_count,
                                    ai_result.ambiguous_source_count or 0,
                                )
                            ai_usage = {
                                "provider": ai_result.provider or ("gemini" if settings.ai_api_base_url and "generativelanguage.googleapis.com" in settings.ai_api_base_url else "openai_compatible"),
                                "model": ai_result.model,
                                "operation": "answer_generation",
                                "latency_ms": (ai_result.provider_latency_ms if ai_result.provider_latency_ms is not None else
                                               max(0, round((time.perf_counter() - answer_started_at) * 1000)) if answer_started_at is not None else None),
                                "prompt_tokens": ai_result.prompt_tokens,
                                "completion_tokens": ai_result.completion_tokens,
                                "total_tokens": ai_result.total_tokens,
                                "outcome": "STRUCTURED_OUTPUT_RECEIVED",
                            }
                        else:
                            # All providers and test adapters must use the same strict JSON contract.
                            raw_ai_content = ai_result
                        provider_result = ai_result if isinstance(ai_result, AIAnalysisResult) else None
                        structured_answer = parse_generated_claims(
                            raw_ai_content, provider_result.research_axis_labels if provider_result else None,
                        )
                        proposed_claims = (structured_answer or {}).get("claims")
                        required_claim_axes = legal_context.get("axes_recherche_documentaire") or []
                        claim_validation = validate_claim_evidence(
                            structured_answer, ai_sources,
                            required_axes=required_claim_axes,
                            facts_period=temporal_context,
                            public_service=request.public_service,
                            transmitted_excerpts=provider_result.transmitted_excerpts if provider_result else None,
                            **({"allow_unassigned_axes": True} if unified_coverage and legal_context["allow_unassigned_claims"] else {}),
                            **({"allow_axis_mismatch_as_unassigned": True} if request_grounded else {}),
                            **({"audit_sources": True} if settings.juris_rejection_audit_enabled else {}),
                        )
                        rejection_counts = Counter()
                        for rejection in claim_validation.get("invalid_claims", []):
                            code = rejection_code(rejection)
                            if code is not None:
                                rejection_counts[code] += 1
                        logger.warning(
                            "JURIS_CLAIM_VALIDATION request_id=%s proposed=%s accepted=%d rejected=%s coverage=%s",
                            request_id, len(proposed_claims) if isinstance(proposed_claims, list) else "INVALID_FORMAT",
                            len(claim_validation["claims"]), dict(sorted(rejection_counts.items())),
                            dict(sorted(Counter(
                                coverage["status"] for coverage in claim_validation.get("axis_coverage", [])
                            ).items())),
                        )
                        if settings.juris_rejection_audit_enabled:
                            if provider_result:
                                _log_public_wire_evidence(request_id, ai_sources, provider_result.transmitted_excerpts,
                                                          proposed_claims, claim_validation.get("invalid_claims", []))
                            claim_classes = summarize_rejection_codes(rejection_counts)
                            admission = claim_validation.get("source_admission")
                            if admission is not None:
                                logger.warning(
                                    "JURIS_REJECTION_AUDIT request_id=%s offered=%d eligible=%d source_rejections=%s "
                                    "source_classes=%s source_relevant_potential_loss=%d claim_classes=%s claim_potential_loss=%d",
                                    request_id, admission["offered"], admission["eligible"],
                                    admission["rejections"], admission["by_class"],
                                    admission["relevant_potential_loss"],
                                    claim_classes["by_class"], claim_classes["potential_loss"],
                                )
                            else:
                                logger.warning(
                                    "JURIS_REJECTION_AUDIT request_id=%s admission=NOT_RUN claim_classes=%s claim_potential_loss=%d",
                                    request_id, claim_classes["by_class"], claim_classes["potential_loss"],
                                )
                        if claim_validation.get("source_binding_rejections"):
                            logger.warning(
                                "JURIS_CLAIM_SOURCE_BINDING request_id=%s counts=%s",
                                request_id, claim_validation["source_binding_rejections"],
                            )
                        for reservation in claim_validation.get("temporal_reservations", []):
                            title = str(reservation.get("source_title") or "Source juridique")
                            reason = str(reservation.get("reason") or "Applicabilité temporelle non démontrée.")
                            missing.append(
                                f"Réserve temporelle — {title} : {reason}"
                            )
                        axis_coverage = claim_validation.get("axis_coverage") or []
                        if axis_coverage:
                            for coverage in axis_coverage:
                                axis = str(coverage.get("axis") or "sous-question non précisée")
                                status = coverage.get("status")
                                if status == "NO_RELEVANT_SOURCE_FOUND":
                                    missing.append(
                                        f"Recherche non concluante pour « {axis} » : aucune source pertinente n'a été retrouvée."
                                    )
                                elif status == "SOURCES_FOUND_BUT_NOT_ADMISSIBLE":
                                    missing.append(
                                        f"Vérification partielle pour « {axis} » : des documents ont été retrouvés, "
                                        "mais aucun ne satisfait les critères d'admissibilité juridique (champ, date, "
                                        "intégrité de citation ou statut de la source)."
                                    )
                                elif status == "ADMISSIBLE_SOURCES_NO_VALIDATED_CLAIM":
                                    missing.append(
                                        f"Vérification partielle pour « {axis} » : des sources admissibles existent, "
                                        "mais aucune proposition n'a passé le contrôle de citation et de correspondance."
                                    )
                        else:
                            for uncovered_axis in claim_validation.get("uncovered_axes", []):
                                missing.append(f"Aucune source suffisamment pertinente n'a permis de répondre à cette sous-question : {uncovered_axis}")
                        if claim_validation.get("invalid_claims"):
                            missing.append(
                                "Certaines propositions générées ont été écartées car leur source, leur citation ou leur correspondance documentaire n'a pas satisfait les contrôles."
                            )
                        claim_sources = [source for source in ai_sources if _can_ground_claim(source)]
                        claims_to_verify = claim_validation["claims"]
                        citation_diagnostics: list[tuple[int, tuple[str, ...]]] = []
                        citation_issues = (
                            _answer_citation_issues(
                                _render_integrated_claims(claims_to_verify)[0], claim_sources,
                                validated_claims=claims_to_verify, diagnostics=citation_diagnostics,
                            )
                            if claims_to_verify else set()
                        )
                        if citation_issues:
                            logger.info(
                                "JURIS_CLAIM_CITATION_DIAGNOSTICS request_id=%s claims=%s",
                                request_id, ",".join(
                                    f"{index}:{'+'.join(codes)}" for index, codes in citation_diagnostics
                                ) or "aggregate_only",
                            )
                            claims_to_verify = retain_claim_dependencies([
                                claim for claim in claims_to_verify
                                if _answer_citations_grounded(_render_integrated_claims([claim])[0], claim_sources, validated_claims=[claim])
                            ])
                        precheck_rejected = len(claim_validation["claims"]) - len(claims_to_verify)
                        if precheck_rejected:
                            logger.warning(
                                "JURIS_CLAIM_CITATION_PRECHECK request_id=%s checked=%d rejected=%d reasons=%s",
                                request_id, len(claim_validation["claims"]), precheck_rejected, ",".join(sorted(citation_issues)),
                            )
                            missing.append(
                                "Le contrôle des références a écarté les propositions dont les références n'ont pas pu être confirmées."
                            )
                            surviving_axes = {claim.get("axis") for claim in claims_to_verify}
                            for axis in required_claim_axes:
                                if axis not in surviving_axes and any(
                                    claim.get("axis") == axis for claim in claim_validation["claims"]
                                ):
                                    missing.append(
                                        f"Le contrôle des références n'a pas confirmé de conclusion pour « {axis} »."
                                    )
                        if not claim_validation["valid"]:
                            diagnostic_reason = (
                                "GENERATION_INVALID_FORMAT" if structured_answer is None
                                else "CLAIM_VALIDATION_FAILED" if claim_validation.get("invalid_claims")
                                else "NO_SUPPORTED_CLAIMS"
                            )
                            ai_answer = None
                            if ai_usage is not None:
                                ai_usage["outcome"] = "REJECTED_UNSUPPORTED_CLAIMS"
                            missing.insert(
                                0,
                                "La réponse IA a été bloquée : sortie structurée absente, sous-question documentaire non couverte ou affirmation sans citation exacte dans une source officielle applicable.",
                            )
                        elif not claim_validation["claims"]:
                            diagnostic_reason = "NO_SUPPORTED_CLAIMS"
                            ai_answer = None
                            if ai_usage is not None:
                                ai_usage["outcome"] = "ABSTAINED_NO_SUPPORTED_CLAIMS"
                            missing.insert(
                                0,
                                "Le moteur IA n'a produit aucune affirmation pouvant être reliée à un extrait documentaire exact. Aucune conclusion n'est formulée.",
                            )
                        elif not claims_to_verify:
                            diagnostic_reason = "FINAL_CITATION_REJECTED"
                            ai_answer = None
                            if ai_usage is not None:
                                ai_usage["outcome"] = "REJECTED_UNGROUNDED"
                        else:
                            ai_stage = "claim_entailment"
                            entailment_budget = remaining_stage_budget(
                                JURIS_AI_ENTAILMENT_TIMEOUT_SECONDS,
                            )
                            if entailment_budget < 1.0:
                                raise asyncio.TimeoutError()
                            logger.warning(
                                "JURIS_STAGE_BEGIN request_id=%s stage=claim_entailment "
                                "remaining_budget_ms=%d",
                                request_id, round(entailment_budget * 1000),
                            )
                            if use_reasoning:
                                reasoning_batch = prepare_reasoning_entailment(
                                    (structured_answer or {}).get("analysis"),
                                    claims_to_verify, claim_sources, question=contextual_question,
                                    conversational=conversational_answer,
                                )
                                reasoning_primary_count = len(claims_to_verify)
                            verification_batch = [
                                *claims_to_verify, *(candidate for _, candidate in reasoning_batch),
                            ]
                            with measure_stage("claim_entailment"):
                                entailment_validation = await asyncio.wait_for(
                                    verify_claim_entailment(
                                        question=contextual_question,
                                        claims=verification_batch, sources=ai_sources,
                                        public_service=request.public_service,
                                        allow_local_documents=allow_local_documents,
                                        facts_period=temporal_context,
                                        **_provider_usage_kwargs(verify_claim_entailment, ai_usage_events),
                                        **_entailment_model_kwargs(verify_claim_entailment, provider_result),
                                    ),
                                    # Keep sufficient time to validate, render and
                                    # persist the fallback when the checker is slow.
                                    timeout=entailment_budget,
                                )
                            explicit_indices = entailment_validation.get("supported_claim_indices", [])
                            explicit_indices = explicit_indices if isinstance(explicit_indices, list) else []
                            reasoning_supported_indices = [
                                index for index in explicit_indices if type(index) is int
                                and len(claims_to_verify) <= index < len(verification_batch)
                            ]
                            supported_indices = [
                                index for index in explicit_indices if type(index) is int
                                and 0 <= index < len(claims_to_verify)
                            ]
                            if reasoning_batch:
                                logger.warning(
                                    "JURIS_REASONING_ENTAILMENT request_id=%s checked=%d supported=%d",
                                    request_id, len(reasoning_batch), len(reasoning_supported_indices),
                                )
                            logger.warning(
                                "JURIS_CLAIM_ENTAILMENT request_id=%s checked=%d supported=%d",
                                request_id, len(claims_to_verify), len(supported_indices),
                            )
                            if not entailment_validation.get("valid") and not supported_indices:
                                diagnostic_reason = "ENTAILMENT_REJECTED"
                                ai_answer = None
                                if ai_usage is not None:
                                    ai_usage["outcome"] = "REJECTED_UNSUPPORTED_ENTAILMENT"
                                missing.insert(
                                    0,
                                    "La réponse IA a été bloquée : aucune proposition n'a passé le contrôle contradictoire de son appui documentaire. Aucune conclusion n'est formulée.",
                                )
                            else:
                                claims = retain_claim_dependencies(
                                    claims_to_verify
                                    if entailment_validation.get("valid")
                                    else [
                                        claim for index, claim in enumerate(claims_to_verify)
                                        if index in supported_indices
                                    ]
                                )
                                if len(claims) < len(claims_to_verify):
                                    missing.append(
                                        "Certaines propositions ont été écartées après le contrôle contradictoire ; seules les propositions confirmées sont conservées."
                                    )
                                    confirmed_axes = {claim.get("axis") for claim in claims}
                                    for axis in required_claim_axes:
                                        if axis not in confirmed_axes and any(
                                            claim.get("axis") == axis for claim in claims_to_verify
                                        ):
                                            missing.append(
                                                f"Le contrôle contradictoire n'a pas confirmé de conclusion pour « {axis} »."
                                            )
                                integrated_answer, unique_sources = _render_integrated_claims(claims)
                                grounded_claims = claims
                                if not _answer_citations_grounded(integrated_answer, claim_sources, validated_claims=claims):
                                    grounded_claims = retain_claim_dependencies([
                                        claim for claim in claims
                                        if _answer_citations_grounded(_render_integrated_claims([claim])[0], claim_sources, validated_claims=[claim])
                                    ])
                                    integrated_answer, unique_sources = _render_integrated_claims(grounded_claims)
                                rejected_citations = len(claims) - len(grounded_claims)
                                logger.warning(
                                    "JURIS_CLAIM_FINAL_CITATION request_id=%s checked=%d rejected=%d",
                                    request_id, len(claims), rejected_citations,
                                )
                                if rejected_citations:
                                    missing.append(
                                        "Le contrôle des références a écarté les propositions dont les références n'ont pas pu être confirmées."
                                    )
                                    covered_axes = {claim.get("axis") for claim in grounded_claims}
                                    for axis in required_claim_axes:
                                        if axis not in covered_axes and any(claim.get("axis") == axis for claim in claims):
                                            missing.append(
                                                f"Le contrôle des références n'a pas confirmé de conclusion pour « {axis} »."
                                            )
                                claims = grounded_claims
                                rendered_claims = [integrated_answer, ""]
                                if any(
                                    source.get("source_type") == "CGFP_SNAPSHOT"
                                    and source.get("reference_role") == "CGFP_SNAPSHOT_FALLBACK_EVIDENCE"
                                    for source in ai_sources
                                    if source.get("source_id") in unique_sources
                                ):
                                    snapshot_date = next(
                                        (source.get("snapshot_modified_at") for source in ai_sources
                                         if source.get("source_type") == "CGFP_SNAPSHOT"),
                                        "date non précisée",
                                    )
                                    rendered_claims.append(
                                        f"Réserve importante : PISTE n'a pas permis de vérifier ces dispositions. "
                                        f"Cette explication s'appuie sur le snapshot local du CGFP daté du {snapshot_date}. "
                                        "Elle ne confirme ni que cette rédaction demeure en vigueur, ni qu'elle correspond à une date antérieure. "
                                        "Les décrets et autres textes complémentaires restent à contrôler séparément."
                                    )
                                else:
                                    rendered_claims.append(
                                        f"Cette réponse porte sur les règles consultées au {effective_date.isoformat()} ; "
                                        + ("l'analyse d'une situation concrète reste limitée aux faits et pièces communiqués, et une vérification historique est nécessaire uniquement si la date des faits conduit à retenir une rédaction différente."
                                           if parsed_date is None else
                                           "son analyse dépend aussi des faits établis et des éventuels actes locaux à examiner.")
                                    )
                                if rendered_claims and claims:
                                    ai_answer = "\n".join(rendered_claims).strip()
                                    final_validated_claims = claims
                                    has_supported_condition = any(claim.get("condition") for claim in claims)
                                    for claim in claims:
                                        if claim.get("quote"):
                                            supporting_quotes.setdefault(claim["source_id"], claim["quote"])
                                    diagnostic_reason = "SUPPORTED_CLAIMS"
                                    if ai_usage is not None:
                                        ai_usage["outcome"] = (
                                            "ANSWERED_WITH_PARTIAL_VERIFIED_CLAIMS"
                                            if claim_validation.get("partial") or precheck_rejected or rejected_citations
                                            or len(claims) < claim_validation.get("claim_count", len(claims))
                                            else "ANSWERED_WITH_VERIFIED_QUOTES_AND_ENTAILMENT_CHECK"
                                        )
                                else:
                                    diagnostic_reason = "FINAL_CITATION_REJECTED"
                                    ai_answer = None
                                    if ai_usage is not None:
                                        ai_usage["outcome"] = "REJECTED_UNGROUNDED"
                                    missing.insert(0, "Aucune proposition n'a passé le contrôle final des références.")
                    else:
                        ai_answer = None
                        missing.insert(
                            0,
                            "Analyse IA suspendue : aucune source juridique exploitable, y compris dans le corpus CGFP local, n'est disponible.",
                        )
                except AIAnalysisRefusedNoClaimEvidence:
                    diagnostic_reason = "NO_ADMISSIBLE_SOURCE"
                    ai_answer = None
                    logger.warning(
                        "JURIS_GENERATION_SKIPPED request_id=%s reason=NO_CITABLE_EVIDENCE",
                        request_id,
                    )
                    missing.insert(
                        0,
                        "Les documents retrouvés sont des pistes de recherche. Aucun ne peut étayer une affirmation juridique dans ce dossier.",
                    )
                except AIAnalysisRefusedNoSources:
                    diagnostic_reason = "NO_GENERATION_EXCERPTS"
                    ai_answer = None
                    missing.insert(
                        0,
                        "Analyse IA suspendue : aucune source documentaire contenant un extrait non vide n'est disponible. Aucune génération n'a été envoyée au fournisseur.",
                    )
                except (AIProviderUnavailable, asyncio.TimeoutError) as provider_error:
                    ai_answer = None
                    stage = locals().get("ai_stage", "generation_preparation")
                    deadline_exceeded = isinstance(provider_error, (asyncio.TimeoutError, AIProviderTimeout))
                    diagnostic_reason = f"{stage.upper()}_" + (
                        "TIMEOUT" if deadline_exceeded else
                        "QUOTA" if isinstance(provider_error, AIProviderQuotaUnavailable) else
                        "INVALID_FORMAT" if isinstance(provider_error, AIProviderInvalidOutput) else "UNAVAILABLE"
                    )
                    logger.warning(
                        "Génération ou vérification IA indisponible ou trop lente ; aucune conclusion non vérifiée ne sera publiée (request_id=%s, operation=%s, error_type=%s).",
                        request_id, stage, type(provider_error).__name__,
                    )
                    # Record a provider attempt even when it fails; token usage remains unknown.
                    if ai_usage is None and settings.ai_api_base_url and settings.ai_model:
                        # The answer-generation event already exists when the later
                        # entailment call fails; its own PROVIDER_ERROR event is
                        # recorded by verify_claim_entailment. Do not overwrite it.
                        ai_usage = {
                            "provider": "gemini" if settings.ai_api_base_url and "generativelanguage.googleapis.com" in settings.ai_api_base_url else "openai_compatible",
                            "model": settings.ai_model[:160],
                            "operation": "answer_generation",
                            "latency_ms": max(0, round((time.perf_counter() - answer_started_at) * 1000)) if answer_started_at is not None else None,
                            "prompt_tokens": None, "completion_tokens": None,
                            "total_tokens": None, "outcome": "PROVIDER_ERROR",
                        }
        # Context-only sources may inform retrieval context, but they cannot
        # ground legal assertions or citations in the final answer.
        claim_sources = [source for source in ai_sources if _can_ground_claim(source)]
        if ai_answer and not _answer_citations_grounded(ai_answer, claim_sources, validated_claims=final_validated_claims):
            diagnostic_reason = "FINAL_CITATION_REJECTED"
            ai_answer = None
            if ai_usage is not None:
                ai_usage["outcome"] = "REJECTED_UNGROUNDED"
            missing.insert(
                0,
                "La réponse IA a été bloquée : au moins une référence juridique n'est pas retrouvée à l'identique dans les sources injectées, ou une citation explicite manque.",
            )

        if not ai_answer and trial_order:
            # Do not expose experimentally reopened passages as documentary proof
            # when synthesis or verification fails.
            sources = baseline_sources
            ai_sources = [source for source in ai_sources if not source.get("relevance_trial_candidate")]

        literal_answer = None
        if (not ai_answer and not period_start and not period_end
                and (not semantic_plan_active or settings.juris_structured_documentary_fallback_enabled)):
            literal_answer = _literal_documentary_answer(
                documentary_pool, contextual_question, request.public_service, requested_date=parsed_date or effective_date,
            )
        mechanism_guidance_allowed = (
            settings.juris_mechanism_cards_enabled and not ai_answer and not is_followup
            and not current_period_provided and not inherited_period_used
            and parsed_date is None and not period_start and not period_end
            and not additional_local_sources and not getattr(request, "local_document_ids", None)
            and current_question == contextual_question
            and "PIÈCES JOINTES TRANSMISES" not in current_question.upper()
        )
        next_step = (
            documentary_next_step(legal_context, defense_already_covered=bool(defense_documentary_support))
            if settings.juris_answer_completeness_enabled and not ai_answer else ""
        )
        unresolved_points = ""
        if unified_coverage and not ai_answer and research_axes:
            unresolved_points = "\n\nPoints qui restent à vérifier\n" + "\n".join(f"• {axis}" for axis in research_axes)
            missing.extend(research_axes)
        if literal_answer:
            answer, literal_sources = literal_answer
            answer += unresolved_points
            mechanism_guidance = (_mechanism_guidance(request, literal_sources, effective_date=effective_date)
                                  if mechanism_guidance_allowed else "")
            logger.warning("JURIS_LITERAL_DOCUMENTARY_ANSWER request_id=%s original_reason=%s articles=%d",
                           request_id, diagnostic_reason, len(literal_sources))
            _log_documentary_stage(request_id, "documentary_cited", literal_sources)
            local_cards = _approved_local_documentary_cards(sources)
            complementary_cards = (
                _literal_complementary_documentary_cards(
                    documentary_pool, literal_sources, contextual_question, research_axes,
                    passage_priorities=evidence_continuity,
                ) if settings.juris_structured_documentary_fallback_enabled else []
            )
            if complementary_cards:
                answer += "\n\nAutres passages officiels à examiner pour les axes complémentaires (sans conclusion juridique supplémentaire) :\n"
                answer += "\n".join(
                    render_documentary_evidence(card, verified_version=True)
                    for card in complementary_cards
                )
            return AskResponse(
                request_id=request_id,
                verification_status="PARTIELLEMENT_VERIFIE",
                diagnostic_reason="VERIFIED_LITERAL_DOCUMENTARY",
                deadline_exceeded=deadline_exceeded,
                answer=answer + _practical_evidence_note(legal_context.get("aspects_demandes", []), literal_sources)
                + mechanism_guidance + defense_documentary_support + next_step + _approved_local_documentary_section(sources),
                sources=_merge_approved_local_cards([*literal_sources, *complementary_cards], local_cards),
                missing_information=missing,
                ai_usage=ai_usage,
                ai_usage_events=ai_usage_events + ([dict(ai_usage)] if ai_usage is not None else []),
            )

        if ai_answer and parsed_date is None and is_ihts_question(request.question):
            missing.append("La délibération de la collectivité et le dispositif local de compensation restent à vérifier.")

        completion_cards = []
        if ai_answer:
            if settings.juris_article_links_enabled:
                unconfirmed_facets = _unconfirmed_answer_facets(
                    legal_context.get("aspects_demandes", []), final_validated_claims,
                )
                if unconfirmed_facets:
                    logger.info(
                        "JURIS_ADVISORY_COMPLETENESS request_id=%s unconfirmed_facets=%s",
                        request_id, ",".join(unconfirmed_facets),
                    )
            kept_steps = []
            if use_reasoning and final_validated_claims:
                # Revalidate against final premises, then keep only explicit
                # positive entailment verdicts from the shared verification batch.
                reasoning = validate_reasoning_section(
                    (locals().get("structured_answer") or {}).get("analysis"),
                    final_validated_claims, claim_sources, question=contextual_question,
                    conversational=conversational_answer,
                )
                verified_steps = retain_verified_reasoning(
                    reasoning_batch, reasoning_supported_indices,
                    reasoning_primary_count, final_validated_claims,
                )
                kept_steps = [step for step in reasoning["steps"] if step in verified_steps]
                logger.warning("JURIS_REASONING_SECTION request_id=%s kept=%d dropped=%d",
                               request_id, len(kept_steps),
                               len(reasoning["dropped"]) + len(reasoning["steps"]) - len(kept_steps))
                if kept_steps and not conversational_answer:
                    ai_answer += "\n\n" + _render_reasoning_section(kept_steps)
            if conversational_answer and final_validated_claims:
                ai_answer = _assemble_conversational_answer(ai_answer, final_validated_claims, kept_steps)
                has_supported_condition |= any(step["kind"] == "APPLICATION" for step in kept_steps)
            cited_sources_for_status = _sources_cited_in_answer(ai_answer, claim_sources)
            ai_answer += _practical_evidence_note(legal_context.get("aspects_demandes", []), cited_sources_for_status)
            covered_final_axes = {
                claim.get("axis") for claim in final_validated_claims
                if not request_grounded or (claim.get("axis") and not _unconfirmed_answer_facets(
                    point_facets(claim["axis"], request_grounded=True), [claim],
                ))
            }
            uncovered_final_axes = list(dict.fromkeys(axis for axis in required_claim_axes if axis not in covered_final_axes))
            if unified_coverage:
                logger.info("JURIS_COVERAGE request_id=%s tracked=%d unresolved=%d evaluated=%s",
                            request_id, len(required_claim_axes), len(uncovered_final_axes), bool(required_claim_axes))
                missing.extend(uncovered_final_axes)
            if uncovered_final_axes:
                if (unified_coverage or settings.juris_answer_completeness_enabled) and request.public_service == "FPT":
                    ai_answer += "\n\nPoints qui restent à vérifier\n" + "\n".join(
                        f"• {axis}" for axis in uncovered_final_axes
                    )
                    completion_cards = _literal_complementary_documentary_cards(
                        documentary_pool, cited_sources_for_status, contextual_question, uncovered_final_axes, limit=2,
                        passage_priorities=evidence_continuity,
                    )
                    logger.info("JURIS_COMPLETENESS request_id=%s uncovered_axes=%d documentary_leads=%d",
                                request_id, len(uncovered_final_axes), len(completion_cards))
                else:
                    ai_answer += ("\n\nJe peux confirmer les éléments ci-dessus à partir des sources retenues. "
                                  "En revanche, je n’ai pas encore pu vérifier tous les points de votre question.")
            answer = ai_answer + "\n\n---\n" + _build_answer_status_note(cited_sources_for_status)
            answer = _append_temporal_reservations_to_answer(answer, missing)
            if completion_cards:
                answer += ("\n\nPassages officiels à examiner pour les points restants. "
                           "Leur application à votre situation reste à vérifier.\n" + "\n".join(
                               render_documentary_evidence(card, verified_version=True)
                               for card in completion_cards
                           ))
        else:
            lines = [
                "Je n’ai pas encore suffisamment d’éléments vérifiés pour vous répondre avec certitude.",
                "Je préfère vous le signaler plutôt que de recopier des articles qui ne répondent pas précisément à votre question.",
            ]
            # Keep raw retrieval queries in the existing diagnostics/coverage
            # metadata, not in the agent-facing conversation. They are search
            # instructions, not legal conclusions or questions for the agent.
            technical_failure = diagnostic_reason == "PROVIDER_PRECHECK_REFUSAL" or diagnostic_reason.endswith(
                ("_UNAVAILABLE", "_QUOTA", "_TIMEOUT"),
            )
            # A failed synthesis must not hide an independently verified literal
            # passage. This is documentary consultation, never a validated claim.
            fallback_pool = documentary_pool
            fallback_context = [*ai_sources, *sources]
            fallback_display = sources
            if (settings.juris_structured_documentary_fallback_enabled and request.public_service == "FPT"
                    and not _matched_topic_families(contextual_question)
                    and not missing_direct_article_reference(contextual_question, [])):
                # The verified pool normalizes accepted records' relevance
                # label. Establish relevance from the originals first.
                positive_ids = {
                    source["source_id"] for source in fallback_context
                    if source.get("source_id") and source.get("research_axis_relevant") is not False
                    and (source.get("semantic_relevance") == "DIRECT" or source["source_id"] in exact_ids)
                }
                fallback_pool = [source for source in fallback_pool if source.get("source_id") in positive_ids]
                fallback_context = [source for source in fallback_context if source.get("source_id") in positive_ids]
                fallback_display = [source for source in sources if source.get("source_id") in positive_ids]
            excerpts = _verified_documentary_excerpts(fallback_pool, contextual_question, research_axes)
            # Preserve the remaining documentary leads (including historical
            # versions explicitly marked as such) alongside the verified extracts.
            # Do not let a successful extract erase source provenance or status.
            fallback_sources = list(excerpts)
            fallback_ids = {source.get("source_id") for source in fallback_sources}
            # Source integrity and literal text still matter whenever synthesis
            # fails, including rejected claims and malformed provider output.
            # Preserve contextual quotations independently of the narrower
            # date-certified normative pool, without promoting claims.
            covered_axes = {
                axis for card in excerpts
                for axis in (card.get("research_axis_matches") or ())
            }
            temporal_leads = _temporal_documentary_cards(
                fallback_context, research_axes, limit=3 - len(fallback_sources),
                covered_ids=fallback_ids, covered_axes=covered_axes,
            )
            contextual_leads = temporal_leads + (
                _documentary_context_leads(
                    fallback_context, limit=3 - len(fallback_sources) - len(temporal_leads),
                    axes=research_axes, covered_ids=fallback_ids | {card.get("source_id") for card in temporal_leads},
                    require_direct=not technical_failure, passage_priorities=evidence_continuity,
                    covered_axes=covered_axes | {
                        axis for card in temporal_leads for axis in (card.get("research_axis_matches") or ())
                    },
                )
                if settings.juris_simple_pipeline_enabled else []
            )
            for card in [*contextual_leads, *_documentary_source_cards(fallback_display, limit=3)]:
                if len(fallback_sources) >= 3:
                    break
                if card.get("source_id") not in fallback_ids:
                    fallback_sources.append(card)
                    fallback_ids.add(card.get("source_id"))
            if technical_failure:
                lines[0:2] = [
                    "Je n’ai pas pu terminer l’analyse juridique de votre question en raison d’un problème technique.",
                    "Je peux toutefois vous montrer les textes retrouvés, en distinguant ce qui reste à vérifier.",
                ]
            if excerpts:
                lines[0:2] = [
                    (
                        "Je n’ai pas pu terminer l’analyse juridique."
                        if technical_failure else
                        "Je ne peux pas encore tirer de conclusion juridique."
                    ) + " J’ai toutefois pu vérifier la version des extraits suivants pour la date recherchée.",
                    "Ces extraits sont destinés à la consultation. Leur application à votre situation reste à établir.",
                ]
            if fallback_sources:
                lines.append(
                    "\nExtraits des versions officielles consultées :" if excerpts else
                    "\nSources retrouvées (pistes documentaires, non validées comme fondement d’une réponse) :"
                )
                verified_ids = {card.get("source_id") for card in excerpts}
                for source in fallback_sources:
                    if settings.juris_structured_documentary_fallback_enabled:
                        lines.append(render_documentary_evidence(source, verified_version=source.get("source_id") in verified_ids))
                        continue
                    title = " ".join(str(source.get("title") or "Source juridique").split())[:250]
                    reference = source.get("article") or source.get("official_number")
                    if reference and str(reference) not in title:
                        title += f" — réf. {reference}"
                    lines.append(f"• {title}")
                    if excerpts and source.get("source_id") not in {card.get("source_id") for card in excerpts}:
                        lines.append("  Piste complémentaire — portée et version à vérifier.")
                    if source["excerpt"]:
                        lines.append("  Extrait documentaire (applicabilité à vérifier) : « "
                                     + source["excerpt"] + " »"
                                     + (" (passage tronqué ; consulter le texte complet)" if source.get("excerpt_truncated") else ""))
            else:
                lines.append("Aucune source documentaire pertinente n'a été conservée pour cette recherche.")
            lines.append(
                "\nAucune conclusion juridique n’est confirmée à ce stade. Il reste à vérifier les textes applicables "
                "avant de vous conseiller sur vos droits ou vos démarches."
            )
            mechanism_guidance = (_mechanism_guidance(request, excerpts, effective_date=effective_date)
                                  if mechanism_guidance_allowed else "")
            answer = "\n".join(lines) + unresolved_points + mechanism_guidance + defense_documentary_support + next_step
            clarification_question = clarification_for_hierarchical_report(contextual_question)
            if clarification_question:
                answer = clarification_question

        # Approved archive excerpts stay in a separately labelled documentary
        # section, never in the provider payload or validated legal assertions.
        approved_local_cards = _approved_local_documentary_cards(sources)
        answer += _approved_local_documentary_section(
            sources, validated_claims=final_validated_claims,
        )

        # Apply the display filter after legal analysis and validation. The
        # earlier relevance guard already excluded explicitly unrelated sources
        # from the AI evidence set; this final pass controls returned source cards.
        sources = filter_irrelevant_sources_for_display(sources)
        if ai_answer:
            # Keep the source panel aligned with the inline [source:...] markers:
            # retrieval context not cited by a validated claim is not presented as a used source.
            sources = _sources_cited_in_answer(ai_answer, sources)
            for source in sources:
                quote = supporting_quotes.get(source.get("source_id"))
                if quote:
                    _align_public_display_excerpt(source, quote)
            if settings.juris_public_evidence_anchors_enabled:
                anchor_counts = _annotate_public_evidence_anchors(sources, supporting_quotes)
                logger.info("JURIS_PUBLIC_EVIDENCE_ANCHORS counts=%s", json.dumps(anchor_counts, sort_keys=True))
            _log_documentary_stage(request_id, "cited", sources)
        else:
            sources = fallback_sources
            _log_documentary_stage(request_id, "documentary_fallback", sources)

        review_links = (
            _public_claim_review_links(answer, final_validated_claims, sources)
            if ai_answer and (settings.juris_structured_dossier_review_enabled
                              or settings.juris_union_dossier_workspace_enabled) else []
        )
        sources = _merge_approved_local_cards([*sources, *completion_cards], approved_local_cards)

        # Keep full texts server-side for checks/analysis, but return only bounded
        # excerpts to the browser and conversation history.
        for source in sources:
            source.pop("full_text", None)
            if isinstance(source.get("text"), str):
                source["text"] = source.get("excerpt") or source["text"][:1800]
        if ai_usage is not None:
            ai_usage_events.append(dict(ai_usage))
        verification_status = "NON_VERIFIE"
        if ai_answer:
            verification_status = "CONDITIONNEL" if has_supported_condition else "PARTIELLEMENT_VERIFIE"
        return AskResponse(
            request_id=request_id,
            verification_status=verification_status,
            deadline_exceeded=deadline_exceeded,
            diagnostic_reason=diagnostic_reason,
            answer=answer, sources=sources, missing_information=missing, ai_usage=ai_usage,
            ai_usage_events=ai_usage_events,
            clarification_question=clarification_question if not ai_answer else None,
            claim_review_links=review_links,
        )
