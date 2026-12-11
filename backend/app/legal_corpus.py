"""Stockage, historisation et recherche du corpus juridique national JURIS.

Les documents sont des sources publiques communes à tous les tenants. Les imports
conservent les identifiants de la source, les dates, le statut et le texte réellement
récupéré. Les champs absents restent NULL/UNKNOWN : aucune métadonnée n'est inventée.
"""
from __future__ import annotations

import hashlib
import json
import html
import re
from datetime import date
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from .dila_legi import ARCHIVE_BASE, ARCHIVE_NAME, METHOD as LEGI_METHOD, SOURCE_KEY as LEGI_SOURCE_KEY
from .legal_topic_registry import DISABILITY_WORKPLACE_TOPIC, normalize_administrative_acronyms

CHUNK_SIZE = 4200
CHUNK_OVERLAP = 300

# Corpus identity only. Version/date/scope admissibility remains downstream.
_RETRIEVAL_FAMILY_SQL = """CASE
    WHEN d.source_type = 'CGFP_SNAPSHOT' OR (
        d.document_kind IN ('CODE','LAW','ORDONNANCE','DECREE','ORDER','JOURNAL_OFFICIEL')
        AND d.source_type IN ('LEGIFRANCE_LEGI','LEGIFRANCE_LODA','LEGIFRANCE_JORF','OTHER_OFFICIAL'))
      THEN 'NORMATIVE'
    WHEN d.document_kind = 'ADMIN_CASELAW' THEN 'CASELAW'
    ELSE 'DOCUMENTARY'
END"""



def dila_legi_provenance_verified(payload: dict, version_id: str | None) -> bool:
    archive = str(payload.get("archive_url") or "")
    return bool(
        re.fullmatch(r"LEGIARTI\d{12}", str(version_id or ""))
        and payload.get("import_method") == LEGI_METHOD
        and archive.startswith(ARCHIVE_BASE)
        and ARCHIVE_NAME.fullmatch(archive.removeprefix(ARCHIVE_BASE))
        and str(payload.get("member") or "").endswith(f"/{version_id}.xml")
        and re.fullmatch(r"[a-f\d]{64}", str(payload.get("xml_sha256") or ""))
        and re.fullmatch(r"[a-f\d]{64}", str(payload.get("archive_sha256") or ""))
    )


def is_verified_stored_normative_text(source: dict) -> bool:
    """Authenticate an official stored text independently of temporal applicability."""
    identifier_prefix = {"LEGIFRANCE_LEGI": "LEGIARTI", "LEGIFRANCE_LODA": "LEGITEXT"}.get(
        source.get("source_type"),
    )
    integrity = source.get("citation_integrity") or {}
    return bool(
        identifier_prefix
        and re.fullmatch(identifier_prefix + r"\d{12}", str(source.get("source_version_id") or ""))
        and isinstance(integrity, dict)
        and source.get("source_key") in {"LEGIFRANCE_PISTE", LEGI_SOURCE_KEY}
        and (
            source.get("source_key") != LEGI_SOURCE_KEY
            or integrity.get("dila_legi_provenance_verified") is True
        )
        and source.get("source_registry_status") == "VERIFIED"
        and source.get("source_full_text_ingestion_allowed") is True
        and source.get("document_kind") in {"CODE", "LAW", "ORDONNANCE", "DECREE", "ORDER"}
        and source.get("official_source") is True
        and source.get("content_kind") == "FULL_TEXT"
        and integrity.get("verification_scope") == "SOURCE_ID_AND_STORED_VERSION"
        and integrity.get("valid") is True
        and integrity.get("text_hash_verified") is True
    )


def is_verified_stored_normative_version(source: dict) -> bool:
    """Authenticate the stored text and independently establish its dated applicability."""
    return bool(
        is_verified_stored_normative_text(source)
        and source.get("version_status") == "IN_FORCE"
        and source.get("temporal_status") in {"IN_FORCE_ON_REQUESTED_DATE", "IN_FORCE_ON_FACTS_DATE"}
    )


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def clean_text(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"</(?:p|div|li|h[1-6]|tr)\s*>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"[ \t\u00a0]+", " ", value)
    value = re.sub(r"\n\s*\n+", "\n\n", value)
    return value.strip()


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = text.strip()
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = text.rfind("\n", start + size // 2, end)
            if boundary > start:
                end = boundary
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _json_mapping(value: Any) -> dict:
    """Decode a stored JSON object once; non-object metadata cannot establish provenance."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return {}
    return value if isinstance(value, dict) else {}


def temporal_status(valid_from: date | None, valid_to: date | None, requested: date,
                    document_kind: str | None = None, signature_date: date | None = None,
                    raw_payload: dict | None = None, version_status: str | None = None,
                    source_version_id: str | None = None) -> str:
    if document_kind == "ADMIN_CASELAW":
        if not signature_date:
            return "TEMPORAL_SCOPE_INCOMPLETE"
        return "DECISION_AVAILABLE_BY_REQUESTED_DATE" if signature_date <= requested else "DECISION_POSTERIOR_TO_REQUESTED_DATE"
    if document_kind in {"CODE", "LAW", "ORDONNANCE", "DECREE", "ORDER"}:
        payload = _json_mapping(raw_payload)
        if payload.get("import_method") == LEGI_METHOD:
            if valid_from and requested < valid_from:
                return "NOT_YET_EFFECTIVE"
            if valid_to and requested > valid_to:
                return "NO_LONGER_IN_FORCE"
            # The sentinel 2999 is not an assurance of future applicability.
            if (
                valid_from and version_status == "IN_FORCE"
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(payload.get("checked_on") or ""))
                and valid_from.isoformat() <= requested.isoformat() <= payload["checked_on"]
                and payload.get("coverage_revoked") is not True
                and dila_legi_provenance_verified(payload, source_version_id)
            ):
                return "IN_FORCE_ON_REQUESTED_DATE"
            return "TEMPORAL_SCOPE_INCOMPLETE"
        # An explicit repeal status always excludes a text from current-law answers.
        # Historical applicability still requires an independently verified version.
        if version_status in {"REPEALED", "NOT_IN_FORCE"}:
            return "NO_LONGER_IN_FORCE"
        if payload.get("temporal_scope") == "CURRENT_CODE_SNAPSHOT":
            return "TEMPORAL_SCOPE_INCOMPLETE"
        imported_for_date = payload.get("requested_date") == requested.isoformat()
        if imported_for_date and version_status == "IN_FORCE":
            return "IN_FORCE_ON_REQUESTED_DATE"
        # A date-filtered LODA search followed by a consultation returning the
        # same official text ID proves which version was retrieved for that date.
        # It does not prove the instrument's separate legal status when metadata
        # omits that status; preserve this weaker, explicit temporal state.
        if (
            imported_for_date
            and version_status == "UNKNOWN"
            and payload.get("date_filter") == "DATE_VERSION"
            and str(payload.get("matching_consulted_id") or "").strip().casefold()
                == str(source_version_id or "").strip().casefold()
            and bool(str(source_version_id or "").strip())
        ):
            return "VERSION_RETRIEVED_AT_REQUESTED_DATE"
    if valid_from and requested < valid_from:
        return "NOT_YET_EFFECTIVE"
    if valid_to and requested > valid_to:
        return "NO_LONGER_IN_FORCE"
    if valid_from and valid_to:
        # For normative instruments, a bounded interval alone is not enough:
        # require an independently verified IN_FORCE version status before
        # presenting the text as applicable on the requested date.
        if document_kind in {"CODE", "LAW", "ORDONNANCE", "DECREE", "ORDER"}:
            if version_status == "IN_FORCE":
                return "IN_FORCE_ON_REQUESTED_DATE"
            return "TEMPORAL_SCOPE_INCOMPLETE"
        return "IN_FORCE_ON_REQUESTED_DATE"
    return "TEMPORAL_SCOPE_INCOMPLETE"


def safe_official_url(value: str | None) -> str | None:
    """Keep HTTPS links only for explicitly trusted public legal/institutional domains."""
    if not value:
        return None
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower().rstrip(".")
    exact_hosts = {
        "www.legifrance.gouv.fr", "legifrance.gouv.fr",
        "opendata.justice-administrative.fr",
        "service-public.gouv.fr", "www.service-public.gouv.fr",
        "lecomarquage.service-public.gouv.fr",
        "data.gouv.fr", "www.data.gouv.fr",
        "cnfpt.fr", "www.cnfpt.fr", "wikiterritorial.cnfpt.fr",
        "cig929394.fr", "www.cig929394.fr",
        "cigversailles.fr", "www.cigversailles.fr",
        # Exact HTTPS hosts of the explicitly selected and approved guidance corpus.
        "cdg35.bzh", "www.cdg35.bzh",
        "uffa.cfdt.fr",
        "interco.cfdt.fr",
        "cfdt-interco31.fr", "www.cfdt-interco31.fr",
        "cfdtinterco35.fr", "www.cfdtinterco35.fr",
        "cgtservicespublics.fr", "www.cgtservicespublics.fr",
        "cgtetat.fr", "www.cgtetat.fr",
        "sante.cgt.fr", "www.sante.cgt.fr",
        "fo-fonctionnaires.fr", "www.fo-fonctionnaires.fr",
        "cftc.fr", "www.cftc.fr", "ledecodeur.cftc.fr",
        "unsa-fp.org", "www.unsa-fp.org",
        "fonctionpublique.solidaires.org",
    }
    is_cdg_domain = bool(re.fullmatch(r"(?:www\.)?cdg\d{2,3}\.fr", host))
    is_gouv_domain = host == "gouv.fr" or host.endswith(".gouv.fr")
    if parsed.scheme == "https" and (host in exact_hosts or is_cdg_domain or is_gouv_domain):
        if parsed.username or parsed.password or parsed.port:
            return None
        return value[:1500]
    return None


def resolve_legal_source_key(item: dict[str, Any]) -> str | None:
    """Resolve and validate a document's source key against its actual source type."""
    source_type = str(item.get("source_type") or "").strip().upper()
    metadata = item.get("raw_metadata") if isinstance(item.get("raw_metadata"), dict) else {}
    source_id = str(metadata.get("source_id") or "").strip().lower()
    resolved: str | None = None

    if source_type == "LEGIFRANCE_LEGI" and metadata.get("import_method") == LEGI_METHOD:
        resolved = LEGI_SOURCE_KEY
    elif source_type in {"LEGIFRANCE_LEGI", "LEGIFRANCE_LODA", "LEGIFRANCE_CETAT", "LEGIFRANCE_JORF"}:
        resolved = "LEGIFRANCE_PISTE"
    elif source_type == "CGFP_SNAPSHOT":
        resolved = "CGFP_SNAPSHOT"
    elif source_type == "SERVICE_PUBLIC_PART":
        resolved = "SERVICE_PUBLIC_DATA"
    elif source_type == "DILA_CIRCULAIRES":
        resolved = "DILA_CIRCULAIRES"
    elif source_type == "OTHER_OFFICIAL" and metadata.get("import_method") == "JUSTICE_ADMINISTRATIVE_OPEN_DATA_XML":
        resolved = "JUSTICE_ADMIN_OPEN_DATA"
    elif source_type == "INSTITUTIONAL_GUIDANCE":
        institutional_sources = {
            "arianeweb": "ARIANEWEB",
            "cdg-35": "CDG35",
            "cdg-44": "CDG44",
            "cdg-59": "CDG59",
            "cdg-69": "CDG69",
            "cig-petite-couronne": "CIG_PETITE_COURONNE",
            "cig-grande-couronne": "CIG_GRANDE_COURONNE",
            "cdg-departements": "CDG_DEPARTMENTS",
            "cnfpt": "CNFPT",
            "wikiterritorial-cnfpt": "CNFPT_WIKITERRITORIAL",
            "dgafp": "DGAFP",
            "dgafp-circulaires": "DGAFP_CIRCULAIRES",
            "dgafp-documents-opposables": "DGAFP_DOCUMENTS_OPPOSABLES",
            "dgafp-vigie": "DGAFP_VIGIE",
            "dgcl": "DGCL",
            "info-gouv": "INFO_GOUV",
            "cfdt-interco": "CFDT_INTERCO",
            "cfdt-fonctions-publiques": "CFDT_UFFA",
            "cftc-fonction-publique": "CFTC_FONCTION_PUBLIQUE",
            "cgt-fonction-publique": "CGT_FONCTION_PUBLIQUE",
            "fo-fonction-publique": "FO_FONCTION_PUBLIQUE",
            "solidaires-fonction-publique": "SOLIDAIRES_FONCTION_PUBLIQUE",
            "unsa-fonction-publique": "UNSA_FONCTION_PUBLIQUE",
            "landot": "LANDOT",
            "gazette": "GAZETTE_COMMUNES",
            "gazette-des-communes": "GAZETTE_COMMUNES",
            "localtis": "LOCALtis",
            "weka": "WEKA",
            "dalloz": "DALLOZ",
            "lexisnexis": "LEXISNEXIS",
            "delibia": "DELIBIA",
            "communia": "COMMUNIA",
            "kolectivia": "KOLECTIVIA",
        }
        resolved = institutional_sources.get(source_id)

    explicit = item.get("source_key")
    if isinstance(explicit, str) and explicit.strip():
        if resolved is None or explicit.strip() != resolved:
            raise ValueError("Clé de provenance incohérente avec le type et l'identité de la source.")
    return resolved


async def upsert_legal_document(conn, item: dict[str, Any], *, private_test_only: bool = False) -> dict[str, Any]:
    required = ("source_type", "source_id", "title", "document_kind")
    if any(not isinstance(item.get(k), str) or not item[k].strip() for k in required):
        raise ValueError("Métadonnées minimales de source juridique manquantes.")
    text = clean_text(str(item.get("full_text") or ""))
    text_hash = sha256_text(text) if text else None
    url = safe_official_url(item.get("official_url"))
    metadata = item.get("raw_metadata") if isinstance(item.get("raw_metadata"), dict) else {}
    source_key = resolve_legal_source_key(item)
    if not source_key:
        raise ValueError("Source juridique absente du registre de provenance : import refusé.")
    source_policy = await conn.fetchrow("""
      SELECT metadata_ingestion_allowed,full_text_ingestion_allowed,verification_status
      FROM legal_source_registry WHERE source_key=$1
    """, source_key)
    if not source_policy or not source_policy["metadata_ingestion_allowed"]:
        raise ValueError("La politique du registre interdit l'import des métadonnées de cette source.")
    if text and not source_policy["full_text_ingestion_allowed"]:
        raise ValueError("Le texte intégral de cette source n'est pas autorisé à l'ingestion automatique.")
    if item.get("source_type") == "INSTITUTIONAL_GUIDANCE" and text:
        approved = {"REUSE_APPROVED", "APPROVED"}
        private_test_allowed = (
            private_test_only is True
            and metadata.get("private_test_only") is True
            and metadata.get("reuse_status") == "PRIVATE_TEST_NOT_VERIFIED"
            and metadata.get("source_registry_status") == "CONDITIONAL"
            and item.get("source_status") == "IMPORTED_UNVERIFIED"
        )
        if not private_test_allowed and (
            metadata.get("source_registry_status") not in approved
            or metadata.get("reuse_status") not in approved
        ):
            raise ValueError(
                "Import de contenu institutionnel refusé : la source et la ressource individuelle doivent être explicitement approuvées."
            )
    doc = await conn.fetchrow("""
      INSERT INTO legal_documents(source_type,source_id,source_key,title,document_kind,official_number,jurisdiction,publisher,
        official_url,signature_date,publication_date,status,source_status,raw_metadata,content_sha256,last_seen_at)
      VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14::jsonb,$15,now())
      ON CONFLICT(source_type,source_id) DO UPDATE SET source_key=COALESCE(EXCLUDED.source_key,legal_documents.source_key),
        title=EXCLUDED.title,
        document_kind=EXCLUDED.document_kind,official_number=COALESCE(EXCLUDED.official_number,legal_documents.official_number),
        jurisdiction=COALESCE(EXCLUDED.jurisdiction,legal_documents.jurisdiction),
        publisher=COALESCE(EXCLUDED.publisher,legal_documents.publisher),
        official_url=COALESCE(EXCLUDED.official_url,legal_documents.official_url),
        signature_date=COALESCE(EXCLUDED.signature_date,legal_documents.signature_date),
        publication_date=COALESCE(EXCLUDED.publication_date,legal_documents.publication_date),
        status=CASE WHEN EXCLUDED.status='UNKNOWN' THEN legal_documents.status ELSE EXCLUDED.status END,        source_status=EXCLUDED.source_status,raw_metadata=legal_documents.raw_metadata || EXCLUDED.raw_metadata,
        content_sha256=COALESCE(EXCLUDED.content_sha256,legal_documents.content_sha256),last_seen_at=now()
      RETURNING id
    """, item["source_type"], item["source_id"], resolve_legal_source_key(item), item["title"][:1000], item["document_kind"],
        item.get("official_number"), item.get("jurisdiction"), item.get("publisher"), url,
        item.get("signature_date"), item.get("publication_date"), item.get("status", "UNKNOWN"),
        item.get("source_status", "METADATA_ONLY"), __import__("json").dumps(metadata, ensure_ascii=False), text_hash)
    version_key = str(item.get("version_key") or (text_hash or "metadata-" + str(item.get("source_id"))))[:180]
    version = await conn.fetchrow("""
      INSERT INTO legal_document_versions(document_id,version_key,source_version_id,valid_from,valid_to,
        version_status,full_text,text_sha256,raw_payload)
      VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb)
      ON CONFLICT(document_id,version_key) DO UPDATE SET
        full_text=CASE WHEN EXCLUDED.full_text<>'' THEN EXCLUDED.full_text ELSE legal_document_versions.full_text END,
        source_version_id=COALESCE(EXCLUDED.source_version_id,legal_document_versions.source_version_id),
        text_sha256=COALESCE(EXCLUDED.text_sha256,legal_document_versions.text_sha256),
        valid_from=COALESCE(EXCLUDED.valid_from,legal_document_versions.valid_from),
        valid_to=COALESCE(EXCLUDED.valid_to,legal_document_versions.valid_to),
        version_status=CASE WHEN EXCLUDED.version_status='UNKNOWN' THEN legal_document_versions.version_status ELSE EXCLUDED.version_status END,
        raw_payload=legal_document_versions.raw_payload || EXCLUDED.raw_payload,retrieved_at=now()
      RETURNING id,(full_text<>'') AS has_full_text
    """, doc["id"], version_key, item.get("source_version_id"), item.get("valid_from"), item.get("valid_to"),
        item.get("version_status", "UNKNOWN"), text, text_hash,
        __import__("json").dumps(item.get("raw_version_payload") or {}, ensure_ascii=False))
    # A metadata refresh must not replace an already stored full-text index.
    # This also preserves page anchors maintained by a dedicated importer.
    if not text and version.get("has_full_text"):
        chunk_count = await conn.fetchval(
            "SELECT count(*) FROM legal_chunks WHERE version_id=$1", version["id"],
        )
    else:
        expected = []
        if text and not private_test_only:
            expected = [
                {"ordinal": ordinal, "anchor": item.get("anchor"), "content_kind": "FULL_TEXT", "content": chunk}
                for ordinal, chunk in enumerate(split_text(text))
            ]
        elif not text:
            metadata_text = " — ".join(str(x) for x in (
                item.get("title"), item.get("official_number"), item.get("publisher")
            ) if x)
            if metadata_text:
                expected = [{"ordinal": 0, "anchor": item.get("anchor"),
                             "content_kind": "METADATA", "content": metadata_text[:4000]}]
        # Called inside the ingestion transaction. The version upsert holds its
        # row lock until commit. Retain byte-identical chunks (and all embedding
        # columns, including optional future models); remove changed or obsolete
        # chunks rather than letting a stale vector describe new text.
        # The private archive importer still replaces its own page-anchored rows.
        await conn.execute("""
            DELETE FROM legal_chunks c WHERE c.version_id=$1
            AND NOT EXISTS (
                SELECT 1 FROM jsonb_to_recordset($2::jsonb)
                    AS expected(ordinal integer,anchor text,content_kind text,content text)
                WHERE expected.ordinal=c.ordinal
                  AND expected.anchor IS NOT DISTINCT FROM c.anchor
                  AND expected.content_kind=c.content_kind
                  AND expected.content=c.content
            )
        """, version["id"], json.dumps(expected, ensure_ascii=False))
        await conn.execute("""
            INSERT INTO legal_chunks(version_id,ordinal,anchor,content_kind,content)
            SELECT $1,expected.ordinal,expected.anchor,expected.content_kind,expected.content
            FROM jsonb_to_recordset($2::jsonb)
                AS expected(ordinal integer,anchor text,content_kind text,content text)
            ON CONFLICT(version_id,ordinal) DO NOTHING
        """, version["id"], json.dumps(expected, ensure_ascii=False))
        chunk_count = len(expected)
    return {"document_id": str(doc["id"]), "version_id": str(version["id"]),
            "chunks": chunk_count, "text_imported": bool(text)}


# Développements lexicaux prudents : uniquement des équivalences documentées
# ou des formulations courantes du même mécanisme. Les notions voisines mais
# juridiquement distinctes ne sont volontairement pas fusionnées.
_LEGAL_QUERY_EXPANSIONS = {
    "ihts": ("indemnités horaires pour travaux supplémentaires", "heures supplémentaires"),
    "indemnités horaires pour travaux supplémentaires": ("IHTS", "heures supplémentaires"),
    "heures supplémentaires": ("IHTS", "indemnités horaires pour travaux supplémentaires"),
    # Colloquial formulations used by agents must retrieve the same legal
    # mechanism without treating recovery and payment as legally interchangeable.
    "récupérerai": ("repos compensateur", "récupération des heures supplémentaires", "indemnisation des heures supplémentaires"),
    "récupérer": ("repos compensateur", "récupération des heures supplémentaires", "indemnisation des heures supplémentaires"),
    "récupération": ("repos compensateur", "compensation des heures supplémentaires", "indemnités horaires pour travaux supplémentaires"),
    "payées": ("indemnisation des heures supplémentaires", "versement des IHTS", "repos compensateur"),
    "compte épargne temps": ("CET", "compte épargne-temps"),
    "cet": ("compte épargne temps", "compte épargne-temps"),
    "congé maladie": ("congé de maladie", "maladie ordinaire", "CMO"),
    "maladie ordinaire": ("congé de maladie", "CMO"),
    "accompagné d'un syndicat": (
        "convocation agent territorial entretien hiérarchique assistance représentant syndical",
        "procédure disciplinaire fonction publique territoriale droits de la défense défenseur de son choix",
        "entretien hiérarchique ordinaire accompagnement syndical conditions applicables",
    ),
    "accompagné par un syndicat": (
        "convocation agent territorial entretien hiérarchique assistance représentant syndical",
        "procédure disciplinaire fonction publique territoriale droits de la défense défenseur de son choix",
        "entretien hiérarchique ordinaire accompagnement syndical conditions applicables",
    ),
    "assistance syndicale lors d'une convocation": (
        "convocation agent territorial entretien hiérarchique assistance représentant syndical",
        "procédure disciplinaire fonction publique territoriale droits de la défense défenseur de son choix",
    ),
    "protection fonctionnelle": ("protection juridique de l'agent", "assistance de la collectivité"),
    "harcèlement moral": ("agissements répétés", "dégradation des conditions de travail"),
    "temps de travail": ("durée du travail", "cycle de travail", "décompte du temps de travail"),
    "cycle de travail": ("temps de travail", "durée du travail"),
    "astreinte": ("période d'astreinte", "intervention pendant astreinte"),
}


def _normalize_legal_phrase(value: str) -> str:
    import unicodedata
    folded = unicodedata.normalize("NFKD", value.casefold())
    return re.sub(r"\s+", " ", "".join(ch for ch in folded if not unicodedata.combining(ch))).strip()


def _referential_query_expansions() -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Load only lexical triggers and legal wording; reference leads remain non-authoritative."""
    try:
        with ( __import__("pathlib").Path(__file__).with_name("fp_lexical_referentiel.json")).open(encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, ValueError, TypeError):
        return []
    entries = payload.get("entries", []) if isinstance(payload, dict) else []
    expansions = []
    if not isinstance(entries, list):
        return []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        triggers = entry.get("triggers")
        terms = entry.get("legal_terms")
        if not isinstance(triggers, list) or not isinstance(terms, list):
            continue
        clean_triggers = tuple(x.strip() for x in triggers if isinstance(x, str) and x.strip())
        clean_terms = tuple(x.strip() for x in terms if isinstance(x, str) and x.strip())
        if clean_triggers and clean_terms:
            expansions.append((clean_triggers, clean_terms))
    return expansions


_LEGAL_WORD_SEPARATORS = str.maketrans({char: " " for char in "'’‘ʼ-‐‑‒–—"})


def _normalize_lexical_trigger(value: str) -> str:
    return " ".join(_normalize_legal_phrase(value).translate(_LEGAL_WORD_SEPARATORS).split())


_LEXICAL_EXPANSIONS = [
    *(((_normalize_lexical_trigger(phrase),), terms) for phrase, terms in _LEGAL_QUERY_EXPANSIONS.items()),
    (
        tuple(_normalize_lexical_trigger(trigger) for trigger in DISABILITY_WORKPLACE_TOPIC["triggers"]),
        (DISABILITY_WORKPLACE_TOPIC["corpus_expansion"],),
    ),
    *(
        (tuple(_normalize_lexical_trigger(trigger) for trigger in triggers), terms)
        for triggers, terms in _referential_query_expansions()
    ),
]
_LEXICAL_TRIGGER_RULES = [
    (re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, triggers)) + r")(?!\w)"), terms)
    for triggers, terms in _LEXICAL_EXPANSIONS
]
_LEGAL_SPELLING_TERMS = frozenset(
    trigger
    for triggers, _ in _LEXICAL_EXPANSIONS
    for trigger in triggers
    if len(trigger) >= 8 and trigger.isalpha()
)


def _differs_by_one_typo(left: str, right: str) -> bool:
    """Detect an insertion, omission, substitution or adjacent transposition."""
    if len(left) > len(right):
        left, right = right, left
    if len(right) - len(left) > 1:
        return False
    for index, (first, second) in enumerate(zip(left, right)):
        if first == second:
            continue
        if len(left) < len(right):
            return left[index:] == right[index + 1:]
        return left[index + 1:] == right[index + 1:] or (
            left[index:index + 2] == right[index:index + 2][::-1]
            and left[index + 2:] == right[index + 2:]
        )
    return len(left) != len(right)


def _single_spelling_variant(query: str) -> tuple[str, str] | None:
    corrections = []
    for word in re.finditer(r"\b[a-z]{7,}\b", query):
        token = word[0]
        if token in _LEGAL_SPELLING_TERMS:
            continue
        for term in _LEGAL_SPELLING_TERMS:
            if _differs_by_one_typo(token, term):
                corrections.append((word.start(), word.end(), term))
                if len(corrections) > 1:
                    return None
    if not corrections:
        return None
    start, end, term = corrections[0]
    return query[:start] + term + query[end:], term


def _contextual_spelling_variant(query: str) -> tuple[str, str] | None:
    """Recover one typo in a registered phrase, only with exact neighboring words.

    Do not guess short acronyms, dates, numbers or isolated ordinary words.
    Multiple possible corrections cause abstention; the original query stays
    the primary lexical input. No external dictionary or inference is needed.
    """
    words = list(re.finditer(r"\b[a-z]+\b", query))
    if len(words) > 100:
        return None
    candidates = set()
    for triggers, _ in _LEXICAL_EXPANSIONS:
        for trigger in triggers:
            expected = trigger.split()
            if not 2 <= len(expected) <= 6 or not all(word.isalpha() for word in expected):
                continue
            for index in range(len(words) - len(expected) + 1):
                window = words[index:index + len(expected)]
                # Require contiguous words; do not jump across masked tokens.
                if query[window[0].start():window[-1].end()] != " ".join(w[0] for w in window):
                    continue
                differences = [(word, target) for word, target in zip(window, expected) if word[0] != target]
                if len(differences) != 1:
                    continue
                word, target = differences[0]
                if len(target) >= 8 and len(word[0]) >= 7 and _differs_by_one_typo(word[0], target):
                    candidates.add((word.start(), word.end(), target))
                    if len(candidates) > 1:
                        return None
    if len(candidates) != 1:
        return None
    start, end, target = candidates.pop()
    return query[:start] + target + query[end:], target


def expand_legal_query(query: str, max_variants: int = 6) -> list[str]:
    """Expand user wording with curated synonyms while keeping the original query first."""
    variants, _ = _expand_legal_query(query, max_variants)
    return variants


def _expand_legal_query(query: str, max_variants: int) -> tuple[list[str], str | None]:
    if not isinstance(query, str) or not query.strip() or not 1 <= max_variants <= 20:
        raise ValueError("La requête doit être non vide et max_variants compris entre 1 et 20.")
    original = re.sub(r"\s+", " ", query).strip()
    variants = [original]
    if max_variants == 1:
        return variants, None
    seen = {_normalize_legal_phrase(original)}
    # Match the savings-account acronym CET and mask the demonstrative « cet ».
    # Mask ambiguous everyday words before acronym normalization can uppercase
    # them. Dotted C.E.T. remains an explicit acronym.
    searchable = re.sub(r"\b(?:cet|ca|ça)\b",
                        lambda match: match[0] if match[0] in {"CET", "CA"} else "#",
                        original, flags=re.I)
    normalized = _normalize_lexical_trigger(normalize_administrative_acronyms(searchable))

    def append_terms(terms: tuple[str, ...]) -> bool:
        for term in terms:
            candidate = _normalize_legal_phrase(term)
            if candidate and candidate not in seen:
                variants.append(term)
                seen.add(candidate)
                if len(variants) >= max_variants:
                    return True
        return False

    # A specific phrase with a uniquely recoverable typo must not be crowded
    # out by its generic exact substring (e.g. ordinary "temps partiel").
    # Only newly matched registered phrases contribute corrected search terms.
    correction = _contextual_spelling_variant(normalized)
    spelling = None
    if correction is not None:
        corrected, term = correction
        for pattern, terms in _LEXICAL_TRIGGER_RULES:
            if pattern.search(corrected) and not pattern.search(normalized):
                before = len(variants)
                full = append_terms(terms)
                if len(variants) > before:
                    spelling = term
                if full:
                    return variants, spelling
    # Keep exact triggers and the existing conservative standalone typo path.
    for pattern, terms in _LEXICAL_TRIGGER_RULES:
        if pattern.search(normalized) and append_terms(terms):
            return variants, spelling
    correction = _single_spelling_variant(normalized) if spelling is None else None
    if correction is not None:
        corrected, term = correction
        before_correction = len(variants)
        for pattern, terms in _LEXICAL_TRIGGER_RULES:
            if pattern.search(corrected) and not pattern.search(normalized) and append_terms(terms):
                break
        if len(variants) > before_correction:
            return variants, term
    return variants, spelling


def corpus_version_citation_id(source_id: object, version_id: object = None) -> str | None:
    """Return a unique evidence key for one stored legal-text version."""
    stable_source_id = str(source_id or "").strip()
    if not stable_source_id:
        return None
    stable_version_id = str(version_id or "").strip()
    if stable_version_id:
        # The UUID identifies the exact stored version; keep the official ID
        # separately for human-readable legal references and provenance.
        return f"CORPUS_VERSION_{stable_version_id}"
    return stable_source_id


def _legal_source_family(item: dict) -> str:
    """Return a broad legal family for balanced retrieval, not a legal-validity verdict."""
    source_type = str(item.get("source_type") or "").upper()
    document_kind = str(item.get("document_kind") or "").upper()
    if document_kind in {"ADMIN_CASELAW", "LEGIFRANCE_CETAT"} or "CETAT" in source_type:
        return "JURISPRUDENCE"
    if document_kind in {"DECREE", "DECRET", "ORDER", "ARRETE", "LAW", "ORDONNANCE"}:
        return "REGULATORY"
    if document_kind in {"CODE", "CGFP_SNAPSHOT"} or source_type in {
        "LEGIFRANCE_LEGI", "LEGIFRANCE_API", "CGFP_SNAPSHOT",
    }:
        return "CGFP"
    return "OTHER"


def interleave_legal_corpus_results(
    results_by_query: list[list[dict]], limit: int = 12, *,
    passage_points: Callable[[dict], frozenset[str]] | None = None,
    optimize_variants: bool = False,
) -> list[dict]:
    """Interleave research axes while reserving room for complementary legal families.

    This is retrieval diversity only. It does not promote a source to legal evidence:
    temporal, authority, scope, citation and claim-level checks still run downstream.
    """
    if not 1 <= limit <= 30:
        raise ValueError("La limite de résultats du corpus doit être comprise entre 1 et 30.")

    interleaved: list[dict] = []
    seen: dict[str, int] = {}
    point_sets: dict[str, frozenset[str]] = {}
    variants: dict[str, list[tuple[dict, frozenset[str]]]] = {}
    max_depth = max((len(items) for items in results_by_query), default=0)
    for depth in range(max_depth):
        for items in results_by_query:
            if depth >= len(items):
                continue
            item = items[depth]
            version_id = item.get("version_id")
            identifier = (
                f"version:{version_id}"
                if isinstance(version_id, (str, UUID)) and version_id
                else f"source:{item.get('source_id')}"
                if isinstance(item.get("source_id"), str) and item.get("source_id")
                else None
            )
            if identifier is None:
                continue
            points = passage_points(item) if passage_points is not None else frozenset()
            if optimize_variants and points:
                variants.setdefault(identifier, []).append((item, points))
            if identifier in seen:
                # The same immutable version can be represented by different
                # retrieved passages. Keep the one answering more needs.
                if len(points) > len(point_sets[identifier]):
                    interleaved[seen[identifier]] = item
                    point_sets[identifier] = points
                continue
            seen[identifier] = len(interleaved)
            point_sets[identifier] = points
            interleaved.append(item)

    if passage_points is not None and any(point_sets.values()):
        remaining = list(seen)
        uncovered = set().union(*point_sets.values())
        chosen: list[str] = []
        while uncovered and len(chosen) < limit:
            winner = max(remaining, key=lambda identifier: len(point_sets[identifier] & uncovered))
            chosen.append(winner)
            remaining.remove(winner)
            uncovered.difference_update(point_sets[winner])
        chosen = (chosen + remaining)[:limit]
        # Start from the exact previous selection, including its diversity fill.
        # An alternative from the same immutable version can replace the selected
        # passage only if it strictly increases the union of covered points.
        # Each successful swap increases that union's cardinality, so the loop
        # terminates within the number of distinct retrieved points. Neither
        # source identity, order, budget nor literal evidence is changed.
        if optimize_variants:
            improved = True
            while improved:
                improved = False
                for identifier in chosen:
                    if len(variants.get(identifier, ())) < 2:
                        continue
                    others = set().union(*(point_sets[key] for key in chosen if key != identifier))
                    current_gain = len(point_sets[identifier] - others)
                    for item, points in variants[identifier]:
                        gain = len(points - others)
                        if gain > current_gain:
                            interleaved[seen[identifier]] = item
                            point_sets[identifier] = points
                            current_gain = gain
                            improved = True
        return [interleaved[seen[identifier]] for identifier in chosen]

    # First reserve the best retrieved candidate from each available legal family.
    # This prevents a large family (usually codes or decrees) from crowding out
    # jurisprudence or regulatory texts before downstream relevance checks.
    selected: list[dict] = []
    selected_ids: set[str] = set()
    for family in ("CGFP", "REGULATORY", "JURISPRUDENCE"):
        identifier = next((key for key, index in seen.items()
                           if _legal_source_family(interleaved[index]) == family), None)
        if identifier is None:
            continue
        if identifier not in selected_ids:
            selected.append(interleaved[seen[identifier]])
            selected_ids.add(identifier)
        if len(selected) >= limit:
            return selected[:limit]

    # Fill remaining slots using the original round-robin order across query axes.
    for identifier, index in seen.items():
        if identifier in selected_ids:
            continue
        selected.append(interleaved[index])
        selected_ids.add(identifier)
        if len(selected) >= limit:
            break
    return selected


def select_multi_source_chunks(
    results_by_query: list[list[dict]], limit: int = 12, *,
    passage_points: Callable[[dict], frozenset[str]] | None = None,
    optimize_variants: bool = False,
) -> list[dict]:
    """Select multi-axis corpus results without inventing or recomputing relevance scores.

    Each inner list is the ranked output of one independent legal research query.
    Round-robin interleaving prevents the first query from crowding out complementary
    legal sources. Existing temporal, authority and public-service guards remain responsible for deciding whether a retrieved source may support an answer.
    """
    return interleave_legal_corpus_results(
        results_by_query, limit=limit, passage_points=passage_points, optimize_variants=optimize_variants,
    )


async def search_legal_corpus(
    conn, query: str, requested_date: date, limit: int = 12,
    query_embedding: list[float] | None = None,
    *, normative_date: date | None = None, semantic_only: bool = False,
    disable_topic_anchor: bool = False,
    family_hybrid: bool = False,
) -> list[dict]:
    if not isinstance(query, str) or len(query.strip()) < 2 or len(query) > 500:
        raise ValueError("La recherche documentaire doit contenir entre 2 et 500 caractères.")
    if not 1 <= limit <= 30:
        raise ValueError("La limite doit être comprise entre 1 et 30.")
    vector_literal = None
    if query_embedding is not None:
        import math
        if len(query_embedding) != 384 or any(not math.isfinite(float(value)) for value in query_embedding):
            raise ValueError("Le vecteur de requête doit contenir exactement 384 valeurs finies.")
        norm = math.sqrt(sum(float(value) ** 2 for value in query_embedding))
        if norm <= 0:
            raise ValueError("Le vecteur de requête ne peut pas être nul.")
        vector_literal = "[" + ",".join(f"{float(value) / norm:.8f}" for value in query_embedding) + "]"

    family_hybrid = bool(family_hybrid and vector_literal is not None and not semantic_only)
    if semantic_only and vector_literal is None:
        raise ValueError("La recherche vectorielle seule exige un vecteur de requête.")
    exact_article = vector_literal is None and re.fullmatch(r"LEGIARTI\d{12}", query.strip(), re.I)
    if exact_article:
        # Official identifiers already determine the document. Use the existing
        # document/version indices and leave verification to the common decoder.
        rows = await conn.fetch("""
          SELECT d.id document_id,v.id version_id,d.source_type,d.source_id,d.source_key,
            sr.authority_level source_authority_level,sr.verification_status source_registry_status,
            sr.license_name source_license_name,sr.full_text_ingestion_allowed source_full_text_ingestion_allowed,
            d.title,d.document_kind,d.official_number,d.jurisdiction,d.official_url,d.signature_date,
            d.publication_date,d.status document_status,d.source_status,d.raw_metadata,d.first_seen_at,
            v.source_version_id,v.version_key,v.valid_from,v.valid_to,v.version_status,v.raw_payload,
            v.full_text,v.text_sha256,d.raw_metadata->>'article' anchor,
            left(v.full_text,8500) content,'FULL_TEXT' content_kind,1.0 rank,
            NULL::integer page_start,NULL::integer page_end,NULL::integer[] page_numbers
          FROM legal_documents d
          JOIN legal_document_versions v ON v.document_id=d.id
          LEFT JOIN legal_source_registry sr ON sr.source_key=d.source_key
          WHERE d.source_type='LEGIFRANCE_LEGI' AND d.source_id=$1
            AND coalesce(d.raw_metadata->>'private_test_only','false')!='true'
            AND (v.valid_from IS NULL OR v.valid_from <=
                 CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($4::date,$2::date) ELSE $2::date END)
            AND (v.valid_to IS NULL OR v.valid_to >=
                 CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($4::date,$2::date) ELSE $2::date END)
            AND EXISTS (SELECT 1 FROM legal_chunks c WHERE c.version_id=v.id AND c.content_kind='FULL_TEXT')
          ORDER BY (v.source_version_id=$1) DESC NULLS LAST,
            (v.version_status='IN_FORCE') DESC, v.valid_from DESC NULLS LAST, v.id
          LIMIT $3
        """, query.strip().upper(), requested_date, limit, normative_date)
        return _decode_legal_search_rows(rows, requested_date, normative_date, exact_article=True)

    # A fully qualified CGFP title identifies the document without lexical
    # expansion or ranking of unrelated chunks. Keep the same date, access
    # and full-text constraints as ordinary corpus retrieval.
    if vector_literal is None and re.fullmatch(
        r"Code général de la fonction publique — article [LDR]\d+(?:-\d+)*[A-Z]?",
        query.strip(), re.I,
    ):
        rows = await conn.fetch("""
          SELECT d.id document_id,v.id version_id,d.source_type,d.source_id,d.source_key,
            sr.authority_level source_authority_level,sr.verification_status source_registry_status,
            sr.license_name source_license_name,sr.full_text_ingestion_allowed source_full_text_ingestion_allowed,
            d.title,d.document_kind,d.official_number,d.jurisdiction,d.official_url,d.signature_date,
            d.publication_date,d.status document_status,d.source_status,d.raw_metadata,d.first_seen_at,
            v.source_version_id,v.version_key,v.valid_from,v.valid_to,v.version_status,v.raw_payload,
            v.full_text,v.text_sha256,d.raw_metadata->>'article' anchor,
            left(v.full_text,8500) content,'FULL_TEXT' content_kind,1.0 rank,
            NULL::integer page_start,NULL::integer page_end,NULL::integer[] page_numbers
          FROM legal_documents d
          JOIN legal_document_versions v ON v.document_id=d.id
          LEFT JOIN legal_source_registry sr ON sr.source_key=d.source_key
          WHERE lower(public.unaccent(btrim(d.title))) = lower(public.unaccent($1))
            AND (coalesce(d.raw_metadata ->> 'private_test_only','false') != 'true'
                 OR current_setting('app.private_cig_corpus',true) = 'on')
            AND (v.valid_from IS NULL OR v.valid_from <=
                 CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($4::date,$2::date) ELSE $2::date END)
            AND (v.valid_to IS NULL OR v.valid_to >=
                 CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($4::date,$2::date) ELSE $2::date END)
            AND EXISTS (SELECT 1 FROM legal_chunks c WHERE c.version_id=v.id AND c.content_kind='FULL_TEXT')
          ORDER BY (v.version_status='IN_FORCE') DESC, v.valid_from DESC NULLS LAST, v.id
          LIMIT $3
        """, query.strip(), requested_date, limit, normative_date)
        return _decode_legal_search_rows(rows, requested_date, normative_date)

    variants, spelling_term = _expand_legal_query(query.strip(), max_variants=6)
    # The original wording keeps twice the lexical weight; curated variants widen recall.
    expansion_expression = " OR ".join(variants[1:])
    normalized_query = _normalize_lexical_trigger(normalize_administrative_acronyms(query))
    # A title containing a complete legal expression is useful even when its
    # passage is short. Use only expressions observed in the question and
    # registered as topic triggers, independent of collection size.
    title_phrases = []
    for pattern, terms in _LEXICAL_TRIGGER_RULES:
        for match in pattern.finditer(normalized_query):
            phrase = match[0]
            if " " in phrase and phrase not in title_phrases:
                title_phrases.append(phrase)
                # Short registered equivalents restore matching titles when the
                # question uses another name for the same working-time concept.
                for term in terms:
                    equivalent = _normalize_lexical_trigger(term)
                    if equivalent in {"temps de travail", "duree du travail"} and equivalent not in title_phrases:
                        title_phrases.append(equivalent)
    title_expression = " OR ".join(f'"{phrase}"' for phrase in title_phrases[:6])
    # Exact CGFP titles must return no hit when absent.
    exact_cgfp_title_only = vector_literal is None and bool(re.fullmatch(
        r"Code général de la fonction publique — article [LDR]\d+(?:-\d+)*[A-Z]?",
        query.strip(), re.I,
    ))
    lexical_family = f"({_RETRIEVAL_FAMILY_SQL})" if family_hybrid else "'ALL'"
    lexical_limit = 40 if family_hybrid else 120
    lexical_partition = "PARTITION BY family " if family_hybrid else ""
    vector_select = """SELECT c.id chunk_id,c.version_id,c.ordinal,
          row_number() OVER(ORDER BY c.embedding_384 <=> $4::vector) candidate_rank"""
    vector_filter = ""
    vector_end = "LIMIT 120"
    final_candidates_sql = """final_candidates AS MATERIALIZED (
        SELECT metadata.*,selected_chunks.content,selected_chunks.rank,
          selected_chunks.page_start,selected_chunks.page_end,selected_chunks.page_numbers
        FROM document_metadata metadata JOIN selected_chunks USING(version_id)
        ORDER BY selected_chunks.rank DESC,metadata.publication_date DESC NULLS LAST LIMIT $3
      )"""
    if family_hybrid:
        vector_select = """SELECT nearest.chunk_id,nearest.version_id,nearest.ordinal,
          row_number() OVER(PARTITION BY lane.family ORDER BY nearest.distance) candidate_rank
        FROM (VALUES ('NORMATIVE'), ('CASELAW'), ('DOCUMENTARY')) AS lane(family)
        CROSS JOIN LATERAL (
          SELECT c.id chunk_id,c.version_id,c.ordinal,c.embedding_384 <=> $4::vector AS distance"""
        vector_filter = f"AND lane.family = ({_RETRIEVAL_FAMILY_SQL})"
        vector_end = "LIMIT 40) nearest"
        final_candidates_sql = """family_ranked AS (
        SELECT metadata.*,selected_chunks.content,selected_chunks.rank,
          selected_chunks.page_start,selected_chunks.page_end,selected_chunks.page_numbers,
          {_RETRIEVAL_FAMILY_SQL} AS family,
          row_number() OVER(
            PARTITION BY {_RETRIEVAL_FAMILY_SQL}
            ORDER BY selected_chunks.rank DESC,metadata.publication_date DESC NULLS LAST,metadata.version_id
          ) family_rank
        FROM document_metadata metadata JOIN selected_chunks USING(version_id)
        JOIN legal_documents d ON d.id=metadata.document_id
      ), final_candidates AS MATERIALIZED (
        SELECT * FROM family_ranked
        ORDER BY (rank >= 1.0) DESC,
          (CASE family WHEN 'NORMATIVE' THEN family_rank <= $3::int / 3
                       WHEN 'CASELAW' THEN family_rank <= $3::int / 6 ELSE false END) DESC,
          rank DESC,publication_date DESC NULLS LAST LIMIT $3
      )""".format_map({"_RETRIEVAL_FAMILY_SQL": _RETRIEVAL_FAMILY_SQL})

    # The format fields accept only the fixed query fragments selected above.
    # Question text, vectors, dates and limits remain bound PostgreSQL parameters.
    statement = """
      -- Compute the tsquery expressions once, not again for every candidate.
      -- The candidate predicates and ranking are otherwise unchanged.
      WITH search_terms AS MATERIALIZED (
        SELECT
          websearch_to_tsquery('french',public.unaccent($1)) AS original_query,
          -- An explicit RQTH question must match disability vocabulary.
          -- Otherwise broad one-word OR recall can select unrelated commercial
          -- planning cases about "amenagement". This is only a retrieval gate,
          -- never a legal eligibility or applicability assertion.
          CASE WHEN NOT $11::boolean AND lower(public.unaccent($1)) ~ '(^|[^a-z])rqth([^a-z]|$)'
               THEN to_tsquery('french','rqth | handicap | handicape')
               ELSE NULL::tsquery END AS topic_anchor_query,
          -- A strict websearch query is useful for precision, but ordinary
          -- questions often contain conversational terms absent from the law.
          -- Keep a second, OR-connected query over the same French lexemes so
          -- one missing word cannot eliminate an otherwise relevant passage.
          to_tsquery('french', array_to_string(
            tsvector_to_array(to_tsvector('french',public.unaccent($1))), ' | '
          )) AS loose_query,
          to_tsquery('french', public.unaccent(array_to_string(
            tsvector_to_array(to_tsvector('french',public.unaccent($2))), ' | '
          ))) AS expansion_query,
          plainto_tsquery('french',$6::text) AS spelling_query,
          websearch_to_tsquery('french',$7::text) AS title_query
      ), exact_documents AS MATERIALIZED (
        SELECT d.id
        FROM legal_documents d
        WHERE lower(public.unaccent(btrim(d.title))) = lower(public.unaccent($1))
           OR lower(d.source_id) = lower($1)
      ), lexical_candidates AS (
        SELECT c.id chunk_id,c.version_id,c.ordinal,(exact.id IS NOT NULL) AS exact_match,
          {lexical_family} AS family,
          -- Prefer titles about the recovered legal term before loose body hits.
          -- This ordering leaves the original and vector candidates eligible.
          CASE WHEN st.spelling_query IS NULL THEN false
               ELSE to_tsvector('french',public.unaccent(d.title)) @@ st.spelling_query
          END AS spelling_title_match,
          (numnode(st.title_query)>0
           AND c.search_vector @@ st.title_query
           AND to_tsvector('french',public.unaccent(d.title)) @@ st.title_query) AS topic_title_match,
          (2.0 * ts_rank_cd(c.search_vector,st.original_query)
             + 0.65 * ts_rank_cd(c.search_vector,st.loose_query, 1)
             + ts_rank_cd(c.search_vector,st.expansion_query, 1)) lexical_score
        FROM legal_chunks c
        JOIN legal_document_versions v ON v.id=c.version_id
        JOIN legal_documents d ON d.id=v.document_id
        LEFT JOIN exact_documents exact ON exact.id=d.id
        CROSS JOIN search_terms st
        WHERE c.content_kind='FULL_TEXT'
          AND NOT $10::boolean
          AND (NOT $9::boolean OR exact.id IS NOT NULL)
          AND (exact.id IS NOT NULL OR st.topic_anchor_query IS NULL
               OR c.search_vector @@ st.topic_anchor_query)
          AND (coalesce(d.raw_metadata ->> 'private_test_only','false') != 'true'
               OR current_setting('app.private_cig_corpus',true) = 'on')
          AND (v.valid_from IS NULL OR v.valid_from <=
               (CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($8::date,$5::date) ELSE $5::date END))
          AND (v.valid_to IS NULL OR v.valid_to >=
               (CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($8::date,$5::date) ELSE $5::date END))
          AND (
            exact.id IS NOT NULL
            OR c.search_vector @@ st.original_query
            OR c.search_vector @@ st.loose_query
            OR c.search_vector @@ st.expansion_query
            OR c.search_vector @@ st.spelling_query
          )
      ), lexical_passages AS (
        SELECT *,
          row_number() OVER(PARTITION BY version_id
            ORDER BY topic_title_match DESC,lexical_score DESC,ordinal,chunk_id) passage_rank
        FROM lexical_candidates
      ), lexical_ranked AS (
        -- Rank versions by their best matching passage before applying the
        -- candidate budget. Repeated matches in a long document cannot fill
        -- the pool. Keep its runner-up passage for complementary evidence.
        SELECT version_id,
          row_number() OVER({lexical_partition}ORDER BY exact_match DESC,spelling_title_match DESC,topic_title_match DESC,
                                     lexical_score DESC,chunk_id) candidate_rank
        FROM lexical_passages WHERE passage_rank=1
      ), vector_ranked AS (
        {vector_select}
        FROM legal_chunks c
        JOIN legal_document_versions v ON v.id=c.version_id
        JOIN legal_documents d ON d.id=v.document_id
        -- Vector recall is independent of lexical topic anchors.
        WHERE $4::vector IS NOT NULL
          {vector_filter}
          AND (coalesce(d.raw_metadata ->> 'private_test_only','false') != 'true'
               OR current_setting('app.private_cig_corpus',true) = 'on')
          AND (v.valid_from IS NULL OR v.valid_from <=
               (CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($8::date,$5::date) ELSE $5::date END))
          AND (v.valid_to IS NULL OR v.valid_to >=
               (CASE WHEN d.source_key='DILA_LEGI_OPEN_DATA' THEN coalesce($8::date,$5::date) ELSE $5::date END))
          AND c.embedding_384 IS NOT NULL
          AND c.embedding_384_model='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
          AND c.embedding_384_dimensions=384
          AND c.content_kind='FULL_TEXT'
        ORDER BY c.embedding_384 <=> $4::vector
        {vector_end}
      ), candidate_scores AS (
        SELECT chunk_id,version_id,ordinal,sum(score) AS rank
        FROM (
          -- Exact metadata affects discovery rank only. Both date and privacy
          -- predicates still ran on the matched version before candidates entered RRF.
          SELECT p.chunk_id,p.version_id,p.ordinal,
                 2.0/(59.0+r.candidate_rank+p.passage_rank)
                 + CASE WHEN p.exact_match THEN 1.0 ELSE 0.0 END AS score
          FROM lexical_ranked r JOIN lexical_passages p USING(version_id)
          WHERE r.candidate_rank<={lexical_limit} AND p.passage_rank<=2
          UNION ALL
          SELECT chunk_id,version_id,ordinal,1.0/(60.0+candidate_rank) AS score
          FROM vector_ranked
        ) candidates
        GROUP BY chunk_id,version_id,ordinal
      ), ranked AS (
        -- Keep ranking rows narrow. Full text and provenance payload are
        -- loaded only for the final bounded set, not every candidate passage.
        SELECT d.id document_id,v.id version_id,d.document_kind,d.publication_date,
          c.anchor,c.content content_chunk,c.content_kind,c.ordinal,candidate_scores.rank,
          CASE
            WHEN d.source_type IN ('LEGIFRANCE_LEGI','LEGIFRANCE_LODA','LEGIFRANCE_JORF','OTHER_OFFICIAL')
              AND d.document_kind IN ('CODE','LAW','ORDONNANCE','DECREE','ORDER','JOURNAL_OFFICIEL')
              AND d.source_status IN ('OFFICIAL_TEXT_RETRIEVED','OFFICIAL_TEXT_ID_VERIFIED','OFFICIAL_XML_IMPORTED','MANUALLY_VERIFIED')
              THEN 1.15
            WHEN d.source_type IN ('LEGIFRANCE_CETAT','OTHER_OFFICIAL') AND d.document_kind='ADMIN_CASELAW'
              AND d.source_status IN ('OFFICIAL_TEXT_RETRIEVED','OFFICIAL_TEXT_ID_VERIFIED','OFFICIAL_XML_IMPORTED','MANUALLY_VERIFIED')
              THEN 1.10
            WHEN d.source_type='DILA_CIRCULAIRES' AND d.document_kind='CIRCULAR'
              AND d.source_status IN ('OFFICIAL_TEXT_RETRIEVED','OFFICIAL_TEXT_ID_VERIFIED','OFFICIAL_XML_IMPORTED','MANUALLY_VERIFIED')
              THEN 1.05
            ELSE 1.0
          END AS authority_weight,
          row_number() OVER(PARTITION BY v.id ORDER BY candidate_scores.rank DESC,c.ordinal) rn
        FROM candidate_scores
        JOIN legal_chunks c ON c.id=candidate_scores.chunk_id
        JOIN legal_document_versions v ON v.id=c.version_id
        JOIN legal_documents d ON d.id=v.document_id
      ), selected_chunks AS (
        -- Keep only passages selected by lexical/vector relevance. Never append
        -- the document's final chunk: it is often unrelated to the user's question.
        -- Bounded authority adjustment: it cannot replace relevance, temporal validity,
        -- public-service scope checks or claim-level evidence validation.
        SELECT version_id,
          string_agg(
            CASE WHEN anchor ~ '^page:[0-9]+$'
                 THEN 'Page ' || substring(anchor from 6) || E': ' || content_chunk
                 ELSE content_chunk END,
            E'\\n\\n' ORDER BY chunk_order
          ) AS content,
          max(rank * authority_weight) AS rank,
          min(substring(anchor from '^page:([0-9]+)$')::int) AS page_start,
          max(substring(anchor from '^page:([0-9]+)$')::int) AS page_end,
          array_agg(DISTINCT substring(anchor from '^page:([0-9]+)$')::int
                    ORDER BY substring(anchor from '^page:([0-9]+)$')::int)
            FILTER (WHERE anchor ~ '^page:[0-9]+$') AS page_numbers
        FROM (
          SELECT version_id,content_chunk,rn AS chunk_order,rank,authority_weight,anchor
          FROM ranked WHERE rn<=CASE WHEN document_kind='ADMIN_CASELAW' THEN 1 ELSE 2 END
        ) selected_passages
        GROUP BY version_id
      ), document_metadata AS (
        SELECT DISTINCT ON (version_id) document_id,version_id,publication_date,
          anchor,content_kind
        FROM ranked ORDER BY version_id,rank DESC,ordinal
      ), {final_candidates_sql}
      SELECT fc.document_id,fc.version_id,d.source_type,d.source_id,d.source_key,
        sr.authority_level source_authority_level,sr.verification_status source_registry_status,
        sr.license_name source_license_name,sr.full_text_ingestion_allowed source_full_text_ingestion_allowed,
        d.title,d.document_kind,d.official_number,d.jurisdiction,d.official_url,
        d.signature_date,d.publication_date,d.status document_status,
        d.source_status,d.raw_metadata,d.first_seen_at,v.source_version_id,v.version_key,
        v.valid_from,v.valid_to,v.version_status,v.raw_payload,v.full_text,v.text_sha256,
        fc.anchor,fc.content_kind,fc.content,fc.rank,fc.page_start,fc.page_end,fc.page_numbers
      FROM final_candidates fc
      JOIN legal_document_versions v ON v.id=fc.version_id
      JOIN legal_documents d ON d.id=fc.document_id
      LEFT JOIN legal_source_registry sr ON sr.source_key=d.source_key
      ORDER BY fc.rank DESC,fc.publication_date DESC NULLS LAST
    """.format_map({
        "lexical_family": lexical_family,
        "lexical_limit": lexical_limit,
        "lexical_partition": lexical_partition,
        "vector_select": vector_select,
        "vector_filter": vector_filter,
        "vector_end": vector_end,
        "final_candidates_sql": final_candidates_sql,
    })
    rows = await conn.fetch(
        statement, normalize_administrative_acronyms(query.strip()), expansion_expression, limit,
        vector_literal, requested_date, spelling_term, title_expression, normative_date,
        exact_cgfp_title_only, semantic_only,
        disable_topic_anchor)
    result = _decode_legal_search_rows(rows, requested_date, normative_date, vector_literal=vector_literal)
    if semantic_only:
        for item in result:
            item["retrieval_mode"] = "SEMANTIC_VECTOR"
            item["retrieval_scope"] = "VECTOR_SELECTED_PASSAGES"
    return result


def _decode_legal_search_rows(
    rows, requested_date: date, normative_date: date | None, *,
    vector_literal: str | None = None, exact_article: bool = False,
) -> list[dict]:
    results = []
    for row in rows:
        item = dict(row)
        evidence_date = (normative_date or requested_date) if item.get("source_key") == LEGI_SOURCE_KEY else requested_date
        payload = _json_mapping(item.pop("raw_payload", None))
        item["temporal_status"] = temporal_status(item.get("valid_from"), item.get("valid_to"), evidence_date,
            item.get("document_kind"), item.get("signature_date"), payload,
            item.get("version_status"), source_version_id=item.get("source_version_id"))
        item["requested_date"] = evidence_date.isoformat()
        item["raw_metadata"] = _json_mapping(item.get("raw_metadata"))
        if item.get("source_type") == "CGFP_SNAPSHOT":
            item["snapshot_modified_at"] = (
                item["raw_metadata"].get("snapshot_modified_at")
                or item["raw_metadata"].get("generated_at")
            )
            item["snapshot_verification_status"] = item["raw_metadata"].get("verification_status")
        item["excerpt"] = item.pop("content")[:8500]
        item["retrieval_scope"] = (
            "HYBRID_LEXICAL_VECTOR_RELEVANCE_SELECTED_PASSAGES"
            if vector_literal is not None and item.get("document_kind") == "ADMIN_CASELAW"
            else "HYBRID_LEXICAL_VECTOR_SELECTED_PASSAGES"
            if vector_literal is not None
            else "RELEVANCE_SELECTED_PASSAGES_FROM_HASH_VERIFIED_FULL_TEXT"
            if item.get("document_kind") == "ADMIN_CASELAW"
            else "SELECTED_RELEVANT_PASSAGES_FROM_HASH_VERIFIED_FULL_TEXT"
        )
        item["retrieval_mode"] = "HYBRID_LEXICAL_VECTOR" if vector_literal is not None else "LEXICAL_ONLY"
        full_text = item.pop("full_text")
        expected_hash = item.get("text_sha256")
        actual_hash = sha256_text(full_text) if full_text else None
        hash_verified = bool(expected_hash and actual_hash and expected_hash.strip() == actual_hash)
        item["full_text"] = full_text if hash_verified else ""
        if exact_article:
            item["excerpt"] = full_text[:8500] if hash_verified else ""
            item["retrieval_scope"] = "EXACT_OFFICIAL_ARTICLE"

        item["official_source"] = item.get("source_status") in {
            "OFFICIAL_TEXT_RETRIEVED", "OFFICIAL_TEXT_ID_VERIFIED", "OFFICIAL_XML_IMPORTED", "MANUALLY_VERIFIED"}
        item["citation_integrity"] = {"valid": bool(item["source_id"] and item["source_status"] and hash_verified and item.get("content_kind") == "FULL_TEXT"),
            "verification_scope": "SOURCE_ID_AND_STORED_VERSION", "text_hash_verified": hash_verified,
            "temporal_status": item["temporal_status"]}
        if item.get("source_key") == LEGI_SOURCE_KEY:
            item["citation_integrity"]["dila_legi_provenance_verified"] = (
                dila_legi_provenance_verified(payload, item.get("source_version_id"))
            )
        results.append(item)
    return results
