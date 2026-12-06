from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.solon_probe import build_solon_probe_router

TOKEN = "a" * 64
BASE = "/api/v1/internal/solon-probe"
AUTH = {"Authorization": "Bearer " + TOKEN}


def client():
    app = FastAPI()
    app.include_router(build_solon_probe_router(TOKEN))
    return TestClient(app)


def test_invalid_token_fails_closed():
    with pytest.raises(ValueError):
        build_solon_probe_router("")


def test_fixture_requires_authentication():
    c = client()
    assert c.get(BASE + "/fixture").status_code == 401
    assert c.get(BASE + "/fixture", headers={"Authorization": "Bearer " + "b" * 64}).status_code == 401
    r = c.get(BASE + "/fixture", headers=AUTH)
    assert r.status_code == 200
    assert len(r.json()["passages"]) == 3


def test_probe_accepts_only_scores_and_reports_actual_top1():
    c = client()
    rows = [{"index": 0, "score": .3}, {"index": 1, "score": .2}, {"index": 2, "score": .1}]
    assert c.post(BASE + "/result", json={"ranking": rows}).status_code == 401
    assert c.post(BASE + "/result", json={"ranking": rows}, headers=AUTH).json()["expected_top1"] is True
    rows[0]["index"], rows[1]["index"] = 1, 0
    assert c.post(BASE + "/result", json={"ranking": rows}, headers=AUTH).json()["expected_top1"] is False


@pytest.mark.parametrize("rows", [
    [{"index": 0, "score": .3}] * 3,
    [{"index": 0, "score": .1}, {"index": 1, "score": .3}, {"index": 2, "score": .2}],
    [{"index": 0, "score": 2}, {"index": 1, "score": .3}, {"index": 2, "score": .2}],
])
def test_bad_ranking_rejected(rows):
    assert client().post(BASE + "/result", json={"ranking": rows}, headers=AUTH).status_code == 400


def test_oversize_and_extra_payload_rejected():
    c = client()
    assert c.post(BASE + "/result", content=b"x"*4097, headers=AUTH).status_code == 413
    assert c.post(BASE + "/result", json={"ranking": [], "query": "extra"}, headers=AUTH).status_code == 400
