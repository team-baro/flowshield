from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock

import pytest
from fastapi.testclient import TestClient

from flowshield.config import Config
from flowshield.conversations import Conversations
from flowshield.demo import sample
from flowshield.ledger import Ledger
from flowshield.web import create_app

API = "/api/sessions/market/conversations"
CONFIRM = "/api/sessions/market/config/confirm"


@pytest.fixture
def market_sessions(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    config = Config.load(Path(__file__).resolve().parents[1] / "config" / "paper-v0.2.yaml")
    ledger.create("market", config, "demo")
    ledger.create("second-market", config, "demo")
    for point in sample():
        ledger.append("market", point)
    return ledger, TestClient(create_app(ledger))


def create_conversation(client):
    response = client.post(API)
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "New conversation" and body["created_ms"] == body["updated_ms"]
    return f"{API}/{body['id']}"


def post_message(client, path, message, request_id="unique-request"):
    return client.post(f"{path}/messages", json={"message": message, "request_id": request_id})


def test_conversation_messages_and_evidence_survive_app_restart(market_sessions):
    ledger, client = market_sessions
    assert client.get(API).json() == {"items": []}
    path = create_conversation(client)
    assert client.get(path).json()["messages"] == []
    response = post_message(client, path, "Why was a trade rejected?")
    assert response.is_success
    history = response.json()
    assert history["conversation"]["title"] == "Why was a trade rejected?"
    user, assistant = history["messages"]
    assert [user["role"], assistant["role"]] == ["user", "assistant"]
    assert user["text"] == "Why was a trade rejected?"
    assert user["request_id"] == assistant["request_id"] == "unique-request"
    assert user["id"] != assistant["id"]
    assert history["conversation"]["created_ms"] <= user["created_ms"] <= assistant["created_ms"]
    evidence = assistant["evidence"][0]
    assert client.get(f"/api/sessions/market/events/{evidence['event']}").is_success
    assert client.get(f"/api/sessions/market/observations/{evidence['observation']}").is_success

    restarted = TestClient(create_app(Ledger(ledger.path)))
    assert restarted.get(path).json() == history
    assert restarted.get(API).json() == {"items": [history["conversation"]]}


def test_conversation_is_scoped_to_a_market_session(market_sessions):
    _, client = market_sessions
    path = create_conversation(client)
    wrong = path.replace("/market/", "/second-market/")
    assert client.get(wrong).status_code == 404
    assert post_message(client, wrong, "Show balances and PnL").status_code == 404
    assert client.get("/api/sessions/second-market/conversations").json() == {"items": []}
    assert client.post("/api/sessions/missing/conversations").status_code == 404
    assert client.get("/api/sessions/missing/conversations").status_code == 404
    assert [entry["id"] for entry in client.get("/api/sessions").json()["items"]] == ["second-market", "market"]


def test_follow_up_reuses_the_previous_question_after_restart(market_sessions):
    ledger, client = market_sessions
    path = create_conversation(client)
    initial = post_message(client, path, "Show balances and PnL").json()["messages"][-1]
    assert initial["kind"] == "positions" and initial["account_id"] == "base/relaxed_0bps"
    restarted = TestClient(create_app(Ledger(ledger.path)))
    response = post_message(restarted, path, "What about stress?", "follow-up").json()["messages"][-1]
    assert response["kind"] == "positions" and response["account_id"] == "stress/relaxed_0bps"
    assert response["evidence"]


def test_older_turns_can_be_loaded_as_complete_pages(market_sessions, monkeypatch):
    _, client = market_sessions
    monkeypatch.setattr("flowshield.conversations.PAGE_TURNS", 2)
    path = create_conversation(client)
    for index in range(3):
        assert post_message(client, path, "Show balances and PnL", f"turn-{index}").is_success
    latest = client.get(path).json()
    assert [message["request_id"] for message in latest["messages"]] == ["turn-1", "turn-1", "turn-2", "turn-2"]
    earlier = client.get(path, params={"before": latest["next_before"]}).json()
    assert [message["request_id"] for message in earlier["messages"]] == ["turn-0", "turn-0"]
    assert "next_before" not in earlier


def test_replayed_request_reuses_turn_and_proposal_after_restart(market_sessions):
    ledger, client = market_sessions
    path = create_conversation(client)
    initial = post_message(client, path, "Set loss budget to 1 USDT")
    assert initial.is_success
    proposal = initial.json()["messages"][-1]["proposal"]
    assert proposal["state"] == "pending" and proposal["changes"] == {"max_loss": "1"}

    restarted = TestClient(create_app(Ledger(ledger.path)))
    assert post_message(restarted, path, "Set loss budget to 1 USDT").json() == initial.json()
    assert post_message(restarted, path, "Show balances and PnL").status_code == 409
    with ledger.connection() as db:
        assert db.execute("SELECT count(*) FROM conversation_turns").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 1

    assert restarted.post(CONFIRM, json={"proposal": proposal["id"]}).json()["version"] == 2
    retried = post_message(restarted, path, "Set loss budget to 1 USDT").json()
    assert retried["messages"][-1]["proposal"] == proposal | {"state": "applied", "applied_version": 2}


def test_proposal_in_other_turn_becomes_stale_after_confirmation(market_sessions):
    _, client = market_sessions
    path = create_conversation(client)
    poll = post_message(client, path, "Set polling interval to 10 seconds", "poll").json()["messages"][-1]["proposal"]
    sizing = post_message(client, path, "Set order size to 25 USDT", "size").json()["messages"][-1]["proposal"]
    assert poll["state"] == sizing["state"] == "pending"
    assert client.post(CONFIRM, json={"proposal": poll["id"]}).is_success
    messages = client.get(path).json()["messages"]
    assert messages[1]["proposal"]["state"] == "applied"
    assert messages[3]["proposal"] == sizing | {"state": "stale"}


def test_rolling_back_failed_turn_rolls_back_its_settings_proposal(market_sessions):
    ledger, client = market_sessions
    path = create_conversation(client)
    with ledger.connection() as db:
        db.executescript("""
            CREATE TRIGGER fail_conversation_save BEFORE INSERT ON conversation_turns
            BEGIN SELECT RAISE(ABORT, 'fixture persistence failure'); END;
        """)
    failing = TestClient(create_app(ledger), raise_server_exceptions=False)
    assert post_message(failing, path, "Set loss budget to 1 USDT").status_code == 500
    assert client.get(path).json()["messages"] == []
    with ledger.connection() as db:
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail_conversation_save")
    assert post_message(client, path, "Set loss budget to 1 USDT").is_success


def test_concurrent_same_request_commits_once(market_sessions, monkeypatch):
    ledger, _ = market_sessions
    threads = Conversations(ledger)
    conversation = threads.create("market")["id"]
    gate = Barrier(2)

    def reply(drafting, session, message, *, context):
        gate.wait(timeout=5)
        return {"text": "Reply", "evidence": []}

    monkeypatch.setattr("flowshield.conversations.answer", reply)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(threads.send, "market", conversation, "Same message", "same-id")
        second = pool.submit(threads.send, "market", conversation, "Same message", "same-id")
        assert first.result() == second.result()
        assert len(first.result()["messages"]) == 2


def test_concurrent_turn_uses_updated_thread_context(market_sessions, monkeypatch):
    ledger, _ = market_sessions
    threads = Conversations(ledger)
    conversation = threads.create("market")["id"]
    gate = Barrier(2)
    calls = Lock()
    histories = []

    def reply(drafting, session, message, *, context):
        with calls:
            histories.append(context)
            initial = len(histories) <= 2
        if initial:
            gate.wait(timeout=5)
        return {"text": f"Previous messages: {', '.join(context)}", "evidence": []}

    monkeypatch.setattr("flowshield.conversations.answer", reply)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(threads.send, "market", conversation, "First", "first-id")
        second = pool.submit(threads.send, "market", conversation, "Second", "second-id")
        first.result()
        second.result()
    messages = threads.get("market", conversation)["messages"]
    assert len(messages) == 4
    assert histories == [[], [], [messages[0]["text"]]]
    assert messages[3]["text"] == f"Previous messages: {messages[0]['text']}"
