"""Bounded dual-source retrieval for a narrow, source-checked legal definition.

This path deliberately does not answer individual entitlement, historic facts or
other legal mechanisms. The official PISTE and tenant-safe Neon searches run at
the same time; a stored CGFP copy is clearly labelled unverified if PISTE stalls.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from datetime import date

from .cgfp import get_cgfp_article
from .legal_corpus import search_legal_corpus, corpus_version_citation_id
from .schemas import AskResponse

logger = logging.getLogger(__name__)

FAST_DEFINITION_MAX_WAIT_SECONDS = 5.0
_NBI_PATTERN = re.compile(r"\bnbi\b|\bnouvelle bonification indiciaire\b", re.I)


def is_short_nbi_definition(question: str, *, public_service: str) -> bool:
    """Only unambiguous definitions; rights, conditions and cases use full RAG.

    Anchoring the whole normalized question avoids false fast answers for
    "Qu'est-ce que la NBI pour un contractuel ?" or an individual entitlement.
    """
    if public_service != "FPT":
        return False
    folded = unicodedata.normalize("NFKD", str(question or "").casefold())
    folded = "".join(char for char in folded if not unicodedata.combining(char))
    normalized = " ".join(re.sub(r"[^a-z0-9 ]+", " ", folded).split())
    if not normalized or len(normalized.split()) > 12:
        return False
    term = r"(?:nbi|nouvelle bonification indiciaire)"
    article = r"(?:(?:une|un|la|le|l|de la|de l) )?"
    prefix = (
        r"(?:c est quoi|qu est ce que|que signifie|que veut dire|"
        r"definition de|quelle est la definition de|explique moi|"
        r"explique|definis) "
    )
    suffix = r"(?:c est quoi|ca veut dire quoi|definition)"
    return bool(
        re.fullmatch(term, normalized)
        or re.fullmatch(prefix + article + term, normalized)
        or re.fullmatch(article + term + r" " + suffix, normalized)
    )


def _official_nbi_article(results: object) -> dict | None:
    if not isinstance(results, list):
        return None
    for result in results:
        if not isinstance(result, dict):
            continue
        article = re.sub(r"[^A-Z0-9-]", "", str(result.get("article") or "").upper())
        text = str(result.get("text") or "")
        if (
            result.get("source_type") == "LEGIFRANCE_API"
            and result.get("official_source") is True
            and result.get("source_id")
            and article == "L712-12"
            and "nouvelle bonification indiciaire" in text.casefold()
            and ("responsabilité" in text.casefold() or "technicité" in text.casefold())
            and result.get("version_status") == "IN_FORCE_ON_REQUESTED_DATE"
        ):
            return result
    return None


def _stored_nbi_article(results: object) -> dict | None:
    if not isinstance(results, list):
        return None
    for result in results:
        if not isinstance(result, dict):
            continue
        if (
            result.get("source_type") == "CGFP_SNAPSHOT"
            and str(result.get("source_id") or "").endswith(":L712-12")
            and result.get("content_kind") == "FULL_TEXT"
            and isinstance(result.get("citation_integrity"), dict)
            and result["citation_integrity"].get("valid") is True
            and "nouvelle bonification indiciaire" in str(result.get("full_text") or "").casefold()
        ):
            return result
    return None


async def answer_short_nbi_definition(
    *, question: str, public_service: str, effective_date: date,
    request_id: str, conn: object, legifrance_connector: object,
    timeout_seconds: float = FAST_DEFINITION_MAX_WAIT_SECONDS,
) -> AskResponse | None:
    if not is_short_nbi_definition(question, public_service=public_service):
        return None

    tasks: dict[str, asyncio.Task] = {}
    if getattr(legifrance_connector, "configured", False):
        tasks["piste"] = asyncio.create_task(
            legifrance_connector.search_code_articles("article L712-12", effective_date),
            name="juris-definition-piste",
        )
    if conn is not None:
        tasks["neon"] = asyncio.create_task(
            search_legal_corpus(
                conn, "nouvelle bonification indiciaire", effective_date, limit=12
            ),
            name="juris-definition-neon",
        )

    outcomes: dict[str, object] = {}
    if tasks:
        try:
            pending = set(tasks.values())
            deadline = asyncio.get_running_loop().time() + max(0.01, timeout_seconds)
            while pending:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                completed, pending = await asyncio.wait(
                    pending, timeout=remaining,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for name, task in tasks.items():
                    if task in completed:
                        try:
                            outcomes[name] = task.result()
                        except Exception as exc:
                            logger.warning(
                                "JURIS_FAST_DEFINITION_SOURCE_FAILED source=%s error_type=%s",
                                name, type(exc).__name__,
                            )
                # A date-verified official article is sufficient for this
                # narrow definition. Do not wait for a slower local copy.
                if _official_nbi_article(outcomes.get("piste")) is not None:
                    break
                if not completed:
                    break
            for name, task in tasks.items():
                if task in pending and _official_nbi_article(outcomes.get("piste")) is None:
                    logger.warning("JURIS_FAST_DEFINITION_SOURCE_TIMEOUT source=%s", name)
        finally:
            # Also cancel outstanding subtasks if the outer 65s deadline
            # cancels this coroutine; do not leak requests or database work.
            for task in tasks.values():
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks.values(), return_exceptions=True)

    official = _official_nbi_article(outcomes.get("piste"))
    stored = _stored_nbi_article(outcomes.get("neon"))
    snapshot = get_cgfp_article("L712-12") if official is None and stored is None else None
    snapshot_text = str((snapshot or {}).get("text") or "")
    snapshot_available = "nouvelle bonification indiciaire" in snapshot_text.casefold()

    if official is None and stored is None and not snapshot_available:
        return AskResponse(
            request_id=request_id, verification_status="NON_VERIFIE",
            answer=(
                "Les sources n'ont pas pu être consultées dans le délai de cette demande. "
                "Je ne peux pas confirmer la définition juridique de la NBI pour le moment."
            ),
            sources=[],
            missing_information=["Consultation des sources officielles et locales indisponible."],
        )

    # Only the official article upgrades the answer to live-verified status.
    is_live = official is not None
    answer = (
        "La **NBI** (nouvelle bonification indiciaire) est un **complément de "
        "rémunération exprimé en points d'indice majoré**. Elle est attachée à "
        "certains emplois de fonctionnaires qui comportent une responsabilité "
        "ou une technicité particulière. Elle ne s'applique donc pas "
        "automatiquement à tous les agents : les fonctions ouvrant droit à "
        "la NBI et les conditions d'attribution sont précisées par les textes réglementaires."
    )
    if is_live:
        source_id = str(official["source_id"])
        answer += (
            "\n\n**Fondement :** article L712-12 du Code général de la fonction "
            f"publique, consulté pour le {effective_date:%d/%m/%Y}. "
            f"[source:{source_id}]"
        )
        return AskResponse(
            request_id=request_id,
            verification_status="VERIFIE",
            answer=answer,
            sources=[{
                "source_type": "LEGIFRANCE_API",
                "source_id": source_id,
                "article": "L712-12",
                "title": official.get("title") or "CGFP — article L712-12",
                "source_status": "OFFICIAL_API_RESPONSE",
                "official_source": True,
                "version_status": "IN_FORCE_ON_REQUESTED_DATE",
                "requested_effective_date": effective_date.isoformat(),
                "excerpt": str(official.get("text") or "")[:1300],
                "source_url": "https://www.legifrance.gouv.fr/",
                "citation_integrity": {
                    "valid": True,
                    "verification_scope": "PISTE_CODE_DATE_ID_AND_FULL_TEXT",
                },
            }],
            missing_information=[],
        )

    if stored is not None:
        source_id = corpus_version_citation_id(stored.get("source_id"), stored.get("version_id"))
        excerpt = str(stored.get("excerpt") or "")[:1300]
        title = str(stored.get("title") or "CGFP — article L712-12")
    else:
        source_id = str((snapshot or {}).get("source_id") or "CGFP_SNAPSHOT") + ":L712-12"
        excerpt = snapshot_text[:1300]
        title = "CGFP — article L712-12 (copie documentaire)"
    answer += (
        "\n\n**Source documentaire :** article L712-12 du CGFP, "
        f"copie locale non vérifiée en temps réel sur Légifrance. [source:{source_id}]"
        "\n\n*La version en vigueur et les conditions applicables doivent "
        "être confirmées dans les textes officiels avant toute décision individuelle.*"
    )
    return AskResponse(
        request_id=request_id,
        verification_status="NON_VERIFIE",
        answer=answer,
        sources=[{
            "source_type": "CGFP_SNAPSHOT",
            "source_id": source_id,
            "article": "L712-12",
            "title": title,
            "source_status": "IMPORTED_UNVERIFIED",
            "official_source": False,
            "excerpt": excerpt,
            "citation_integrity": {
                "valid": stored is not None,
                "verification_scope": "LOCAL_CGFP_COPY_NOT_LIVE_VERIFIED",
            },
        }],
        missing_information=[
            "La version en vigueur de l'article L712-12 n'a pas été confirmée par l'API PISTE."
        ],
    )
