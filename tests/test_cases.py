import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from casework.intent import infer
from casework.sample import sample, seed
from casework.store import Conflict, approve, clock, db, ingest, inspect


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("DB", str(tmp_path / "sandbox.sqlite"))
    for k in ["AGENT_PASSWORD", "SESSION_KEY", "INGRESS_TOKEN"]:
        monkeypatch.setenv(k, k * 4)
    seed()


@pytest.mark.parametrize(
    "ticket,code",
    list(
        enumerate(
            [
                "trace",
                "delay",
                "wait",
                "high",
                "exception",
                "verify",
                "specialist",
                "prior",
            ],
            4821,
        )
    ),
)
def test_routes(ticket, code):
    with db() as c:
        case = inspect(c, ticket)
        assert case["p"]["code"] == code
        if code == "verify":
            assert (
                not case["order"]
                and not case["tracker"]
                and len(case["p"]["refs"]) == 1
            )


def test_reordered():
    with db(True) as c:
        e = sample(0, clock() - timedelta(days=2))["easypost"]
        e["id"] = "evt_older"
        rev = inspect(c, 4821)["rev"]
        assert ingest(c, "easypost", e) == "accepted"
        assert ingest(c, "easypost", e) == "duplicate"
        assert rev == inspect(c, 4821)["rev"]
        e["result"]["status"] = "unknown"
        with pytest.raises(Conflict):
            ingest(c, "easypost", e)


def test_window():
    with db() as c:
        case = inspect(c, 4823)
        end = case["tracker"].tracking_details[-1].datetime + timedelta(days=1)
        assert inspect(c, 4823, end)["p"]["code"] == "trace"
        assert inspect(c, 4823, end - timedelta(seconds=1))["p"]["code"] == "wait"


def test_replay_and_prior_approval():
    with db() as c:
        rev = inspect(c, 4821)["rev"]

    def review(_):
        with db(True) as c:
            return approve(c, 4821, rev, "prepare", "Validated tracking")

    with ThreadPoolExecutor(4) as workers:
        assert len(set(workers.map(review, range(8)))) == 1
    with db(True) as c:
        obj = sample(0)["gorgias"]
        obj["ticket"]["id"] = 4899
        obj["message"]["id"] = 9000
        ingest(c, "gorgias", obj)
        assert inspect(c, 4899)["p"]["code"] == "prior"
        assert c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
        with pytest.raises(Conflict):
            approve(c, 4821, rev, "escalate", "Changed action")


def test_stale_revision():
    with db(True) as c:
        rev = inspect(c, 4821)["rev"]
        obj = sample(0)["order"]
        obj.update(updated_at=clock().isoformat(), refunded=True)
        ingest(c, "order", obj)
        with pytest.raises(Conflict):
            approve(c, 4821, rev, "prepare", "Already refunded")
        assert inspect(c, 4821)["p"]["code"] == "prior"


@pytest.mark.parametrize(
    "message,label",
    [
        ("Where is my missing package?", "missing"),
        ("need a return label", "returns"),
        ("My parcel was smashed", "damaged"),
        ("rainbow banana", "uncertain"),
        ("please change shipping address", "account"),
    ],
)
def test_intents(message, label):
    assert infer(message)["label"] == label


def test_http():
    from casework.app import app

    with TestClient(app) as client:
        assert client.get("/tickets/4821/decision").status_code == 401
        nonce = re.search(
            'name="nonce" value="([^"]+)"', client.get("/login").text
        ).group(1)
        r = client.post(
            "/login", data={"password": os.environ["AGENT_PASSWORD"], "nonce": nonce}
        )
        assert "Delivery disputed" in r.text
        csrf = re.search('name="nonce" value="([^"]+)"', r.text).group(1)
        rev = client.get("/tickets/4821/decision").json()["revision"]
        form = dict(
            revision=rev, choice="prepare", reason="Checked scan", nonce="wrong"
        )
        assert client.post("/tickets/4821/review", data=form).status_code == 403
        form["nonce"] = csrf
        assert (
            "Download approval record"
            in client.post("/tickets/4821/review", data=form).text
        )
        record = client.get("/records/1").json()
        assert record["payload"]["simulation"] is True
        assert record["payload"]["internal_note"]["channel"] == "internal-note"
        assert "receiver" not in record["payload"]["internal_note"]
        assert client.post("/ingress/easypost", json={}).status_code == 401
        h = {"authorization": "Bearer " + os.environ["INGRESS_TOKEN"]}
        assert client.post("/ingress/easypost", headers=h, json={}).status_code == 422
        data = sample(1)["gorgias"]
        data["message"]["from_agent"] = True
        assert client.post("/ingress/gorgias", headers=h, json=data).status_code == 422


def test_mcp():
    import asyncio

    from casework.mcp import api

    result = asyncio.run(api.call_tool("investigate_shipment", {"ticket": 4821}))[1]
    assert result["route"] == "trace"
    assert "CP76230148CA" not in str(result)
    assert asyncio.run(api.list_tools())[0].annotations.readOnlyHint
