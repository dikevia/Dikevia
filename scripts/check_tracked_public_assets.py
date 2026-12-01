#!/usr/bin/env python3
"""Fail CI if a new unreviewed archive, credential or private key is tracked.

The four existing public historical archives are explicitly pinned by Git blob
SHA-1 to avoid changing runtime imports or Git history as a side effect of this
first, non-destructive audit hardening. They still require a separately planned
privacy/redistribution review. Do not treat this allowlist as permission to
redistribute those archives.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import PurePosixPath

# Existing tracked artifacts: preserve established import/build workflows.
# Their SHA-1 values are Git blob IDs, not assertions about reuse rights.
HISTORICAL_ASSET_BLOBS = {
    "ZipFile_20261130_232628.zip": "b9a7b524f5fdd133b6ab74dd1753d88ccdcd995c",
    "archive/legacy-root/CFDT_JURIS_V3_30_dossier_final_developpeur.zip": "7c578e3d24629b5efe4d5da97c8cb1b80e6aa67d",
    "archive/legacy-root/CGFP_snapshot_2026-10-31.pdf": "a8cefd4b124a10cebbad8c5cc1de8155c1814ca8",
    "corpus_national/legislation/CGFP_snapshot_2026-10-31.pdf": "a8cefd4b124a10cebbad8c5cc1de8155c1814ca8",
}
RESTRICTED_SUFFIXES = {
    ".zip", ".7z", ".rar", ".pdf", ".p12", ".pfx", ".pem",
    ".key", ".jks", ".keystore", ".apk", ".aab",
}


def restriction_reason(path: str, blob_id: str) -> str | None:
    name = PurePosixPath(path).name
    lower_name = name.lower()
    suffix = PurePosixPath(path).suffix.lower()

    if lower_name == ".env" or lower_name.startswith(".env."):
        if lower_name not in {".env.example", ".env.staging.example"}:
            return "configuration locale potentiellement sensible"

    if suffix in RESTRICTED_SUFFIXES:
        allowed_blob = HISTORICAL_ASSET_BLOBS.get(path)
        if allowed_blob != blob_id:
            return "archive ou artefact privé non validé"
    return None


def inspect_tracked_entries(entries: list[tuple[str, str]]) -> list[str]:
    return [
        f"{path}: {reason}"
        for path, blob_id in entries
        if (reason := restriction_reason(path, blob_id)) is not None
    ]


def tracked_entries() -> list[tuple[str, str]]:
    result = subprocess.run(
        ["git", "ls-files", "--stage", "-z"],
        capture_output=True, check=True,
    )
    output = []
    for record in result.stdout.split(b"\0"):
        if not record:
            continue
        metadata, raw_path = record.split(b"\t", 1)
        fields = metadata.decode("ascii").split()
        # Git index entries: <mode> <blob-sha> <stage><TAB><path>.
        if len(fields) != 3:
            raise ValueError("Invalid git index record")
        path = raw_path.decode("utf-8", "surrogateescape")
        output.append((path, fields[1]))
    return output


def main() -> int:
    violations = inspect_tracked_entries(tracked_entries())
    if violations:
        print("Tracked sensitive assets require explicit review:", file=sys.stderr)
        for violation in violations:
            print("  " + violation, file=sys.stderr)
        return 1
    print(
        "Tracked assets OK: no new professional archives or private keys. "
        "Historical pinned assets are NOT cleared for public redistribution."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
