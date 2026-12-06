import hashlib
import importlib.util
from pathlib import Path
import sys
import uuid
from contextlib import asynccontextmanager

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    spec = importlib.util.spec_from_file_location("graph_backfill_test", SCRIPTS / "backfill_legal_version_citations.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
finally:
    sys.path.remove(str(SCRIPTS))


class FakeConnection:
    def __init__(self):
        self.role = {"name": "cfdt_juris_ingest", "rolsuper": False, "rolbypassrls": False}
        self.marker = script.STAGING_MARKER
        self.table = True
        self.writes = []
        self.readonly_modes = []
        self.identifier = uuid.uuid4()

    async def fetchrow(self, sql):
        return self.role

    async def fetchval(self, sql, *args):
        return self.marker if "staging_guard" in sql else self.table

    @asynccontextmanager
    async def transaction(self, **kwargs):
        self.readonly_modes.append(kwargs["readonly"])
        yield

    async def fetch(self, sql, cursor, size):
        if cursor:
            return []
        text = "Article L612-1 du CGFP."
        return [{
            "version_id": self.identifier,
            "source_id": "guide-public", "source_type": "INSTITUTIONAL_GUIDANCE",
            "source_key": "CDG35", "source_registry_status": "CONDITIONAL",
            "source_full_text_ingestion_allowed": True,
            "raw_metadata": '{"source_registry_status":"APPROVED","reuse_status":"REUSE_APPROVED"}',
            "raw_payload": "{}", "full_text": text,
            "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
        }]

    async def execute(self, sql, *args):
        self.writes.append(args)
        return "INSERT 0 1"


@pytest.mark.asyncio
async def test_dry_run_aggregates_without_writing():
    conn = FakeConnection()
    result = await script.backfill(conn, limit=1)
    assert result["mode"] == "DRY_RUN"
    assert result["candidate_edges_by_collection"] == {"CDG35": 1}
    assert conn.writes == [] and conn.readonly_modes == [True]
    assert result["next_after"] == str(conn.identifier)


@pytest.mark.asyncio
async def test_apply_requires_migration_and_guarded_role():
    conn = FakeConnection()
    conn.table = False
    with pytest.raises(RuntimeError, match="Migration 040"):
        await script.backfill(conn, limit=1, apply=True)
    conn.table = True
    conn.role["rolbypassrls"] = True
    with pytest.raises(RuntimeError, match="staging ingestion"):
        await script.backfill(conn, limit=1, apply=True)
    conn.role["rolbypassrls"] = False
    result = await script.backfill(conn, limit=1, apply=True)
    assert result["counts"]["inserted_edges"] == 1
    assert conn.writes[0][2:] == ("CGFP_ARTICLE", "L612-1")
    assert conn.readonly_modes == [False]


@pytest.mark.asyncio
async def test_wrong_staging_and_excessive_limit_fail_closed():
    conn = FakeConnection()
    conn.marker = "production"
    with pytest.raises(RuntimeError):
        await script.backfill(conn, limit=1)
    with pytest.raises(ValueError):
        await script.backfill(conn, limit=1001)
    assert conn.writes == []
