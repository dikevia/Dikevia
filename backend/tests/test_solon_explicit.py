"""Retired model prefixes are rejected before database access."""
import pytest
from fastapi import HTTPException


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["GEMMA ON: ", "JURIS IA ON: ", "SOLON ON: ", "SOLON OFF: "])
async def test_retired_experiment_rejected_before_database(monkeypatch, prefix):
    from app import main
    from app.schemas import AskRequest

    def unexpected():
        pytest.fail("Retired experiment must not access the database")

    monkeypatch.setattr(main, "get_pool", unexpected)
    with pytest.raises(HTTPException) as exc:
        await main.ask(AskRequest(question=prefix + "Question publique", employer="NATIONAL"), ctx=None)
    assert exc.value.status_code == 403
