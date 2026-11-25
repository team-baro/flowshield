from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flowshield.config import Config
from flowshield.demo import sample
from flowshield.ledger import Ledger
from flowshield.web import create_app


@pytest.fixture
def dashboard(tmp_path):
    ledger = Ledger(tmp_path / "flowshield.sqlite3")
    config = Config.load(Path(__file__).resolve().parents[1] / "config" / "paper-v0.2.yaml")
    ledger.create("demo", config, "demo")
    ledger.setup_market("demo", {"quantity_precision": 0, "source": "demo"})
    for observation in sample():
        ledger.append("demo", observation)
    ledger.finish("demo")
    return ledger, tmp_path / "react"


def test_dashboard_serves_built_assets_and_direct_session_routes(dashboard):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    asset_path = frontend / "assets" / "index-D3m0ab.js"
    asset_path.parent.mkdir(parents=True)
    asset_path.write_text("export const name = 'FlowShield';")
    document = '<html><div id="root"></div><script type="module" src="/assets/index-D3m0ab.js"></script></html>'
    (frontend / "index.html").write_text(document)

    for path in ("/", "/sessions/demo"):
        page = client.get(path)
        assert page.status_code == 200
        assert page.text == document
        assert page.headers["cache-control"] == "no-cache"
    asset = client.get("/assets/index-D3m0ab.js")
    assert asset.is_success and asset.text == asset_path.read_text()
    assert asset.headers["content-type"].split(";")[0] in {"text/javascript", "application/javascript"}
    assert client.head("/assets/index-D3m0ab.js").headers["etag"] == asset.headers["etag"]
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/sessions/missing").status_code == 404


def test_dashboard_without_build_preserves_api_and_reports_install(dashboard):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    for path in ("/", "/sessions/demo"):
        page = client.get(path)
        assert page.status_code == 503
        assert '<html lang="en">' in page.text
        assert "npm --prefix frontend run dev" in page.text
        assert page.headers["cache-control"] == "no-store"
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/docs").is_success


def test_dashboard_api_exposes_replay_and_evidence(dashboard):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    data = client.get("/api/sessions/latest").json()
    assert data["session"]["mode"] == "demo"
    assert {account["cost"] for account in data["accounts"]} == {"base", "stress"}
    assert len(data["accounts"]) == 8

    point = data["series"][-1]
    assert client.get(f"/api/sessions/demo/observations/{point['observation']}").is_success
    assert client.get(f"/api/sessions/demo/events/{point['event']}").is_success

    latest = client.get("/api/sessions/demo/events?limit=5").json()
    following = client.get(f"/api/sessions/demo/events?after={latest['cursor']}").json()
    assert following == {"items": [], "cursor": latest["cursor"]}
    export = client.get("/api/sessions/demo/export")
    assert export.is_success
    assert export.headers["Content-Disposition"] == 'attachment; filename="flowshield-demo.json"'
    assert export.json()["observations"]


@pytest.mark.parametrize(("message", "expected"), [
    ("Why was a trade rejected?", "paired paper trades"),
    ("Show balances and PnL", "Net paper PnL"),
    ("Compare strategies", "Paper results using base costs"),
    ("현재 잔고 알려줘", "Net paper PnL"),
])
def test_chat_answers_with_ledger_evidence_in_english(dashboard, monkeypatch, message, expected):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    monkeypatch.setenv("FLOWSHIELD_LLM_URL", "https://classifier.example.invalid")
    monkeypatch.setenv("FLOWSHIELD_LLM_MODEL", "fixture")

    def unexpected_classifier_call(*args, **kwargs):
        raise AssertionError("Built-in commands must be handled without an LLM call")

    monkeypatch.setattr("flowshield.chat.httpx.post", unexpected_classifier_call)
    response = client.post("/api/sessions/demo/chat", json={"message": message})
    assert response.is_success
    assert expected in response.json()["text"]
    evidence = response.json()["evidence"][0]
    event = client.get(f"/api/sessions/demo/events/{evidence['event']}")
    assert event.is_success
    if message == "Why was a trade rejected?":
        assert event.json()["kind"] == "REJECTED"
    assert client.get(f"/api/sessions/demo/observations/{evidence['observation']}").is_success


@pytest.mark.parametrize(("command", "field", "before", "after"), [
    ("Set polling interval to 10 seconds", "poll_seconds", 5, 10),
    ("Set order size to 25 USDT", "notional", "50", "25"),
    ("Set loss budget to 1 USDT", "max_loss", "2", "1"),
    ("Disable HSK", "enabled", True, False),
    ("관측 주기를 10초로 변경해줘", "poll_seconds", 5, 10),
])
def test_confirmation_applies_one_version_and_rejects_reuse(dashboard, command, field, before, after):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    chat, state, endpoint = "/api/sessions/demo/chat", "/api/sessions/demo", "/api/sessions/demo/config/confirm"
    suggestion = client.post(chat, json={"message": command})
    assert suggestion.is_success
    proposal = suggestion.json()["proposal"]
    assert suggestion.json()["text"].startswith("Confirm to ")
    assert proposal["changes"] == {field: after}
    assert client.get(state).json()["session"][field] == before
    assert client.post(endpoint, json={"proposal": proposal["id"]}).json()["version"] == 2
    assert client.get(state).json()["session"][field] == after
    duplicate = client.post(endpoint, json={"proposal": proposal["id"]})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Settings have changed. Request a new proposal and try again."
    unchanged = client.post(chat, json={"message": command})
    assert unchanged.status_code == 409
    assert unchanged.json()["detail"] == "Those settings are already applied."


def test_chat_can_enable_hsk_after_it_is_disabled(dashboard):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    chat, endpoint = "/api/sessions/demo/chat", "/api/sessions/demo/config/confirm"
    off = client.post(chat, json={"message": "Disable HSK"}).json()["proposal"]
    assert client.post(endpoint, json={"proposal": off["id"]}).is_success
    response = client.post(chat, json={"message": "Enable HSK"})
    assert response.is_success and "enable HSK" in response.json()["text"]
    proposal = response.json()["proposal"]
    assert proposal["changes"] == {"enabled": True}
    assert client.post(endpoint, json={"proposal": proposal["id"]}).json()["version"] == 3
    assert client.get("/api/sessions/demo").json()["session"]["enabled"] is True


@pytest.mark.parametrize(("command", "detail"), [
    ("Enable AVAX", "HSK is the only supported asset."),
    ("Add LINK as a target asset", "HSK is the only supported asset."),
    ("Set target asset to AVAX", "HSK is the only supported asset."),
    ("Set order size to 25 HSK", "Enter this setting in USDT."),
    ("Set polling interval to 1 minute", "Enter this setting in whole seconds."),
    ("Set polling interval to 3 seconds", "a whole-second polling interval"),
    ("Set loss budget to 3 USDT", "up to 2 USDT"),
])
def test_chat_rejects_invalid_commands_in_english(dashboard, command, detail):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    response = client.post("/api/sessions/demo/chat", json={"message": command})
    assert response.status_code == 422
    assert detail in response.json()["detail"]


def test_chat_explains_empty_market_when_no_observation_is_valid(dashboard):
    ledger, frontend = dashboard
    _, config = ledger.snapshot("demo")
    ledger.create("waiting", config, "demo")
    observation = next(item for item in sample() if item.error == "STALE")
    ledger.append("waiting", observation)
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    response = client.post("/api/sessions/waiting/chat", json={"message": "Why was a trade rejected?"}).json()
    assert "no valid market observations" in response["text"]
    assert "stale quote or block (1)" in response["text"]
    assert response["evidence"]


def test_empty_session_list_has_english_message(tmp_path):
    ledger = Ledger(tmp_path / "empty.sqlite3")
    client = TestClient(create_app(ledger, frontend_dir=tmp_path / "react"))
    response = client.get("/api/sessions/latest")
    assert response.status_code == 404
    assert response.json()["detail"] == "There are no recorded sessions yet."


def test_routes_reject_invalid_requests(dashboard):
    ledger, frontend = dashboard
    client = TestClient(create_app(ledger, frontend_dir=frontend))
    missing = client.get("/api/sessions/missing")
    assert missing.status_code == 404
    assert "could not be found" in missing.json()["detail"]
    assert client.get("/api/sessions/demo/events?limit=1000").status_code == 422
    blank = client.post("/api/sessions/demo/chat", json={"message": " "})
    assert blank.status_code == 422
    assert blank.json()["detail"] == "Enter a message between 1 and 500 characters."
    assert client.get("/", headers={"Host": "untrusted.example"}).status_code == 400
