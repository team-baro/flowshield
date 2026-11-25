from dataclasses import replace
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from flowshield.chat import answer
from flowshield.cli import export_observations, replay
from flowshield.config import Changes, Config, canonical
from flowshield.demo import sample
from flowshield.ledger import Conflict, Ledger
from flowshield.market import Observation
from flowshield.paper import edges

BASE = "base/relaxed_0bps"


@pytest.fixture
def config():
    return Config.load(Path("config/paper-v0.2.yaml"))


@pytest.fixture
def ledger(tmp_path, config):
    result = Ledger(tmp_path / "paper.sqlite")
    result.create("session", config, "paper")
    result.setup_market("session", {"quantity_precision": 0})
    return result


def point(index, dex_buy="49.50", dex_sell="49.30", quantity=625):
    return Observation(1_796_193_000_000 + index * 5000, 100 + index, f"block-{index}", f"state-{index}",
                       1000 + index, D(quantity), quantity * 10**18, D("0.08"), D(dex_buy), D(dex_sell),
                       D("50.04"), D("49.96"))


def account(ledger, account_id=BASE):
    return next(a for a in ledger.dashboard("session")["accounts"] if a["id"] == account_id)


def test_exact_cost_and_threshold(config):
    value = edges(point(0), config.costs["base"])[0]
    assert value.buy == D("49.52475")
    assert value.sell == D("49.83514996")
    assert value.net == D("0.25039996")
    assert value.eligible(30)
    assert not value.eligible(60)


def test_independent_atomic_paired_balances_and_first_notification(ledger):
    ledger.append("session", point(0))
    assert account(ledger)["count"] == 0
    assert account(ledger)["pending"]
    ledger.append("session", point(1))
    data = ledger.dashboard("session")
    assert len(data["accounts"]) == 8
    selected = account(ledger)
    assert selected["count"] == 1
    assert D(selected["net"]) == D("0.25039996")
    b, i = selected["balances"], selected["initial"]
    assert D(b["dex_base"]) + D(b["cex_base"]) == D(i["dex_base"]) + D(i["cex_base"])
    assert D(b["dex_quote"]) + D(b["cex_quote"]) - D(i["dex_quote"]) - D(i["cex_quote"]) == D(selected["net"])
    notice = data["session"]["first_fill"]
    assert notice["kind"] == "PAIRED_FILL"
    assert ledger.append("session", point(1)) is None
    ledger.append("session", replace(point(2), fingerprint=point(1).fingerprint))
    assert account(ledger)["reasons"]["STATE_CONSUMED"] == 1
    assert ledger.dashboard("session")["session"]["first_fill"]["id"] == notice["id"]


def test_two_observation_gate_resets_on_stale_gap_and_reused_book(ledger):
    ledger.append("session", point(0))
    ledger.append("session", replace(point(1), book_id=point(0).book_id))
    assert account(ledger)["reasons"]["RECHECK_NOT_FRESH"] == 1
    ledger.append("session", point(2))
    ledger.append("session", Observation(point(3).recorded_ms, error="STALE"))
    ledger.append("session", point(4))
    assert account(ledger)["count"] == 0
    ledger.append("session", point(5))
    assert account(ledger)["count"] == 1


def test_repeated_failures_pause_then_resume_preserving_state(ledger):
    ledger.append("session", point(0))
    ledger.append("session", point(1))
    for n in range(2, 7):
        ledger.append("session", Observation(point(n).recorded_ms, error="RPC_UNAVAILABLE"))
    assert ledger.dashboard("session")["session"]["status"] == "PAUSED"
    ledger.resume("session")
    data = ledger.dashboard("session")
    assert data["session"]["status"] == "RUNNING"
    assert data["session"]["failures"] == 0
    assert account(ledger)["count"] == 1
    assert not account(ledger)["pending"]


def test_loss_budget_is_cumulative_and_ignores_gains(ledger):
    loss_account = "base/frequency_minus10bps"
    proposal = ledger.propose("session", Changes(max_loss=D("0.08")))
    ledger.confirm("session", proposal["id"])
    ledger.append("session", point(0, "49.795"))
    ledger.append("session", point(1, "49.795"))
    assert account(ledger, loss_account)["count"] == 1
    loss = D(account(ledger, loss_account)["loss"])
    assert D("0.04") < loss <= D("0.08")
    ledger.append("session", point(2))
    ledger.append("session", point(3))
    assert D(account(ledger, loss_account)["net"]) > 0
    assert D(account(ledger, loss_account)["loss"]) == loss
    ledger.append("session", point(4, "49.795"))
    assert account(ledger, loss_account)["reasons"]["LOSS_BUDGET"] == 1


def test_trade_cooldown_uses_each_accounts_last_fill_and_survives_config_apply(ledger):
    ledger.append("session", point(0))
    ledger.append("session", point(1))
    assert account(ledger)["count"] == 1
    assert account(ledger, "stress/relaxed_0bps")["count"] == 0
    proposal = answer(ledger, "session", "Set trade frequency to at most one trade every 20 seconds")
    assert proposal["proposal"]["changes"] == {"trade_cooldown_seconds": 20}
    assert ledger.dashboard("session")["session"]["trade_cooldown_seconds"] == 0
    ledger.confirm("session", proposal["proposal"]["id"])
    assert ledger.dashboard("session")["session"]["trade_cooldown_seconds"] == 20
    assert ledger.dashboard("session")["session"]["poll_seconds"] == 5

    restarted = Ledger(ledger.path)
    restarted.append("session", point(2, "49.00"))
    restarted.append("session", point(3, "49.00"))
    assert account(restarted)["count"] == 1
    assert account(restarted)["reasons"]["TRADE_COOLDOWN"] == 1
    assert account(restarted, "stress/relaxed_0bps")["count"] == 1
    rejected = next(item for item in restarted.events("session")
                    if item["reason"] == "TRADE_COOLDOWN" and item["account"] == BASE)
    assert rejected["payload"]["previous_fill_ms"] == point(1).recorded_ms
    assert rejected["payload"]["remaining_ms"] == 10000

    restarted.append("session", point(4, "49.00"))
    restarted.append("session", point(5, "49.00"))
    assert account(restarted)["count"] == 2
    assert account(restarted, "stress/relaxed_0bps")["count"] == 1
    assert account(restarted, "stress/relaxed_0bps")["reasons"]["TRADE_COOLDOWN"] == 1


def test_legacy_config_loads_with_zero_cooldown_and_original_digest(config):
    legacy = config.model_dump(mode="json", exclude={"trade_cooldown_seconds"})
    loaded = Config.model_validate(legacy)
    assert loaded.trade_cooldown_seconds == 0
    assert loaded.digest == sha256(canonical(legacy).encode()).hexdigest()
    assert Changes(trade_cooldown_seconds=20).apply(loaded).digest != loaded.digest


@pytest.mark.parametrize(("message", "expected"), [
    ("Set position size to 25 USDT", {"notional": "25"}),
    ("Set trade cooldown to 20 seconds", {"trade_cooldown_seconds": 20}),
    ("Set loss budget to 1 USDT", {"max_loss": "1"}),
    ("Disable HSK", {"enabled": False}),
    ("거래 주기를 25초로 바꿔", {"trade_cooldown_seconds": 25}),
])
def test_trade_controls_only_propose_until_confirmed(ledger, message, expected):
    proposal = answer(ledger, "session", message)
    assert proposal["kind"] == "proposal"
    assert proposal["proposal"]["changes"] == expected
    assert ledger.dashboard("session")["session"]["version"] == 1
    ledger.confirm("session", proposal["proposal"]["id"])
    settings = ledger.dashboard("session")["session"]
    assert {key: settings[key] for key in expected} == expected
    assert settings["version"] == 2


def test_target_assets_only_enable_and_disable_the_configured_hsk_pair(ledger):
    initial = ledger.dashboard("session")["session"]
    assert initial["target_assets"] == ["HSK"] and initial["target_asset_count"] == 1
    off = answer(ledger, "session", "Disable HSK")["proposal"]
    ledger.confirm("session", off["id"])
    settings = ledger.dashboard("session")["session"]
    assert settings["supported_assets"] == ["HSK"]
    assert settings["target_assets"] == [] and settings["target_asset_count"] == 0
    ledger.append("session", point(0))
    assert account(ledger)["reasons"]["ASSET_DISABLED"] == 1
    with pytest.raises(ValueError, match="HSK is the only supported asset"):
        answer(ledger, "session", "Set target assets to HSK and AVAX")
    on = answer(ledger, "session", "Set target asset to HSK")["proposal"]
    ledger.confirm("session", on["id"])
    ledger.append("session", point(1))
    ledger.append("session", point(2))
    assert account(ledger)["count"] == 1


def test_contextual_follow_ups_reuse_real_query_scope_without_proposals(ledger, monkeypatch):
    monkeypatch.setenv("FLOWSHIELD_LLM_URL", "https://classifier.example.invalid")
    monkeypatch.setenv("FLOWSHIELD_LLM_MODEL", "fixture")

    def unexpected_classifier_call(*args, **kwargs):
        raise AssertionError("A known follow-up should not need a classifier")

    monkeypatch.setattr("flowshield.chat.httpx.post", unexpected_classifier_call)
    ledger.append("session", point(0))
    ledger.append("session", point(1))
    opening = "Show my positions and P&L"
    first = answer(ledger, "session", opening)
    assert first["account_id"] == BASE and first["kind"] == "positions"
    stressed = "What about stress costs?"
    next_turn = answer(ledger, "session", stressed, context=[opening])
    assert next_turn["account_id"] == "stress/relaxed_0bps" and next_turn["kind"] == "positions"
    more = answer(ledger, "session", "What about +5 bps?",
                  context=[opening, stressed, "Set order size to 25 USDT"])
    assert more["account_id"] == "stress/relaxed_5bps" and more["kind"] == "positions"
    for evidence in more["evidence"]:
        event = next(item for item in ledger.events("session", limit=100) if item["id"] == evidence["event"])
        assert event["account"] == more["account_id"]
    comparison = answer(ledger, "session", "What about +5 bps?", context=["Compare strategies"])
    assert comparison["kind"] == "comparison"
    assert comparison["account_id"] == "base/relaxed_5bps"
    assert "+5 bps recorded" in comparison["text"]
    settings = answer(ledger, "session", "Show current trading settings")
    assert settings["kind"] == "settings" and "trade cooldown is 0 seconds" in settings["text"]
    with ledger.connection() as db:
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == 0


def test_chat_confirmation_is_explicit_and_invalidates_stale_proposal(ledger):
    ledger.append("session", point(0))
    proposal = answer(ledger, "session", "관측 주기를 10초로 바꿔")["proposal"]
    stale = answer(ledger, "session", "HSK를 꺼줘")["proposal"]
    assert ledger.dashboard("session")["session"]["poll_seconds"] == 5
    ledger.confirm("session", proposal["id"])
    assert ledger.dashboard("session")["session"]["poll_seconds"] == 10
    assert not account(ledger)["pending"]
    with pytest.raises(Conflict):
        ledger.confirm("session", stale["id"])
    with pytest.raises(ValueError):
        answer(ledger, "session", "관측 주기를 -10초로")
    with pytest.raises(ValueError):
        answer(ledger, "session", "SOL을 대상 자산에 추가해줘")
    assert answer(ledger, "session", "왜 거래가 없었어?")["evidence"][0]["observation"] == 1


def test_running_quantity_configuration_replays_with_new_grid(tmp_path, ledger):
    ledger.append("session", point(0))
    ledger.append("session", point(1))
    plan = answer(ledger, "session", "주문액을 25 USDT로 바꿔")["proposal"]
    ledger.confirm("session", plan["id"])
    ledger.append("session", point(2, quantity=310))
    ledger.append("session", point(3, quantity=310))
    saved = tmp_path / "obs.jsonl"
    saved.write_text("\n".join(canonical(row) for row in export_observations(ledger.export("session"))))
    replay(SimpleNamespace(config=Path("config/paper-v0.2.yaml"), file=saved, session="imported"), ledger)
    copied = ledger.dashboard("imported")
    actual = ledger.dashboard("session")
    assert copied["session"]["quantity"] == "310"
    assert [row[k] for row in copied["accounts"] for k in ("count", "net", "balances")] == [
        row[k] for row in actual["accounts"] for k in ("count", "net", "balances")]
    assert copied["session"]["first_fill"] is None


def test_synthetic_fixture_and_zero_trade(tmp_path, config):
    ledger = Ledger(tmp_path / "demo.sqlite")
    for session in ("demo", "zero"):
        ledger.create(session, config, "demo")
        ledger.setup_market(session, {"quantity_precision": 0})
    for event in sample():
        ledger.append("demo", event)
    for index in range(3):
        ledger.append("zero", point(index, "50.20", "49.70"))
    result = ledger.dashboard("demo")
    assert result["session"]["observed"] == 23
    assert result["session"]["first_fill"] is None
    assert any(a["count"] for a in result["accounts"])
    zero = ledger.dashboard("zero")
    assert zero["session"]["observed"] == 3
    assert all(a["count"] == 0 for a in zero["accounts"])
