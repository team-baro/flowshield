import json
import sqlite3
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_v3_live import config, plan

from flowshield import v3_funded_evidence as evidence
from flowshield.ledger import Ledger
from flowshield.market import now_ms
from flowshield.v3_live import locked_journal, save
from flowshield.web import create_app


@pytest.fixture
def settlement(tmp_path, monkeypatch):
    cfg, at = config(tmp_path), now_ms() - 5000
    receipt = dict(status="FILLED", block=1800, block_hash="0x" + "b" * 64, block_ms=at,
                   gas_wei="1000000000000", amount_in="100000000", amount_out=str(10**18))
    fill = dict(id="private-fill-id", orderId="private-order-id", price="101", qty="1", commission="0.1",
                commissionAsset="USDT", time=at + 100)
    hedge = dict(order_id=fill["orderId"], status="FILLED", fills=[fill], quantity="1",
                 notional="101", fee="0.1", base_fee="0")
    attempt = dict(symbol="ETHUSDT", side="SELL", price="100", quantity="1",
                   client_id="private-client-id", result=deepcopy(hedge))
    funded = plan(cfg, at) | dict(tx_hash="0x" + "c" * 64, receipt=deepcopy(receipt), attempts=[attempt],
                                 residual="0", dex_cash="-100", cex_cash="100.9", fees_usdt="0.1",
                                 fees_base="0", quote_cash_pnl="0.9", pnl_after_gas_bound="0.899999",
                                 signed_tx="private-signed-tx")
    with locked_journal(cfg.journal) as db:
        save(db, funded, "SETTLED", "DEX_RECEIPT_AND_GLOBAL_TRADES_RECONCILED")
        save(db, plan(cfg, at) | {"id": "unfinished"}, "CEX_UNKNOWN", "ORDER_UNKNOWN")
    calls = []

    class Dex:
        def __init__(self, active):
            assert active == cfg

        def confirmed(self, p):
            calls.append(("receipt", p["tx_hash"]))
            return deepcopy(receipt)

        def verify(self, tag):
            calls.append(("deployment", tag))

        def close(self):
            pass

    class Spot:
        def __init__(self, client, key, secret, account):
            assert account == cfg.account_id

        def reconcile(self, attempt):
            calls.append(("authenticated_order_and_trades", attempt["client_id"]))
            return deepcopy(hedge)

    monkeypatch.setattr(evidence, "FundedDex", Dex)
    monkeypatch.setattr(evidence, "GlobalSpot", Spot)
    path = tmp_path / "public.json"
    monkeypatch.setenv("FLOWSHIELD_FUNDED_RESULTS_FILE", str(path))
    return SimpleNamespace(cfg=cfg, plan=funded, receipt=receipt, hedge=hedge, calls=calls, path=path)


def test_redacted_settlement_and_pending_exclusion(settlement):
    s = settlement
    assert evidence.publish([s.cfg], s.path) == 1
    assert s.calls == [("receipt", s.plan["tx_hash"]), ("deployment", hex(s.receipt["block"])),
                       ("authenticated_order_and_trades", s.plan["attempts"][0]["client_id"])]
    body = evidence.read_public_results()
    assert body["status"] == "published"
    trade, = body["trades"]
    assert trade["transaction_hash"] == s.plan["tx_hash"] and trade["cex_fills"] == 1
    assert trade["settled_ms"] == s.plan["updated_ms"] <= body["as_of_ms"]
    assert Decimal(trade["quantity"]) == 1 and Decimal(trade["pnl_after_gas_bound"]) == Decimal(".899999")
    for private in ("private-", "account_id", s.cfg.operator, s.cfg.treasury, "unfinished", "signed_tx", "client_id"):
        assert private not in s.path.read_text()


def test_settled_sell_with_base_fee_and_negative_pnl(settlement):
    s = settlement
    s.receipt.update(amount_in=str(999 * 10**15), amount_out="99000000")
    s.hedge.update(notional="100", fee="0", base_fee="0.001")
    s.hedge["fills"][0].update(price="100", commissionAsset="ETH", commission="0.001")
    s.plan["attempts"][0].update(result=deepcopy(s.hedge), side="BUY")
    s.plan.update(buy_base=False, quantity="0.999", receipt=deepcopy(s.receipt), dex_cash="99",
                  cex_cash="-100", fees_base="0.001", fees_usdt="0", quote_cash_pnl="-1",
                  pnl_after_gas_bound="-1.000001")
    with locked_journal(s.cfg.journal) as db:
        save(db, s.plan, "SETTLED", "DEX_RECEIPT_AND_GLOBAL_TRADES_RECONCILED")
    evidence.publish([s.cfg], s.path)
    trade, = evidence.read_public_results()["trades"]
    assert trade["direction"] == "DEX_SELL" and Decimal(trade["residual"]) == 0
    assert Decimal(trade["pnl_after_gas_bound"]) == Decimal("-1.000001")
    assert trade["fees_base"] == "0.001"


@pytest.mark.parametrize("discrepancy", ["reorg", "fill", "predates_swap", "accounting", "duplicate_order"])
def test_failed_recheck_preserves_the_previous_publication(settlement, discrepancy):
    s = settlement
    evidence.publish([s.cfg], s.path)
    previous = s.path.read_bytes()
    if discrepancy == "reorg":
        s.receipt["block_hash"] = "0x" + "e" * 64
    elif discrepancy == "fill":
        s.hedge["fills"][0]["commission"] = "0.3"
    elif discrepancy == "predates_swap":
        s.hedge["fills"][0]["time"] = s.receipt["block_ms"] - 1
        s.plan["attempts"][0]["result"] = deepcopy(s.hedge)
    elif discrepancy == "accounting":
        s.plan["quote_cash_pnl"] = "100000000"
    else:
        s.plan["attempts"].append(deepcopy(s.plan["attempts"][0]))
    with locked_journal(s.cfg.journal) as db:
        save(db, s.plan, "SETTLED", "DEX_RECEIPT_AND_GLOBAL_TRADES_RECONCILED")
    with pytest.raises(ValueError):
        evidence.publish([s.cfg], s.path)
    assert s.path.read_bytes() == previous


def test_paper_database_and_other_files_are_never_used_as_funded_output(settlement):
    s = settlement
    s.path.write_text('{"private-config":"private-key"}')
    with pytest.raises(ValueError):
        evidence.publish([s.cfg], s.path)
    assert s.path.read_text() == '{"private-config":"private-key"}'
    journal = Path(s.cfg.journal)
    journal.unlink()
    assert not journal.exists()
    with pytest.raises(ValueError):
        evidence.publish([s.cfg], s.path)
    assert not journal.exists()
    with sqlite3.connect(journal) as paper:
        paper.execute("CREATE TABLE paper (state TEXT)")
    journal.chmod(0o600)
    with pytest.raises(sqlite3.OperationalError):
        evidence.publish([s.cfg], s.path)
    with sqlite3.connect(journal) as paper:
        assert paper.execute("SELECT name FROM sqlite_master").fetchall() == [("paper",)]


def test_only_host_configuration_selects_snapshot(settlement, monkeypatch):
    s = settlement
    client = TestClient(create_app(Ledger(s.path.parent / "api.sqlite")))
    url = "/api/v3/funded/results"
    monkeypatch.delenv("FLOWSHIELD_FUNDED_RESULTS_FILE")
    response = client.get(url, params={"file": str(s.cfg.journal)})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == {"status": "unpublished", "as_of_ms": None, "trades": []}
    assert client.post(url, json={"trades": []}).status_code == 405
    monkeypatch.setenv("FLOWSHIELD_FUNDED_RESULTS_FILE", str(s.path))
    assert client.get(url).status_code == 503
    evidence.publish([s.cfg], s.path)
    s.calls.clear()
    assert client.get(url).json() == evidence.read_public_results() and not s.calls
    data = json.loads(s.path.read_bytes())
    data["trades"][0]["unexpected"] = "private-secret"
    s.path.write_text(json.dumps(data))
    response = client.get(url)
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert "private-secret" not in response.text and str(s.path) not in response.text
    s.path.write_bytes(b" " * (evidence.MAX_BYTES + 1))
    assert client.get(url).status_code == 503
    s.path.unlink()
    s.path.symlink_to(s.cfg.journal)
    assert client.get(url).status_code == 503


def test_selection_provenance_does_not_identify_models_or_private_sessions(settlement):
    s = settlement
    candidate = {"direction": "DEX_BUY", "notional": 25, "quantity": "1"}
    p = s.plan | {"selected_candidate": candidate | {"id": "ETH-DEX_BUY-25"}}
    assert evidence._selection_source(s.cfg, p, "DEX_BUY") == "operator"
    assert evidence._selection_source(s.cfg, s.plan, "DEX_BUY") == "unrecorded"
    p["id"] = evidence.execution_id(s.cfg, "ai-signal1")
    p["selected_candidate"] = candidate | {"paper_plan": "signal1", "model": "private-model-name",
                                            "candidate_id": "ETH-DEX_BUY-25", "session": "private-session"}
    p["attempts"][0]["operator_supplied"] = True
    with locked_journal(s.cfg.journal) as db:
        db.execute("DELETE FROM live_plan WHERE id=?", (s.plan["id"],))
        save(db, p, "SETTLED", "DEX_RECEIPT_AND_GLOBAL_TRADES_RECONCILED")
    evidence.publish([s.cfg], s.path)
    trade, = evidence.read_public_results()["trades"]
    assert trade["selection_source"] == "live_feed_agent" and trade["operator_assisted_hedge"]
    assert "private-model-name" not in s.path.read_text() and "private-session" not in s.path.read_text()
    p["selected_candidate"]["paper_plan"] = "a-different-paper-decision"
    with pytest.raises(ValueError):
        evidence._selection_source(s.cfg, p, "DEX_BUY")


def test_opt_in_position_publication_and_unknown_exposure(settlement, monkeypatch):
    from flowshield.v3_live_venues import GlobalSpot

    s = settlement
    # This journal contains two deployments in practice. Ensure only the configured asset/contract is exposed.
    with locked_journal(s.cfg.journal) as db:
        db.execute("DELETE FROM live_plan WHERE id=?", ("unfinished",))
        partial = deepcopy(s.plan)
        partial.update(id="0x" + "d" * 64, tx_hash="0x" + "f" * 64, attempts=[], residual="1")
        save(db, partial, "HEDGE_PENDING", "VERIFIED_EXECUTOR_AMOUNTS")
        unknown = deepcopy(partial)
        unknown.update(id="0x" + "7" * 64, residual="100000000")
        save(db, unknown, "CEX_UNKNOWN", "CLIENT_ORDER_ID_RESERVED_BEFORE_IOC")

    dex_cls = evidence.FundedDex

    class Dex(dex_cls):
        def rpc(self, method, params):
            assert (method, params) == ("eth_blockNumber", [])
            return hex(1902)

        def block(self, tag):
            assert tag == hex(1900)
            return {"hash": "0x" + "e" * 64, "number": tag}

        def inventory(self, tag):
            assert tag == hex(1900)
            s.calls.append(("inventory", tag))
            return "1.2", "2.3"

    monkeypatch.setattr(evidence, "FundedDex", Dex)
    spot_cls = evidence.GlobalSpot

    class Spot(spot_cls):
        def __init__(self, *args):
            super().__init__(*args)
            self.account_id = args[-1]

        available_balances = GlobalSpot.available_balances

        def request(self, method, url, **params):
            assert method == "GET"
            if url == "/api/v1/account/type":
                return [{"accountType": 1, "accountId": self.account_id, "userId": "private-owner-id"}]
            assert url == "/api/v1/account" and params == {"accountId": self.account_id}
            return {"userId": "private-owner-id", "canTrade": False,
                    "balances": [{"asset": "ETH", "free": "0.4"}, {"asset": "USDT", "free": "50"}]}

    monkeypatch.setattr(evidence, "GlobalSpot", Spot)
    evidence.publish([s.cfg], s.path)
    assert "positions" not in evidence.read_public_results()
    assert ("inventory", hex(1900)) not in s.calls
    evidence.publish([s.cfg], s.path, include_positions=True)
    client = TestClient(create_app(Ledger(s.path.parent / "api.sqlite")))
    res = client.get("/api/v3/funded/results")
    assert res.status_code == 200
    inventory, = res.json()["positions"]
    assert inventory["dex_spendable_base"] == "1.2" and inventory["cex_available_usdt"] == "50"
    by_state = {p["state"]: p for p in inventory["open_intents"]}
    assert Decimal(by_state["HEDGE_PENDING"]["residual_base"]) == 1
    assert by_state["CEX_UNKNOWN"]["residual_base"] is None
    assert "private-" not in res.text and "account_id" not in res.text and s.cfg.treasury not in res.text
    invalid = res.json()
    invalid["positions"][0]["dex_spendable_base"] = "-1"
    with pytest.raises(ValueError):
        evidence.Publication.model_validate(invalid)
    invalid["positions"][0]["dex_spendable_base"] = "1"
    next(p for p in invalid["positions"][0]["open_intents"] if p["state"] == "CEX_UNKNOWN")["residual_base"] = "0"
    with pytest.raises(ValueError):
        evidence.Publication.model_validate(invalid)
    evidence.publish([s.cfg], s.path)
    assert "positions" not in client.get("/api/v3/funded/results").json()


def test_publication_read_only_config_requires_no_signer(tmp_path):
    from dataclasses import asdict
    from flowshield.v3_live import Config

    cfg = config(tmp_path)
    data = asdict(cfg)
    del data["password_file"], data["keystore"]
    path = tmp_path / "readonly.json"
    path.write_text(json.dumps(data))
    readonly = Config.load(path, require_signer=False)
    assert readonly.identity() == cfg.identity()
    assert not readonly.password_file and not readonly.keystore
    with pytest.raises(TypeError):
        Config.load(path)
