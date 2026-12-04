"""Parse official LEGI article XML into versioned corpus records."""
from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from pathlib import PurePosixPath

from defusedxml.ElementTree import fromstring, tostring

SOURCE_KEY = "DILA_LEGI_OPEN_DATA"
METHOD = "DILA_LEGI_ARTICLE_XML"
ARCHIVE_BASE = "https://echanges.dila.gouv.fr/OPENDATA/LEGI/"
ARCHIVE_NAME = re.compile(r"(?:Freemium_legi_global_|LEGI_)\d{8}-\d{6}\.tar\.gz")
ARTICLE_ID = re.compile(r"LEGIARTI\d{12}")
TEXT_ID = re.compile(r"(?:LEGI|JORF)TEXT\d{12}")
KINDS = {"CODE": "CODE", "LOI": "LAW", "DECRET": "DECREE", "ARRETE": "ORDER", "ORDONNANCE": "ORDONNANCE"}
OPEN_END = "2999-01-01"
ACTIVE_STATES = {"VIGUEUR", "MODIFIE", "ABROGE"}


def xml_date(raw: str | None) -> date | None:
    if raw in {None, "", OPEN_END, "0000-00-00"}:
        return None
    return date.fromisoformat(raw)


def article_record(xml: bytes, member: str, archive: str, checked_on: date) -> dict | None:
    """Return one autonomous article with its exact published version and lineage."""
    if not ARCHIVE_NAME.fullmatch(archive):
        raise ValueError("Nom d'archive LEGI invalide.")
    if len(xml) > 4_000_000:
        raise ValueError("Article XML hors limite.")
    path = PurePosixPath(member)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Chemin interne LEGI invalide.")
    root = fromstring(xml, forbid_dtd=True)
    identity = root.findtext("./META/META_COMMUN/ID", "")
    if (root.tag != "ARTICLE" or root.findtext("./META/META_COMMUN/ORIGINE") != "LEGI"
            or not ARTICLE_ID.fullmatch(identity) or path.name != f"{identity}.xml"):
        raise ValueError("Identifiant ou origine de l'article LEGI incohérent.")
    context = root.find("./CONTEXTE/TEXTE")
    spec = root.find("./META/META_SPEC/META_ARTICLE")
    body = root.find("./BLOC_TEXTUEL/CONTENU")
    if context is None or spec is None or body is None:
        return None
    cid = context.get("cid", "")
    kind = KINDS.get(context.get("nature", ""))
    number = spec.findtext("NUM", "").strip()
    state = spec.findtext("ETAT", "")
    title_node = next(
        (node for node in context.findall("TITRE_TXT") if node.text and node.text.strip()), None,
    )
    if kind is None or not TEXT_ID.fullmatch(cid) or title_node is None:
        return None
    start = xml_date(spec.findtext("DATE_DEBUT"))
    end_exclusive = xml_date(spec.findtext("DATE_FIN"))
    if start is None or (end_exclusive is not None and end_exclusive <= start):
        return None
    versions = [
        dict(node.attrib) for node in root.findall("./VERSIONS/VERSION/LIEN_ART")
        if ARTICLE_ID.fullmatch(node.get("id", ""))
    ]
    self_links = [
        link for link in versions
        if link.get("id") == identity and link.get("debut") == start.isoformat()
        and link.get("fin") == spec.findtext("DATE_FIN") and link.get("etat") == state
    ]
    # A finite interval proves when a superseded autonomous article applied.
    # An open-ended or unusual state must not be inferred from dates alone.
    proven_interval = (
        len(self_links) == 1 and spec.findtext("TYPE") == "AUTONOME" and state in ACTIVE_STATES
        and (state == "VIGUEUR" or end_exclusive is not None)
    )
    references = [
        {"relation": node.get("typelien"), "direction": node.get("sens"),
         "id": node.get("id"), "cid": node.get("cid")}
        for node in root.findall("./LIENS/LIEN")
        if ARTICLE_ID.fullmatch(node.get("id", "")) or TEXT_ID.fullmatch(node.get("cid", ""))
    ]
    # Keep paragraph and table boundaries before the shared corpus normalizer.
    text = tostring(body, encoding="unicode", method="xml")
    text = re.sub(r"</(?:td|th)>", " </td>", text, flags=re.I)
    title = title_node.text.strip()
    from .legal_corpus import clean_text
    if not clean_text(text):
        return None
    return {
        "source_type": "LEGIFRANCE_LEGI", "source_key": SOURCE_KEY,
        # Keep the version ID as the immutable document identity. The DILA
        # version chain supplies the logical identity across repeals/changes.
        "source_id": identity, "source_version_id": identity, "version_key": identity,
        "title": f"{title} — article {number}" if number else title,
        "document_kind": kind, "official_number": context.get("num") or number,
        "official_url": f"https://www.legifrance.gouv.fr/codes/article_lc/{identity}"
                        if kind == "CODE" else f"https://www.legifrance.gouv.fr/loda/article_lc/{identity}",
        "publisher": "DILA", "source_status": "OFFICIAL_XML_IMPORTED",
        "publication_date": xml_date(context.get("date_publi")), "signature_date": xml_date(context.get("date_signature")),
        "valid_from": start, "valid_to": end_exclusive - timedelta(days=1) if end_exclusive else None,
        "version_status": "IN_FORCE" if proven_interval else "UNKNOWN",
        "full_text": text, "anchor": f"article {number}" if number else None,
        "raw_metadata": {"import_method": METHOD, "instrument_id": cid, "article": number, "instrument_title": title},
        "raw_version_payload": {
            "import_method": METHOD, "archive_url": ARCHIVE_BASE + archive,
            "member": member, "xml_sha256": hashlib.sha256(xml).hexdigest(),
            "checked_on": checked_on.isoformat(), "article_state": state,
            "end_exclusive": spec.findtext("DATE_FIN"), "versions": versions, "references": references,
        },
    }
