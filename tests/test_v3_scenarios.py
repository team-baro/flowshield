from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from flowshield.ledger import Ledger
from flowshield.v3_engine import V3Engine
from flowshield.v3_market import read_recording
from flowshield.v3_scenarios import scenario_answer
from flowshield.web import create_app


def test_size_scenario_via_chat_uses_recorded_exact_quotes_without_proposal(tmp_path):
    path = tmp_path / "paper.sqlite"
    engine = V3Engine(path)
    engine.create("run", mode="REPLAY", source="recorded")
    f = next(row for row in read_recording(Path("config/v3-demo.jsonl")) if row["asset"] == "ETH" and not row["error"])
    engine.ingest("run", f)
    client = TestClient(create_app(Ledger(path)), headers={"X-FlowShield-Visitor": "a" * 32})
    snapshot = engine.snapshot("run")
    response = client.post("/api/v3/sessions/run/chat", json={"message": "Compare ETH position sizes of 25 and 50 USDT"})
    assert response.status_code == 200
    result = response.json()
    assert "proposal" not in result and engine.snapshot("run") == snapshot
    text = result["text"]
    assert f"block {f['block']}" in text and "recorded" in text and "modeled Global" in text
    q = next(q for q in f["quotes"] if Decimal(q["notional"]) == 50)
    net = (Decimal(q["cex_sell"]) * Decimal(".9995") * Decimal(".9988")
           - Decimal(q["dex_buy"]) * Decimal("1.0005") - Decimal(".06"))
    assert f"{net:+.4f}" in text
    for source in ("live", "synthetic"):
        changed = snapshot | {"source": source, "status": "RUNNING"}
        reply = scenario_answer(changed, "compare eth position sizes", ["ETH"])
        assert "no usable HashKey market observation" in reply and "buying on HSKSwap gives" not in reply


def test_quantity_gap_and_frequency_are_never_filled_with_invented_results():
    settings = {"assets": ["ETH"], "max_notional": 50, "cooldown_seconds": 10}
    snap = {"settings": settings, "market": {}, "source": "recorded"}
    original = deepcopy(snap)
    assert "Current cooldown is 10" in scenario_answer(snap, "what if i increase cooldown to 30 seconds", ["ETH"])
    assert "future fees" in scenario_answer(snap, "what if i enable btc only", ["BTC"])
    assert scenario_answer(snap, "set position size to 25 usdt", ["ETH"]) is None
    assert snap == original
