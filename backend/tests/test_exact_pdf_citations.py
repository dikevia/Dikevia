"""Citation pages must correspond to passages actually selected by Juris."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_juris_keeps_exact_pdf_page_provenance_through_the_api():
    corpus = (ROOT / "backend/app/legal_corpus.py").read_text(encoding="utf-8")
    orchestrator = (ROOT / "backend/app/orchestrator.py").read_text(encoding="utf-8")
    assert "AS page_numbers" in corpus
    assert "selected_chunks.page_numbers" in corpus
    assert '"page_numbers": item.get("page_numbers")' in orchestrator
    assert "NON_NORMATIVE_CONTEXT_ONLY" in orchestrator


def test_native_android_labels_only_pages_returned_by_the_backend():
    source = (
        ROOT / "android/app/src/main/java/fr/dikevia/commercial"
        / "core/api/DikeviaApiClient.kt"
    ).read_text(encoding="utf-8")
    assert 'source.optJSONArray("page_numbers")' in source
    assert '.filter { it > 0 }' in source
    assert '.distinct()' in source
    assert '.sorted()' in source
    assert 'exactPages.joinToString(", ")' in source
    assert 'exactPages.size > 1' in source
    assert 'exactPages.size == 1' in source
