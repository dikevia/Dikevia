"""Keep the already-indexed third-party archive out of API container images."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_render_docker_image_does_not_bundle_full_cig_pdf_archive():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    exclusions = {line.strip() for line in ignore if line.strip() and not line.startswith("#")}

    assert "COPY ZipFile_20261130_232628.zip" not in dockerfile
    assert "ZipFile_20261130_232628.zip" in exclusions
    assert ".git" in exclusions
    assert ".env" in exclusions
    assert ".env.*" in exclusions
    # Keep runtime code and its controlled retrieval path unchanged.
    assert "COPY backend /srv/backend" in dockerfile
    assert "COPY scripts /srv/scripts" in dockerfile
    assert "COPY database /srv/database" in dockerfile
