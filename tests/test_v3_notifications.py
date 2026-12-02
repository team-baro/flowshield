import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from flowshield.ledger import Ledger
from flowshield.v3_engine import V3Engine
from flowshield.v3_notifications import LEASE_MS
from flowshield.web import create_app


@pytest.fixture
def market(tmp_path):
    ledger = Ledger(tmp_path / "notice.db")
    engine = V3Engine(ledger.path)
    for session, mode, source in [
        ("first", "PAPER", "live"), ("next", "PAPER", "live"),
        ("replay", "REPLAY", "recorded"), ("forced", "PAPER", "synthetic"),
    ]:
        engine.create(session, mode=mode, source=source)
    with engine.connection() as db:
        db.execute("INSERT INTO v3_handoffs VALUES('next','first')")
    api = TestClient(create_app(ledger), headers={"X-FlowShield-Visitor": "a" * 32})
    return engine, api


def settle(db, session, seq, kind="COMPLETED", reason="RECONCILED_PAPER_PAIR"):
    plan = f"{seq:032x}"
    db.execute("INSERT INTO v3_plans VALUES(?,?,?)", (
        session, plan, json.dumps({"policy": "ai_ladder", "quantity": "0.02", "delay_seconds": 0})
    ))
    return db.execute("INSERT INTO v3_events(session,asset,plan_id,kind,reason,at_ms,details) VALUES(?,?,?,?,?,?,?)",
                      (session, "ETH", plan, kind, reason, 1770000000000 + seq,
                       '{"settled_pnl":"-0.05","net_after_reserve":"-0.10"}')).lastrowid


def call(api, session="first", token="1", event=None, visitor="a"):
    path = f"/api/v3/sessions/{session}/notifications/"
    body = {"delivery": token * 32}
    if event is not None:
        body["event_id"] = event
    return api.post(path + ("ack" if event is not None else "claim"), json=body,
                    headers={"X-FlowShield-Visitor": visitor * 32})


def test_only_committed_live_pairs_and_first_across_windows(market):
    engine, api = market
    with engine.connection() as db:
        settle(db, "replay", 1)
        settle(db, "forced", 2)
        settle(db, "first", 3, "CANDIDATE", "SIGNAL")
    for session in ("replay", "forced"):
        assert call(api, session).json() == {"notification": None, "done": True}
    with engine.connection() as db:
        seq = settle(db, "first", 4)
        assert call(api).json() == {"notification": None, "done": False}
        settle(db, "next", 5)
    first = call(api, "next").json()["notification"]
    assert first["session"] == "first" and first["event_id"] == seq
    assert first["policy"] == "ai_ladder" and first["settled_pnl"] == "-0.05"
    assert first["quantity"] == "0.02" and first["net_after_reserve"] == "-0.10"
    assert call(api, "first").json()["notification"] == first
    assert call(api, "replay", event=seq).status_code == 404
    assert call(api, event=seq, visitor="b").status_code == 409
    assert call(api, event=seq).is_success and call(api, "next", event=seq).is_success
    assert call(api, "next").json() == {"notification": None, "done": True}
    assert call(api, "next", visitor="b").json()["notification"]["display_key"] != first["display_key"]


def test_concurrent_delivery_and_retry_of_unacknowledged_receipt(market, monkeypatch):
    engine, api = market
    with engine.connection() as db:
        seq = settle(db, "first", 1)
    clock = [1770000000000]
    monkeypatch.setattr("flowshield.v3_notifications.now_ms", lambda: clock[0])
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda token: call(api, token=token).json()["notification"], ["1", "2"]))
    assert sum(row is not None for row in responses) == 1
    previous = "1" if responses[0] else "2"
    new = "2" if responses[0] else "1"
    assert call(api, token=previous).json()["notification"]["event_id"] == seq
    clock[0] += LEASE_MS + 1
    assert call(api, token=new).json()["notification"]["event_id"] == seq
    assert call(api, token=previous, event=seq).status_code == 409
    assert call(api, token=new, event=seq).is_success
    with engine.connection() as db:
        state = db.execute("SELECT attempts,last_missed_ms,received_ms FROM v3_notification_delivery").fetchone()
        assert tuple(state) == (2, clock[0] - 1, clock[0])
        assert db.execute("SELECT count(*) FROM v3_events WHERE kind='COMPLETED'").fetchone()[0] == 1
