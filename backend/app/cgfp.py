"""Recherche documentaire dans l'index article/page du snapshot CGFP.

Les résultats sont des pistes documentaires. Le snapshot n'est pas une source
suffisante pour certifier la version applicable à une date donnée.
"""
from __future__ import annotations
import json
import math
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from collections import Counter

DEFAULT_INDEX = Path(os.getenv("CGFP_INDEX_PATH") or (Path(__file__).resolve().parents[2] / "corpus_national/index/CGFP_articles_2026-10-31.json"))
STOPWORDS = {"dans", "avec", "pour", "par", "sur", "une", "des", "les", "aux", "est", "sont", "que", "qui", "quoi", "quel", "quelle", "quels", "quelles", "comment", "quand", "doit", "peut", "faire", "fait", "agent", "agents", "fonction", "fonctionnaire", "fonctionnaires", "territorial", "territoriaux", "territoriale", "territoriales", "collectivite", "collectivites", "public", "publique", "publiques", "publics", "article", "code"}
ARTICLE_REF = re.compile(r"\b([LDR]\s*\.?\s*\d+(?:-\d+)*)\b", re.I)
TOKEN = re.compile(r"[a-z0-9]{2,}")

_PAGE_BANNER_RE = re.compile(
    r"^Code général de la fonction publique\s*[-–—]\s*Dernière modification\b.*\bDocument généré(?:\s|$).*$",
    re.IGNORECASE,
)
_STRUCTURAL_HEADING_RE = re.compile(
    r"^(?:PARTIE\s+(?:LÉGISLATIVE|RÉGLEMENTAIRE)|"
    r"(?:LIVRE|TITRE|CHAPITRE|SECTION|SOUS-SECTION|PARAGRAPHE)\s+"
    r"(?:[IVXLCDM]+(?:er|e)?|\d+(?:er|e)?)(?:\s*[:：-].*)?)$",
    re.IGNORECASE,
)


def clean_cgfp_article_text(value: str) -> str:
    """Remove PDF running headers and trailing navigation headings, not legal paragraphs."""
    lines = [line.strip() for line in str(value or "").splitlines()]
    lines = [
        line for line in lines
        if line
        and not _PAGE_BANNER_RE.match(line)
        and line.casefold() != "code général de la fonction publique"
    ]
    # The PDF extractor carries the next chapter/section heading into the
    # preceding article. Headings can wrap over multiple lines, so remove a
    # short terminal heading block as well as single-line headings. Never
    # remove headings followed by substantive article text.
    while lines:
        if _STRUCTURAL_HEADING_RE.match(lines[-1]):
            lines.pop()
            continue
        heading_start = next(
            (
                index for index in range(len(lines) - 2, max(-1, len(lines) - 5), -1)
                if _STRUCTURAL_HEADING_RE.match(lines[index])
            ),
            None,
        )
        if heading_start is None:
            break
        trailing_heading = lines[heading_start:]
        if (
            len(trailing_heading) <= 4
            and all(len(line) <= 180 and not re.search(r"[.!?;]$", line) for line in trailing_heading)
        ):
            del lines[heading_start:]
            continue
        break
    return "\n".join(lines).strip()



def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.lower())
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def tokenize(value: str) -> list[str]:
    """Normalize common French plural forms without changing invariant words."""
    tokens = []
    invariant_or_ambiguous = {
        "apres", "assez", "aussi", "bas", "bois", "bras", "cas", "corps",
        "cours", "dehors", "dessous", "dessus", "fois", "frais", "gros",
        "jus", "moins", "plus", "prix", "propos", "sens", "temps", "tous",
        "vers",
    }
    for token in TOKEN.findall(normalize(value)):
        if token in STOPWORDS:
            continue
        singular = (
            token[:-1]
            if len(token) > 4 and token.endswith("s") and token not in invariant_or_ambiguous
            else token
        )
        if singular not in STOPWORDS:
            tokens.append(singular)
    return tokens


@lru_cache(maxsize=1)
def load_index() -> dict:
    if not DEFAULT_INDEX.is_file():
        raise FileNotFoundError(f"Index CGFP absent : {DEFAULT_INDEX}")
    data = json.loads(DEFAULT_INDEX.read_text(encoding="utf-8"))
    if data.get("source_id") != "FR-CGFP-2026-10-31" or not isinstance(data.get("articles"), list):
        raise ValueError("Format ou provenance de l'index CGFP invalide.")
    if not data["articles"]:
        raise ValueError("Index CGFP vide.")
    return data


@lru_cache(maxsize=1)
def _search_corpus() -> dict:
    data = load_index()
    docs = []
    df = Counter()
    total_length = 0
    by_ref = {}
    for article in data["articles"]:
        ref = re.sub(r"\s+", "", str(article.get("article", ""))).upper()
        if not re.fullmatch(r"[LDR]\d+(?:-\d+)*", ref):
            continue
        cleaned_text = clean_cgfp_article_text(article.get("text", ""))
        terms = tokenize(cleaned_text)
        counts = Counter(terms)
        for term in counts:
            df[term] += 1
        total_length += len(terms)
        item = {"article": ref, "page_start": int(article["page_start"]),
                "page_end": int(article["page_end"]), "text": cleaned_text,
                "terms": counts, "length": len(terms)}
        docs.append(item)
        by_ref[ref] = item
    if not docs:
        raise ValueError("Aucun article exploitable dans l'index CGFP.")
    return {"docs": docs, "df": df, "avgdl": total_length / len(docs), "by_ref": by_ref}


def _excerpt(text: str, query_terms: set[str], max_chars: int = 1800) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= max_chars:
        return clean
    normalized = normalize(clean)
    positions = [normalized.find(term) for term in query_terms if normalized.find(term) >= 0]
    start = max(0, (min(positions) if positions else 0) - max_chars // 4)
    # Keep a readable boundary while retaining the most useful query context.
    start = clean.rfind(" ", 0, start) + 1 if start else 0
    end = min(len(clean), start + max_chars)
    end = clean.rfind(" ", start, end) if end < len(clean) else end
    return ("…" if start else "") + clean[start:end].strip() + ("…" if end < len(clean) else "")


def get_cgfp_article(article_ref: str) -> dict | None:
    ref = re.sub(r"\s+", "", article_ref).upper().replace(".", "")
    if not re.fullmatch(r"[LDR]\d+(?:-\d+)*", ref):
        return None
    data = load_index()
    item = _search_corpus()["by_ref"].get(ref)
    if not item:
        return None
    return {"source_id": data["source_id"], "article": item["article"],
            "page_start": item["page_start"], "page_end": item["page_end"],
            "text": item["text"], "source_file": data["source_file"],
            "source_sha256": data["source_sha256"],
            "verification_status": data["verification_status"]}


def search_cgfp(query: str, limit: int = 8) -> dict:
    data = load_index()
    corpus = _search_corpus()
    normalized_query = normalize(query)
    refs = {re.sub(r"\s+", "", m.group(1)).upper().replace(".", "") for m in ARTICLE_REF.finditer(query)}
    terms = tokenize(query)
    unique_terms = set(terms)
    if not refs and not unique_terms:
        return {"source": {k: data[k] for k in ("source_id", "source_file", "source_sha256", "page_count", "article_count", "snapshot_modified_at", "generated_at", "verification_status")}, "results": []}
    n = len(corpus["docs"])
    avgdl = corpus["avgdl"] or 1
    phrase = " ".join(terms)
    results = []
    for doc in corpus["docs"]:
        score = 10000.0 if doc["article"] in refs else 0.0
        for term in unique_terms:
            tf = doc["terms"].get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - corpus["df"][term] + 0.5) / (corpus["df"][term] + 0.5))
            k1, b = 1.5, 0.75
            denom = tf + k1 * (1 - b + b * doc["length"] / avgdl)
            score += idf * (tf * (k1 + 1) / denom)
        body_norm = normalize(doc["text"])
        if phrase and len(phrase) >= 5 and phrase in body_norm:
            score += 2.5
        if unique_terms and unique_terms.issubset(doc["terms"].keys()):
            score += 1.0
        if score <= 0:
            continue
        results.append({"article": doc["article"], "page_start": doc["page_start"],
                        "page_end": doc["page_end"],
                        "excerpt": _excerpt(doc["text"], unique_terms),
                        "score": round(score, 4), "source_id": data["source_id"]})
    results.sort(key=lambda item: (-item["score"], item["article"]))
    return {"source": {k: data[k] for k in ("source_id", "source_file", "source_sha256", "page_count", "article_count", "snapshot_modified_at", "generated_at", "verification_status")},
            "results": results[:max(1, min(int(limit), 20))]}
