"""Faithful dossier assembly from an authenticated user's legal conversation."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any

EMPLOYER_LABELS = {
    "NATIONAL": "National / non précisé",
    "VILLE_SAINT_ETIENNE": "Ville de Saint-Étienne",
    "SAINT_ETIENNE_METROPOLE": "Saint-Étienne Métropole",
}


def _metadata(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def _stored_public_passage(source: dict) -> str | None:
    """Expose recorded public evidence, never re-certify a stored claim.

    The server-generated anchor must agree with the saved source version,
    hash and displayed excerpt length. Full text is not loaded by dossiers.
    """
    anchor = source.get("evidence_anchor")
    integrity = source.get("citation_integrity")
    quote = source.get("excerpt")
    version = source.get("version_id")
    digest = source.get("text_sha256")
    if (
        source.get("source_type") not in {"LEGIFRANCE_LEGI", "OTHER_OFFICIAL"}
        or source.get("source_status") != "OFFICIAL_XML_IMPORTED"
        or source.get("content_kind") != "FULL_TEXT"
        or source.get("claim_eligible") is False
        or source.get("private_test_only") is True
        or source.get("reference_role") == "FOUNDER_PRIVATE_DOCUMENTARY_ONLY"
        or not isinstance(integrity, dict)
        or integrity.get("valid") is not True
        or integrity.get("text_hash_verified") is not True
        or not isinstance(anchor, dict)
        or anchor.get("status") != "LITERAL_ANCHOR"
        or anchor.get("scope") != "DISPLAYED_EXCERPT_IN_STORED_TEXT"
        or anchor.get("offset_unit") != "UNICODE_CODE_POINT"
        or not isinstance(version, str)
        or not re.fullmatch(r"[A-Za-z0-9._:-]{1,200}", version)
        or anchor.get("version_id") != version
        or not isinstance(digest, str)
        or not re.fullmatch(r"[a-fA-F0-9]{64}", digest)
        or anchor.get("text_sha256") != digest.lower()
        or not isinstance(quote, str)
        or not 12 <= len(quote) <= 2000
    ):
        return None
    spans = anchor.get("spans")
    if not isinstance(spans, list) or len(spans) != 1 or not isinstance(spans[0], dict):
        return None
    start, end = spans[0].get("start"), spans[0].get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= 1_000_000 or end - start != len(quote):
        return None
    return (
        f"    Extrait public enregistré (non revérifié) : « {quote} »\n"
        f"    Repère dans la version {version} : caractères {start} à {end} (fin exclue)."
    )


def _declared_date(value: Any) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _chronology_date_label(meta: dict) -> str:
    exact = _declared_date(meta.get("facts_date"))
    start = _declared_date(meta.get("facts_start_date"))
    end = _declared_date(meta.get("facts_end_date"))
    ongoing = meta.get("situation_ongoing") is True
    if not (start or end or ongoing):
        return f"date des faits déclarée : {exact or 'non précisée'}"
    if ongoing and (end or (exact and not start)):
        return "dates des faits déclarées incohérentes, à clarifier avec l’agent"
    start = start or exact
    if start and end and start > end:
        return "dates des faits déclarées incohérentes, à clarifier avec l’agent"
    if ongoing:
        label = f"période déclarée en cours, début : {start or 'non précisé'}"
    else:
        label = f"période des faits déclarée : début {start or 'non précisé'}, fin {end or 'non précisée'}"
    if exact and exact not in (start, end):
        label += f" ; date également renseignée : {exact}"
    return label


def _recorded_status(meta: dict) -> str:
    status = meta.get("legal_verification_status", meta.get("verification_status"))
    if isinstance(status, str) and status in {"VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL", "NON_VERIFIE"}:
        return status
    return "NON_VERIFIE"


# Editable working notes. Generated citations and the original analyses remain separate.
WORKSHEET_FIELDS = ("evidence_comparison", "defense_matrix", "working_draft")


def with_union_worksheets(content: dict, enabled: bool, *, evidence=(), arguments=()) -> dict:
    if not enabled or content.get("status") not in {"BROUILLON_A_VALIDER", "EN_REVISION"}:
        return content
    result = dict(content)
    result.setdefault("evidence_comparison", "\n".join((
        "Point contesté et auteur de la déclaration ou de l’accusation :",
        "Pièce A et pièce B — pour chacune, indiquer la date, la page et le passage :",
        "Ce que les pièces confirment, contredisent ou laissent indéterminé :",
        "Original ou précision à demander :",
        *evidence,
    )))
    result.setdefault("defense_matrix", "\n".join((
        "Moyen à examiner (procédure, erreur de droit, matérialité des faits ou proportionnalité) :",
        "Faits établis sur pièces, déclarations et accusations à distinguer :",
        "Texte applicable à la date des faits et conditions restant à vérifier :",
        "Décisions favorables ou défavorables — références, ressemblances et différences de fait :",
        "Argument de l’agent, objection possible de l’administration et réponse étayée :",
        "Pièces manquantes et décision du représentant sur ce moyen :",
        *arguments,
    )))
    result.setdefault("working_draft", "")
    return result


def dossier_followups(content: dict) -> list[dict]:
    """Only stock questions leave this view; edits and exhibits stay in the dossier."""
    if content.get("status") not in {"BROUILLON_A_VALIDER", "EN_REVISION"}:
        return []
    steps = []
    if content.get("points_to_verify"):
        steps.append(("Revoir les pièces manquantes",
                      "À partir de nos échanges, quelle pièce ou précision serait la plus utile maintenant, et pourquoi ?"))
    if content.get("legal_analyses"):
        steps.append(("Examiner la défense",
                      ("Dans cette affaire, quel moyen peut-on étayer et quelle objection pourrait-on lui opposer ? "
                      "Distingue les faits rapportés, les éléments à prouver et les sources vérifiées.")))
        steps.append(("Vérifier la procédure et les délais",
                      ("Dans cette affaire, quels actes, dates de notification et pièces faut-il vérifier "
                       "pour contrôler la procédure et les délais ? Cite les règles effectivement établies "
                       "et ne calcule aucun délai si son point de départ est incertain.")))
        steps.append(("Comparer les jurisprudences",
                      ("Recherche les décisions administratives pertinentes pour cette affaire, y compris celles "
                       "qui pourraient contredire notre argumentaire. Explique leurs ressemblances et différences "
                       "de fait, sans inventer de décision ni déduire une issue certaine.")))
    steps.append(("Préparer un écrit",
                  ("À partir de notre discussion, aide-moi à préparer un projet de courrier ou d’observations. "
                  "Laisse les faits incertains, le destinataire et les délais non vérifiés à compléter.")))
    return [{"label": label, "question": question} for label, question in steps]


def _bounded_review_blocks(blocks: list[str], *, limit: int, notice: str) -> str:
    """Keep complete declared facts and visibly signal omissions."""
    if not blocks:
        return ""
    full = "\n\n".join(blocks)
    if len(full) <= limit:
        return full
    selected = []
    used = 0
    for block in blocks:
        if used + len(block) + 2 + len(notice) > limit:
            break
        selected.append(block)
        used += len(block) + 2
    return "\n\n".join([*selected, notice])


def _review_fields(messages: list[dict], *, evidence: list[str], arguments: list[str]) -> tuple[str, str]:
    """Build a bounded review ledger from the same owner-scoped messages.

    Inspired by Claude for Legal chronology/claim charts and LQ.AI provenance.
    This is a citation inventory, not evidence validation or a legal strategy.
    The facts date is user-declared; the message timestamp is not an event date.
    """
    chronology = []
    ledger = [
        "REGISTRE DE RELECTURE — brouillon, liens déclarés dans les échanges, non revérifiés.",
        "Aucune pièce n'est incorporée automatiquement. Vérifier les passages et rattacher les pièces utiles.",
    ]
    user_index = 0
    assistant_index = 0
    for message in messages:
        meta = _metadata(message.get("metadata"))
        text = str(message.get("content") or "").strip()
        if not text:
            continue
        if message.get("role") == "user":
            user_index += 1
            stamp = str(message.get("created_at") or "non renseigné")
            chronology.append(
                f"Échange {user_index} — {_chronology_date_label(meta)} ; "
                f"date du message (pas celle des faits) : {stamp}.\n"
                f"Éléments rapportés, non constatés : {text}"
            )
        elif message.get("role") == "assistant":
            assistant_index += 1
            status = _recorded_status(meta)
            ledger.append(
                f"Analyse {assistant_index} / dernier échange utilisateur {user_index or 'non identifié'} "
                f"— statut enregistré : {status}."
            )
            # Resolve only against the sources saved with THIS response.
            # Do not silently substitute a reference from another turn.
            saved = meta.get("sources")
            by_id = {}
            for source in saved if isinstance(saved, list) else []:
                if isinstance(source, dict) and isinstance(source.get("source_id"), str):
                    by_id.setdefault(source["source_id"], []).append(source)
            cited = list(dict.fromkeys(re.findall(r"\[source:([A-Za-z0-9._:-]{1,200})\]", text)))
            if not cited:
                ledger.append("  Aucun marqueur de citation explicite repéré dans cette analyse.")
            for identifier in cited:
                candidates = by_id.get(identifier, [])
                if not candidates:
                    ledger.append(f"  {identifier} — référence absente des sources de cette analyse ; à retrouver.")
                elif len(candidates) != 1:
                    ledger.append(f"  {identifier} — plusieurs enregistrements ; identité à désambiguïser.")
                else:
                    source = candidates[0]
                    if source.get("source_type") in {"PERSONAL_DOCUMENT", "LOCAL_DOCUMENT", "LOCAL_COLLECTIVITY_DOCUMENT"}:
                        extraction = source.get("extraction_status")
                        extraction_label = (
                            extraction if extraction in ("EXTRACTED", "OCR_EXTRACTED", "OCR_FAILED",
                                "PARTIAL_OCR_LIMIT", "PARTIAL_OCR_UNAVAILABLE") else "non renseigné"
                        )
                        if len(evidence) < 12:
                            evidence.append(f"Pièce citée à retrouver dans l’analyse {assistant_index} · {identifier} · {extraction_label}.")
                        ledger.append(
                            f"  {identifier} — pièce documentaire citée dans cette analyse ; "
                            f"extraction enregistrée : {extraction_label}. "
                            "Rattachement factuel à confirmer sur l'original ; ne vaut pas validation "
                            "des faits ni preuve autonome d'une règle de droit."
                        )
                        continue
                    version = source.get("version_id") or source.get("source_version_id")
                    version_label = (
                        version if isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,200}", version)
                        else "non renseignée"
                    )
                    temporal = source.get("temporal_status")
                    temporal_label = (
                        temporal if isinstance(temporal, str) and re.fullmatch(r"[A-Z_]{1,80}", temporal)
                        else "non renseigné"
                    )
                    ledger.append(
                        f"  {identifier} — référence retrouvée dans les métadonnées ; version : {version_label} ; "
                        f"statut temporel enregistré : {temporal_label}. Appui de l'argument à vérifier."
                    )
            # The internal index refers to the original stored answer, not the
            # stripped display string or a previous turn. Never infer objections.
            raw_answer = str(message.get("content") or "")
            links = meta.get("claim_review_links")
            if status in {"VERIFIE", "PARTIELLEMENT_VERIFIE", "CONDITIONNEL"} and isinstance(links, list):
                for link in links[:12]:
                    if not isinstance(link, dict):
                        continue
                    start, end = link.get("start"), link.get("end")
                    ids = link.get("source_ids")
                    if (
                        type(start) is not int or type(end) is not int
                        or not 0 <= start < end <= len(raw_answer) or end - start > 2400
                        or not isinstance(ids, list) or not 1 <= len(ids) <= 12
                        or not all(isinstance(ref, str) and len(by_id.get(ref, [])) == 1 for ref in ids)
                    ):
                        continue
                    proposition = raw_answer[start:end]
                    markers = re.findall(r"\[source:([A-Za-z0-9._:-]{1,200})\]", proposition)
                    if markers != ids or len(set(ids)) != len(ids):
                        continue
                    # Keep each proposition, its references and qualifications
                    # together when applying the dossier's storage limit.
                    block = [
                        "  Proposition issue de la réponse : " + proposition,
                        "    Références de cette réponse : " + ", ".join(ids),
                        "    Passage affiché associé à la proposition principale : "
                        + ("oui, selon l'index enregistré." if link.get("displayed_excerpt_matches_quote") is True
                           else "non confirmé ; retrouver le passage exact."),
                    ]
                    if link.get("displayed_excerpt_matches_quote") is True:
                        passage = _stored_public_passage(by_id[ids[0]][0])
                        if passage:
                            block.append(passage)
                    role = link.get("defense_role")
                    labels = {
                        "MOYEN": "moyen de défense à examiner",
                        "OBJECTION_POSSIBLE": "objection éventuelle, non attribuée à l’administration",
                        "REPONSE_POSSIBLE": "réponse envisageable à instruire",
                    }
                    if isinstance(role, str) and role in labels:
                        leading = len(raw_answer) - len(raw_answer.lstrip())
                        if len(arguments) < 12 and start >= leading:
                            arguments.append(
                                f"Analyse {assistant_index} · {status} · {labels[role]} · "
                                f"voir la proposition citant {ids[0]} (caractères {start - leading} à {end - leading} de la réponse)."
                            )
                        block.append("    Fonction argumentative proposée : " + labels[role]
                                     + ". Ne vaut pas validation de la stratégie.")
                    condition_span = link.get("condition_span")
                    if isinstance(condition_span, dict):
                        cond_start, cond_end = condition_span.get("start"), condition_span.get("end")
                        if (
                            type(cond_start) is int and type(cond_end) is int
                            and start <= cond_start < cond_end <= end
                            and 6 <= cond_end - cond_start <= 350
                            and raw_answer[start:cond_start] in (
                                "Hypothèse conditionnelle — Si ",
                                "Moyen de défense à examiner — Hypothèse conditionnelle — Si ",
                                "Objection éventuelle (non attribuée à l’administration) — Hypothèse conditionnelle — Si ",
                                "Réponse envisageable à une objection — Hypothèse conditionnelle — Si ",
                            )
                            and raw_answer[cond_end:cond_end + 2] == ", "
                            and all(marker not in raw_answer[cond_start:cond_end]
                                    for marker in ("\r", "\n", "[source:"))
                        ):
                            block.append(
                                "    Condition explicite à confronter aux pièces originales : "
                                + raw_answer[cond_start:cond_end]
                                + ". Réalisation non établie par ce registre."
                            )
                    block.append("    Faits à établir et objections éventuelles : à instruire, aucune conclusion nouvelle.")
                    ledger.append("\n".join(block))
            missing = meta.get("missing_information")
            for item in missing if isinstance(missing, list) else []:
                if isinstance(item, str) and item.strip():
                    ledger.append("  À vérifier : " + item.strip())
    # Existing editable fields have strict size budgets. Never cut a citation
    # or a user's reported fact mid-sentence to fit them.
    chronology_text = _bounded_review_blocks(
        chronology, limit=20_000,
        notice="Chronologie incomplète : limite de taille atteinte. Consulter les échanges conservés pour les faits et dates déclarés restants.",
    )
    selected = []
    used = 0
    for line in ledger:
        if used + len(line) + 1 > 9_750:
            selected.append("Registre incomplet : limite de taille atteinte. Consulter les échanges conservés.")
            break
        selected.append(line)
        used += len(line) + 1
    return chronology_text, "\n".join(selected)


def build_dossier_content(conversation: dict, messages: list[dict], *, structured_review: bool = False,
                         union_workspace: bool = False) -> dict:
    """Build a structured draft; do not invent or silently synthesize legal facts."""
    facts, analyses, questions, sources, missing = [], [], [], [], []
    source_numbers = {}
    employers, dates = [], []
    for message in messages:
        meta = _metadata(message.get("metadata"))
        if message.get("role") == "user":
            text = str(message.get("content") or "").strip()
            if text:
                questions.append(text)
                created_at = str(message.get("created_at") or "")
                facts.append((created_at, text))
            if meta.get("employer"):
                employers.append(meta["employer"])
            if meta.get("facts_date"):
                dates.append(str(meta["facts_date"]))
        elif message.get("role") == "assistant":
            answer = str(message.get("content") or "").strip()
            references = []
            for item in meta.get("sources", []) if isinstance(meta.get("sources"), list) else []:
                if not isinstance(item, dict) or not any(item.get(k) for k in ("source_id", "official_url", "title")):
                    continue
                # A reference may carry a different version, passage or temporal
                # reservation in a later turn. Only identical snapshots can share a number.
                key = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
                if key not in source_numbers:
                    sources.append(item)
                    source_numbers[key] = len(sources)
                number = source_numbers[key]
                if number not in references:
                    references.append(number)
            if answer:
                analyses.append({
                    "verification_status": _recorded_status(meta),
                    "answer": answer,
                    "created_at": str(message.get("created_at") or ""),
                    "source_numbers": references,
                })
            for item in meta.get("missing_information", []) if isinstance(meta.get("missing_information"), list) else []:
                text = str(item).strip()
                if text and text not in missing:
                    missing.append(text)
    employer = next((EMPLOYER_LABELS.get(x, x) for x in reversed(employers)), "Non précisé")
    facts_dates = list(dict.fromkeys(dates))
    title = str(conversation.get("title") or "Dossier juridique").strip()[:160]
    content = {
        "schema_version": 1,
        "status": "BROUILLON_A_VALIDER",
        "title": title,
        "employer": employer,
        "facts_dates": facts_dates,
        "objective": "À préciser par l'utilisateur.",
        "facts_summary": "\n\n".join(f"Échange {i + 1}" + (f" ({stamp})" if stamp else "") + f" — {q}" for i, (stamp, q) in enumerate(facts)),
        "chronology": "\n".join(f"{i + 1}. " + (f"{stamp} — " if stamp else "") + q for i, (stamp, q) in enumerate(facts)),
        "questions": questions,
        "legal_analyses": analyses,
        "legal_sources": sources,
        "instance_preparation": "",
        "documents_and_evidence": "Aucune pièce jointe n'est automatiquement incorporée. Ajouter ici les références des pièces utiles, sans données personnelles excessives.",
        "points_to_verify": missing,
        "conclusion": "Conclusion à établir après vérification des faits, des textes applicables et des pièces du dossier.",
        "action_plan": "À compléter après validation par un référent compétent.",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "conversation_message_count": len(messages),
        "warning": "Document de travail constitué à partir des échanges. Il ne vaut ni validation juridique ni constatation des faits. Les réponses antérieures ne remplacent pas les sources officielles. Vérifier chaque référence et compléter les pièces manquantes.",
    }
    evidence, arguments = [], []
    if structured_review or union_workspace:
        chronology, ledger = _review_fields(messages, evidence=evidence, arguments=arguments)
        if chronology:
            content["chronology"] = chronology
        content["facts_summary"] = _bounded_review_blocks(
            [
                f"Échange {i + 1}" + (f" ({stamp})" if stamp else "") + f" — {question}"
                for i, (stamp, question) in enumerate(facts)
            ],
            limit=20_000,
            notice="Résumé incomplet : limite de taille atteinte. Consulter les échanges conservés pour les déclarations restantes.",
        )
        content["documents_and_evidence"] = ledger
        # The existing editable action plan becomes a practical review queue.
        # Missing information was reported by the recorded analyses, not
        # newly inferred; it may already have been resolved in a later turn.
        if missing:
            steps = [
                "Plan de travail syndical — à valider et à actualiser avec l'agent.",
                "Points signalés au cours des analyses (vérifier s'ils ont déjà été résolus) :",
            ]
            used = sum(len(line) + 1 for line in steps)
            for index, item in enumerate(missing, 1):
                line = f"{index}. À vérifier : {item}"
                if used + len(line) + 1 > 9500:
                    steps.append("Liste incomplète : consulter les points à vérifier et les échanges conservés.")
                    break
                steps.append(line)
                used += len(line) + 1
            steps.append("Avant toute démarche, confirmer les faits, les pièces, les textes applicables et les délais avec le référent compétent.")
            content["action_plan"] = "\n".join(steps)
    return with_union_worksheets(content, union_workspace, evidence=evidence, arguments=arguments)


def refresh_dossier_content(stored: dict, current: dict) -> dict:
    """Append conversation-derived records only; never replace editable notes.

    Fail closed if saved records are no longer an exact prefix of the current
    owner-scoped conversation. No new legal validation or fact inference.
    """
    if stored.get("status") not in {"BROUILLON_A_VALIDER", "EN_REVISION"}:
        raise ValueError("Rouvrez le dossier avant de l’actualiser.")
    previous_count = stored.get("conversation_message_count")
    current_count = current.get("conversation_message_count")
    if (
        type(previous_count) is not int or type(current_count) is not int
        or not 0 <= previous_count <= current_count
    ):
        raise ValueError("Historique du dossier incompatible avec les échanges actuels.")
    refreshed = dict(stored)
    for field in ("questions", "legal_analyses", "legal_sources", "facts_dates", "points_to_verify"):
        old = stored.get(field, [])
        new = current.get(field, [])
        if (
            not isinstance(old, list) or not isinstance(new, list)
            or new[:len(old)] != old
            or (previous_count == current_count and old != new)
        ):
            raise ValueError("Historique du dossier incompatible avec les échanges actuels.")
        refreshed[field] = new
    if previous_count == current_count:
        return stored
    refreshed.setdefault("initial_question_count", len(stored.get("questions", [])))
    refreshed["conversation_message_count"] = current_count
    notice = (
        "Les échanges et références ont été actualisés. Les notes de travail, "
        "la chronologie, les fiches et les conclusions restent à relire et à compléter manuellement."
    )
    warning = str(stored.get("warning") or "")
    if notice not in warning:
        refreshed["warning"] = (warning + " " + notice).strip()
    return validate_dossier_content(refreshed)


def validate_dossier_content(content: Any) -> dict:
    if not isinstance(content, dict):
        raise ValueError("Le contenu du dossier doit être un objet JSON.")
    allowed = {"schema_version", "status", "title", "employer", "facts_dates", "objective", "facts_summary",
               "chronology", "questions", "legal_analyses", "legal_sources", "instance_preparation", "documents_and_evidence",
               "points_to_verify", "conclusion", "action_plan", "generated_at", "conversation_message_count", "initial_question_count", "warning"}
    allowed.update(WORKSHEET_FIELDS)
    clean = {k: v for k, v in content.items() if k in allowed}
    for key, limit in {"title": 160, "employer": 180, "objective": 5000, "facts_summary": 20000,
                       "chronology": 20000, "instance_preparation": 20000, "documents_and_evidence": 10000, "conclusion": 10000,
                       "action_plan": 10000, **dict.fromkeys(WORKSHEET_FIELDS, 10000)}.items():
        value = clean.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Champ {key} invalide ou trop long (maximum {limit} caractères).")
    if clean.get("status") not in {"BROUILLON_A_VALIDER", "EN_REVISION", "VALIDE_HUMAINEMENT", "CLOTURE"}:
        raise ValueError("Statut de dossier invalide.")
    for key in ("facts_dates", "questions", "legal_analyses", "legal_sources", "points_to_verify"):
        if not isinstance(clean.get(key, []), list) or len(clean.get(key, [])) > 200:
            raise ValueError(f"Champ {key} invalide.")
    if len(json.dumps(clean, ensure_ascii=False, default=str)) > 200_000:
        raise ValueError("Le dossier dépasse la taille maximale autorisée.")
    return clean
