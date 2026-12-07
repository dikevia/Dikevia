"""Render previously admitted evidence without inventing legal assertions.

This module does not select or authenticate sources. The caller must pass the
existing verified documentary pool or clearly identified documentary leads.
"""
from __future__ import annotations

from datetime import date
import re


def _iso(value) -> str:
    if isinstance(value, date):
        return value.isoformat()[:10]
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def render_documentary_evidence(source: dict, *, verified_version: bool = False) -> str:
    """Distinguish a verified text from a verified individual entitlement."""
    title = " ".join(str(source.get("title") or "Source documentaire").split())[:250]
    ref = str(source.get("article") or source.get("official_number") or "")
    if ref and ref not in title:
        title += " — réf. " + ref
    dates = []
    requested = _iso(source.get("requested_effective_date")) or _iso(source.get("effective_date_requested"))
    valid_from, valid_to = _iso(source.get("valid_from")), _iso(source.get("valid_to"))
    if requested:
        dates.append("date recherchée : " + requested)
    if valid_from:
        dates.append("début de version : " + valid_from)
    if valid_to and valid_to != "2999-01-01":
        dates.append("fin enregistrée : " + valid_to)
    excerpt = source.get("excerpt")
    integrity = source.get("citation_integrity") or {}
    established = bool(verified_version and isinstance(excerpt, str) and excerpt.strip()
                       and isinstance(integrity, dict) and integrity.get("valid") is True
                       and bool(requested or valid_from)
                       and source.get("version_status") not in {"REPEALED", "NOT_IN_FORCE", "ABROGATED"}
                       and source.get("temporal_status") in {"IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE",
                                                            "VERSION_RETRIEVED_AT_REQUESTED_DATE"})
    label = "ÉTABLI — passage et version contrôlés" if established else "À VÉRIFIER — portée ou version non établie"
    lines = [f"• [{label}] {title}"]
    lines.append("  " + (" ; ".join(dates) if dates else "Date de version non confirmée."))
    if isinstance(excerpt, str) and excerpt.strip():
        identifier = str(source.get("source_id") or "")
        marker = f" [source:{identifier}]" if established and re.fullmatch(r"[A-Za-z0-9._:-]+", identifier) else ""
        lines.append("  « " + excerpt + " »" + marker
                     + (" (passage tronqué ; consulter le texte complet)" if source.get("excerpt_truncated") else ""))
    if established:
        lines.append("  CONDITIONNEL — vérifier les conditions du texte et les pièces de la situation.")
    return "\n".join(lines)
