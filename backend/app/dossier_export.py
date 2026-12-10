"""Common dossier sections and portable OpenDocument export. No external resources."""
from __future__ import annotations

from io import BytesIO
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ODT_MIME = "application/vnd.oasis.opendocument.text"
WARNING = ("Document de travail. Les faits rapportés ne sont pas vérifiés et les analyses "
           "ne valent pas validation juridique. Contrôler les sources, les dates et les pièces.")

BACKGROUND = (
    ("Employeur / collectivité", "employer"),
    ("Objet et demande", "objective"),
    ("Éléments rapportés et questions", "facts_summary"),
    ("Chronologie", "chronology"),
    ("Préparation de l’instance (CST / CAP / CCP / F3SCT)", "instance_preparation"),
)
WORK = (
    ("Points restant à vérifier", "points_to_verify"),
    ("Pièces et éléments de preuve", "documents_and_evidence"),
    ("Confrontation des pièces · notes du représentant", "evidence_comparison"),
    ("Matrice de défense · notes du représentant", "defense_matrix"),
    ("Projet de courrier, de recours ou d’observations", "working_draft"),
    ("Conclusion provisoire", "conclusion"),
    ("Plan d'action", "action_plan"),
    ("Date de constitution", "generated_at"),
)


def source_details(source):
    label = source.get("title") or source.get("article") or source.get("official_number") or "Source juridique"
    details = [str(source[key]) for key in ("article", "official_number", "case_number", "decision_date",
                                            "source_id", "temporal_status") if source.get(key)]
    version = source.get("version_id") or source.get("source_version_id")
    if version:
        details.append("Version " + str(version))
    if source.get("requested_effective_date"):
        details.append("Date examinée " + str(source["requested_effective_date"]))
    url = str(source.get("official_url") or source.get("source_url") or "")
    try:
        parsed = urlparse(url)
        link = url if parsed.scheme == "https" and parsed.netloc else ""
    except ValueError:
        link = ""
    return label, " · ".join(details), link


def additional_questions(content):
    count = content.get("initial_question_count")
    questions = content.get("questions")
    if type(count) is int and isinstance(questions, list) and 0 <= count < len(questions):
        return questions[count:]
    return []


def render_legal_dossier_odt(content: dict, dossier_id: str) -> bytes:
    office = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    text = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    manifest = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
    root = ET.Element("office:document-content", {
        "xmlns:office": office, "xmlns:text": text, "office:version": "1.2",
        "xmlns:xlink": "http://www.w3.org/1999/xlink",
    })
    document = ET.SubElement(ET.SubElement(root, "office:body"), "office:text")

    def paragraph(value, level=None):
        # Drop XML 1.0 control characters from pasted notes, preserving newlines.
        value = "".join(c for c in str(value) if c in "\t\n\r" or
                        " " <= c <= "\ud7ff" or "\ue000" <= c <= "\ufffd" or ord(c) >= 0x10000)
        if level:
            ET.SubElement(document, "text:h", {"text:outline-level": str(level)}).text = value
        else:
            for line in value.splitlines():
                ET.SubElement(document, "text:p").text = line

    def section(title, value):
        if value:
            paragraph(title, 2)
            for item in value if isinstance(value, list) else [value]:
                paragraph(item)

    paragraph(content.get("title") or "Dossier juridique", 1)
    paragraph("Dossier de travail confidentiel · " + (content.get("status") or "BROUILLON_A_VALIDER"))
    paragraph(content.get("warning") or WARNING)
    for title, key in BACKGROUND:
        section(title, content.get(key))
    section("Déclarations ajoutées depuis la constitution du dossier", additional_questions(content))
    for index, analysis in enumerate(content.get("legal_analyses") or [], 1):
        if isinstance(analysis, dict):
            section(f"Analyse {index} — {analysis.get('verification_status') or 'NON_VERIFIE'}",
                    [analysis.get("created_at") or "", analysis.get("answer") or ""])
            if analysis.get("source_numbers"):
                paragraph("Sources enregistrées pour cet échange · " + ", ".join(map(str, analysis["source_numbers"])))
    for index, source in enumerate(content.get("legal_sources") or [], 1):
        if not isinstance(source, dict):
            continue
        label, details, url = source_details(source)
        paragraph(f"Source {index} · {label}", 2)
        paragraph(details)
        if url:
            line = ET.SubElement(document, "text:p")
            ET.SubElement(line, "text:a", {"xlink:type": "simple", "xlink:href": url}).text = url
    for title, key in WORK:
        section(title, content.get(key))
    paragraph("Référence interne · " + dossier_id)
    listing = ET.Element("manifest:manifest", {"xmlns:manifest": manifest, "manifest:version": "1.2"})
    for path, mime in (("/", ODT_MIME), ("content.xml", "text/xml")):
        ET.SubElement(listing, "manifest:file-entry", {"manifest:full-path": path, "manifest:media-type": mime})
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", ODT_MIME, compress_type=ZIP_STORED)
        archive.writestr("content.xml", ET.tostring(root, encoding="utf-8", xml_declaration=True))
        archive.writestr("META-INF/manifest.xml", ET.tostring(listing, encoding="utf-8", xml_declaration=True))
    return output.getvalue()
