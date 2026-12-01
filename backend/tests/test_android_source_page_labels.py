from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_native_android_source_titles_include_verified_pdf_page_metadata():
    code = (
        ROOT / "android" / "app" / "src" / "main" / "java"
        / "fr" / "dikevia" / "commercial" / "core" / "api" / "DikeviaApiClient.kt"
    ).read_text(encoding="utf-8")
    assert 'source.optInt("page_start", 0)' in code
    assert 'source.optInt("page_end", 0)' in code
    assert 'firstPage <= 0 -> ""' in code
    assert 'lastPage > firstPage' in code
    assert 'add(title + pageLabel)' in code
