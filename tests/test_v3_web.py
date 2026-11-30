import pytest
from fastapi.testclient import TestClient

from flowshield.ledger import Ledger
from flowshield.v3_engine import V3Engine
from flowshield.web import create_app


@pytest.fixture
def api(tmp_path):
    ledger = Ledger(tmp_path / "api.sqlite3")
    V3Engine(ledger.path).create("run")
    return TestClient(create_app(ledger), headers={"X-FlowShield-Visitor": "a" * 32})


ROOT = "/api/v3/sessions/run"


@pytest.mark.parametrize(
    ("prompt", "key", "expected"),
    [
        ("Set position size to 25 USDT", "max_notional", 25),
        ("Set trade cooldown to 20 seconds", "cooldown_seconds", 20),
        ("Change risk appetite to 0.5 USDT", "max_loss", "0.5"),
        ("Target ETH only", "assets", ["ETH"]),
    ],
)
def test_confirmed_controls_and_private_history(api, prompt, key, expected):
    proposal = api.post(ROOT + "/chat", json={"message": prompt}).json()["proposal"]
    assert api.get(ROOT).json()["version"] == 1
    assert proposal["changes"][key] == expected
    body = {"proposal": proposal["id"]}
    outsider = {"X-FlowShield-Visitor": "b" * 32}
    assert api.get(ROOT + "/chat", headers=outsider).json()["messages"] == []
    assert api.post(ROOT + "/confirm", json=body, headers=outsider).status_code == 404
    for _ in range(2):
        assert api.post(ROOT + "/confirm", json=body).status_code == 200
    snapshot = api.get(ROOT).json()
    assert snapshot["version"] == 2 and snapshot["settings"][key] == expected
    assert len(api.get(ROOT + "/chat").json()["messages"]) == 3


def test_competing_proposal_cannot_overwrite_a_new_setting(api):
    def propose(n):
        return api.post(
            ROOT + "/chat", json={"message": f"Set position size to {n}"}
        ).json()["proposal"]["id"]

    first, second = propose(50), propose(25)
    assert api.post(ROOT + "/confirm", json={"proposal": first}).is_success
    assert api.post(ROOT + "/confirm", json={"proposal": second}).status_code == 409
    assert api.get(ROOT).json()["settings"]["max_notional"] == 50


def test_invalid_settings_and_positions(api):
    assert (
        api.post(
            ROOT + "/chat", json={"message": "Set risk appetite to 999"}
        ).status_code
        == 422
    )
    assert (
        "ETH"
        in api.post(ROOT + "/chat", json={"message": "Show positions and P&L"}).json()[
            "text"
        ]
    )
    assert api.get("/api/v3/sessions/unknown").status_code == 404


def test_plan_history_and_results_cover_entire_run(tmp_path):
    from flowshield.v3_runner import seed_runs

    ledger = Ledger(tmp_path / "results.sqlite3")
    engine = V3Engine(ledger.path)
    seed_runs(engine)
    client = TestClient(create_app(ledger))
    url = "/api/v3/sessions/hedge-lab"
    with engine.connection() as db:
        oldest = db.execute(
            "SELECT id FROM v3_plans WHERE session=? ORDER BY rowid LIMIT 1",
            ("hedge-lab",),
        ).fetchone()[0]
    trace = client.get(url + "/plans/" + oldest).json()
    assert trace["plan"]["id"] == oldest
    assert trace["events"][0]["kind"] == "CANDIDATE"
    assert all(e["plan_id"] == oldest for e in trace["events"])
    results = client.get(url + "/results").json()
    assert (
        len(results["accounts"]) == 18
        and results["last_event_ms"] > results["first_event_ms"]
    )
    assert any(a["selected_plans"] and a["completed"] for a in results["accounts"])


def test_live_market_read_is_scoped_to_supported_assets(api, monkeypatch):
    observed = []

    def read(asset):
        observed.append(asset)
        return {"status": "ok", "asset": asset}

    monkeypatch.setattr("flowshield.v3_probe.probe", read)
    assert api.get("/api/v3/market/ETH").json() == {"status": "ok", "asset": "ETH"}
    assert api.get("/api/v3/market/OTHER").status_code == 422
    assert observed == ["ETH"]
