import hashlib
import hmac
import json
import subprocess
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from eth_abi import encode
from eth_utils import keccak
from test_dex_execution import local_anvil  # noqa: F401 - shared real local node fixture

from flowshield.market import call_data, now_ms
from flowshield.v3_live import (
    Config,
    advance,
    load,
    locked_journal,
    reserve,
    save,
    send_dex,
)
from flowshield.v3_live_venues import FundedDex, GlobalSpot, VenueError, calldata


def config(tmp):
    return Config(
        asset="ETH",
        contract="0x" + "1" * 40,
        operator="0x" + "2" * 40,
        owner="0x" + "3" * 40,
        treasury="0x" + "4" * 40,
        runtime_hash="0x" + "5" * 64,
        deployment_tx="0x" + "6" * 64,
        journal=str(tmp / "private.db"),
        keystore="unused",
        password_file="unused",
        account_id="123",
        cap_quote_raw=100000000,
        max_gas_wei=10**16,
        hsk_usdt_upper_bound="1",
    )


def plan(cfg, now):
    return dict(
        identity=cfg.identity(),
        asset="ETH",
        id="0x" + "a" * 64,
        buy_base=True,
        quantity="1",
        deadline=now // 1000 + 10,
        attempts=[],
        hsk_usdt_upper_bound="1",
        loss_bound="2",
        fees_usdt="0",
        cex_cash="0",
        recheck=dict(fingerprint="pool", book_ms=now, received_ms=now, block_ms=now),
    )


def make_book(now, seq):
    return dict(received_ms=now, book_ms=now, sequence=seq, bids=[["101", "2"]], asks=[["102", "2"]])


def test_restart_partial_hedge_and_confirmed_fill(tmp_path):
    cfg, start = config(tmp_path), now_ms()
    p = plan(cfg, start)

    class Dex:
        def sign(self, _):
            return "signed", "hash"

        def broadcast(self, _):
            raise TimeoutError("unknown")

        def confirmed(self, _):
            return dict(
                status="FILLED",
                amount_in="100000000",
                amount_out=str(10**18),
                block_ms=start,
                gas_wei=str(10**12),
            )

    class Spot:
        sent = []

        def submit(self, attempt):
            self.sent.append(attempt["client_id"])
            raise TimeoutError("unknown")

        def reconcile(self, attempt):
            n = len(self.sent)
            return dict(
                order_id=str(n),
                quantity="0.6" if n == 1 else "0.4",
                notional="60.6" if n == 1 else "40.4",
                fee="0.01",
            )

    dex, spot = Dex(), Spot()
    rules = SimpleNamespace(
        step=D("0.01"), minimum=D("0.01"), maximum=D(10), min_amount=D(1), max_amount=D(1000)
    )
    stamp = [start + 1]

    def clock():
        return stamp[0]

    books = SimpleNamespace(drain=lambda _: ([make_book(stamp[0], str(stamp[0]))], False))

    def step(db, p):
        advance(db, p, cfg, dex, spot, books, D(".01"), rules, wall_clock=clock)

    with locked_journal(cfg.journal) as db:
        reserve(db, p, cfg)
        with pytest.raises(TimeoutError):
            send_dex(db, p, dex, wall_clock=clock)
    with locked_journal(cfg.journal) as db:
        p = load(db, p["id"])
        assert p["tx_hash"] == "hash" and p["state"] == "DEX_PENDING"
        with pytest.raises(VenueError):
            send_dex(db, p, dex)
        step(db, p)
        step(db, p)
        assert not spot.sent  # same instant as confirmed success
        stamp[0] += 1
        with pytest.raises(TimeoutError):
            step(db, p)
        assert p["state"] == "CEX_UNKNOWN"
        step(db, p)
        assert p["residual"] == "0.4"
        stamp[0] += 1
        with pytest.raises(TimeoutError):
            step(db, p)
        step(db, p)
        assert p["state"] == "SETTLED" and D(p["quote_cash_pnl"]) == D("0.98")
        assert len(set(spot.sent)) == 2
        p2 = plan(cfg, start) | {"id": "next"}
        with pytest.raises(VenueError, match="COOLDOWN"):
            reserve(db, p2, cfg)


def test_gap_timeout_stop_and_no_resubmission(tmp_path):
    cfg, at = config(tmp_path), now_ms()
    p = plan(cfg, at) | dict(state="HEDGE_PENDING", receipt={"block_ms": at}, residual="1")
    with locked_journal(cfg.journal) as db:
        advance(db, p, cfg, None, None, None, None, None, wall_clock=lambda: at + 30000)
        assert p["state"] == "STOPPED"
        with pytest.raises(VenueError, match="UNRESOLVED"):
            reserve(db, plan(cfg, at) | {"id": "other"}, cfg)
        p["state"] = "HEDGE_PENDING"
        advance(
            db,
            p,
            cfg,
            None,
            None,
            SimpleNamespace(drain=lambda _: ([], True)),
            None,
            None,
            wall_clock=lambda: at + 1,
        )
        assert p["reason"] == "BOOK_GAP_WITH_OPEN_EXPOSURE"


@pytest.mark.parametrize("fee_asset", ["USDT", "ETH"])
def test_signed_global_ioc_and_real_fill_reconciliation(fee_asset):
    attempt = dict(symbol="ETHUSDT", side="SELL", quantity="1", price="100.01", client_id="fs-global")
    caught = []

    def handler(request):
        assert request.url.host == "api-glb.hashkey.com" and request.headers["X-APIKEY"] == "key"
        encoded = (request.url.query if request.method == "GET" else request.content).decode()
        fields, sig = encoded.rsplit("&signature=", 1)
        assert sig == hmac.new(b"secret", fields.encode(), hashlib.sha256).hexdigest()
        params = parse_qs(fields)
        caught.append(request.url.path)
        if request.method == "POST":
            assert params["newClientOrderId"] == ["fs-global"] and params["timeInForce"] == ["IOC"]
            return httpx.Response(200, json={"orderId": "92"})
        if request.url.path.endswith("/order"):
            assert params["origClientOrderId"] == ["fs-global"]
            return httpx.Response(
                200,
                json=dict(
                    accountId=123,
                    symbol="ETHUSDT",
                    clientOrderId="fs-global",
                    side="SELL",
                    type="LIMIT",
                    timeInForce="IOC",
                    origQty="1",
                    price="100.01",
                    status="PARTIALLY_CANCELED",
                    executedQty="0.5",
                    cumulativeQuoteQty="50.055",
                    orderId="92",
                ),
            )
        return httpx.Response(
            200,
            json=[
                dict(
                    orderId="92",
                    clientOrderId="fs-global",
                    symbol="ETHUSDT",
                    id=1,
                    isBuyer=False,
                    commissionAsset=fee_asset,
                    qty="0.5",
                    price="100.11",
                    commission="0.02",
                    time=11,
                )
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        spot = GlobalSpot(client, "key", "secret", "123", clock=lambda: 1760000000000)
        spot.submit(attempt)
        result = spot.reconcile(attempt)
        assert (result["quantity"], result["notional"]) == ("0.5", "50.055")
        assert (result["fee"], result["base_fee"]) == (
            ("0.02", "0") if fee_asset == "USDT" else ("0", "0.02")
        )
        assert result["fills"][0]["commissionAsset"] == fee_asset
        assert caught == ["/api/v1.1/spot/order", "/api/v1/spot/order", "/api/v1/account/trades"]


def test_local_keystore_signs_exact_output_and_verifies_confirmed_amounts(request, tmp_path, monkeypatch):
    local_url = request.getfixturevalue("local_anvil")
    # Only this fixture rewires the mainnet venue constants to a fresh Anvil deployment.
    import flowshield.v3_live_venues as venues

    cfg = config(tmp_path)
    dex = FundedDex(cfg)
    dex.url, dex.chain_id = local_url, 31337
    try:
        owner, treasury, *_ = dex._request("eth_accounts", [])
        keystore = tmp_path / "key"
        pw = tmp_path / "password"
        pw.write_text("anvil-test-only")
        subprocess.run(
            ["cast", "wallet", "new", str(tmp_path), "key", "--unsafe-password", "anvil-test-only"],
            check=True,
            capture_output=True,
        )
        operator = (
            subprocess.check_output(
                ["cast", "wallet", "address", "--keystore", str(keystore), "--password-file", str(pw)],
                text=True,
            )
            .strip()
            .lower()
        )

        def send(tx):
            h = dex._request("eth_sendTransaction", [tx])
            r = dex.rpc("eth_getTransactionReceipt", [h])
            assert int(r["status"], 16) == 1
            return h, r

        def deploy(name, args=""):
            code = subprocess.check_output(
                ["forge", "inspect", name, "bytecode"], cwd=Path(__file__).resolve().parents[1], text=True
            ).strip()
            h, r = send({"from": owner, "data": code + args})
            return h, r["contractAddress"]

        _, base = deploy("TestToken")
        _, quote = deploy("TestToken")
        _, router = deploy("TestRouter")
        chain_types = (
            "uint256",
            "address",
            "address",
            "address",
            "uint24",
            "address",
            "address",
            "address",
            "uint256",
            "uint256",
        )
        params = (31337, router, base, quote, 3000, treasury, owner, operator, 100, 1000000)
        deployment, contract = deploy("FlowShieldExecutor", encode(chain_types, params).hex())
        for sender, to, sig, types, args in [
            (owner, quote, "mint(address,uint256)", ("address", "uint256"), (treasury, 1000000)),
            (treasury, quote, "approve(address,uint256)", ("address", "uint256"), (contract, 1000000)),
            (owner, contract, "setPaused(bool)", ("bool",), (False,)),
        ]:
            send({"from": sender, "to": to, "data": call_data(sig, types, args)})
        send({"from": owner, "to": operator, "value": hex(10**18)})
        from dataclasses import replace

        cfg = replace(
            cfg,
            contract=contract,
            owner=owner,
            treasury=treasury,
            operator=operator,
            keystore=str(keystore),
            password_file=str(pw),
            deployment_tx=deployment,
            confirmations=2,
            runtime_hash="0x" + keccak(hexstr=dex.rpc("eth_getCode", [contract, "latest"])).hex(),
        )
        dex.cfg = cfg
        dex.contract = contract
        dex.operator = operator
        monkeypatch.setattr(venues, "ROUTER", router)
        monkeypatch.setattr(venues, "USDT", quote)
        monkeypatch.setattr(venues, "ASSETS", {"ETH": (base, "unused", 18)})
        dex.verify("latest")
        p = plan(cfg, now_ms()) | dict(quantity_raw=3, bound_raw=1000000)
        p["calldata"] = calldata(p["id"], True, 3, 1000000, now_ms() // 1000 + 300)
        raw, h = dex.sign(p)
        p["tx_hash"] = h
        assert dex.broadcast(raw) == h and dex.confirmed(p) is None
        dex._request("evm_mine", [])
        receipt = dex.confirmed(p)
        assert (
            receipt["amount_in"] == "999999" and receipt["amount_out"] == "3" and int(receipt["gas_wei"]) > 0
        )
        with pytest.raises(Exception, match="EXECUTION_EVENT_MISMATCH"):
            dex.confirmed(p | {"bound_raw": 999998})
    finally:
        dex.close()


def test_ai_signal_bound_to_ongoing_live_paper_version_and_provenance(tmp_path):
    from flowshield.v3_engine import V3Engine
    from flowshield.v3_live_signal import read_signal
    from flowshield.v3_market import SCHEMA, SOURCE

    file = tmp_path / "paper.db"
    engine = V3Engine(file)
    engine.create("signal", "PAPER", "live")
    signal = dict(
        id="abc",
        state="RECHECK",
        version=1,
        account="ETH/ai_ladder/0",
        selected_ms=1000100,
        quantity="0.01",
        direction="DEX_BUY",
        candidate_id="ETH-DEX_BUY-25",
        eligible=["ETH-DEX_BUY-25"],
        selection=dict(id="ETH-DEX_BUY-25", model="local-hedge-shortfall-v1", reason="LEARNED_SELECTION"),
        observed=dict(block=42, block_hash="hash", book_ms=1000000, received_ms=1000000, sequence="51_0"),
    )
    frame = dict(schema=SCHEMA, asset="ETH", source=SOURCE, recorded_ms=1000000, error=None)
    with engine.connection() as db:
        db.execute("INSERT INTO v3_plans VALUES(?,?,?)", ("signal", "abc", json.dumps(signal)))
        db.execute(
            "UPDATE v3_accounts SET data=? WHERE session=? AND id=?",
            (json.dumps(dict(open_plan="abc", paused=False)), "signal", "ETH/ai_ladder/0"),
        )
        db.execute("INSERT INTO v3_market VALUES(?,?,?,?)", ("signal", "ETH", 1000000, json.dumps(frame)))
    assert read_signal(file, "signal", "ETH", 1001000)["paper_plan"] == "abc"
    assert read_signal(file, "signal", "ETH", 1020000) is None
    with engine.connection() as db:
        db.execute("UPDATE v3_market SET frame=?", (json.dumps(frame | {"source": "synthetic"}),))
    assert read_signal(file, "signal", "ETH", 1001000) is None
    with engine.connection() as db:
        db.execute("UPDATE v3_market SET frame=?", (json.dumps(frame),))
    engine.configure("signal", dict(max_notional=50), 1)
    assert read_signal(file, "signal", "ETH", 1001000) is None
    with engine.connection() as db:
        db.execute("UPDATE v3_sessions SET mode='REPLAY'")
    with pytest.raises(VenueError, match="RUNNING_LIVE_FEED_PAPER"):
        read_signal(file, "signal", "ETH", 1001100)


def test_expired_signed_selection_never_reaches_broadcast(tmp_path):
    cfg = config(tmp_path)
    p = plan(cfg, now_ms())

    def expired():
        raise VenueError("PAPER_SIGNAL_EXPIRED_OR_CHANGED")

    with locked_journal(cfg.journal) as db:
        reserve(db, p, cfg)
        with pytest.raises(VenueError, match="EXPIRED_OR_CHANGED"):
            send_dex(db, p, SimpleNamespace(sign=lambda _: ("raw", "hash")), confirm_signal=expired)
        assert load(db, p["id"])["state"] == "ABORTED"


def test_operator_manual_reconciliation_does_not_send_an_order(tmp_path):
    from flowshield.v3_live import reconcile_manual

    c, start = config(tmp_path), now_ms() - 55000
    p = plan(c, start) | dict(
        state="STOPPED", residual="1", receipt={"block_ms": start}, dex_cash="-100", gas_usdt_bound="0.0001"
    )
    spot = SimpleNamespace(
        request=lambda *args, **kwargs: dict(time=start + 5000, origQty="1", price="99"),
        reconcile=lambda attempt: dict(quantity="1", notional="99", fee="0.01"),
    )
    with locked_journal(c.journal) as db:
        save(db, p, "STOPPED", "timeout")
        reconcile_manual(db, p, c, spot, "actual-operator-id")
        advance(db, p, c, None, spot, None, None, None)
        assert p["state"] == "SETTLED" and p["pnl_after_gas_bound"] == "-1.0101"


def test_base_commission_reduces_received_qty_and_surfaces_dust(tmp_path):
    c, at = config(tmp_path), now_ms()
    p = plan(c, at) | dict(
        buy_base=False,
        state="CEX_UNKNOWN",
        residual="1",
        dex_cash="102",
        gas_usdt_bound="0",
        fee_asset="ETH",
        fee_rate="0.001",
        receipt={"block_ms": at},
        attempts=[{"side": "BUY", "received_ms": at, "sequence": "1"}],
    )
    spot = SimpleNamespace(reconcile=lambda _: dict(quantity="1", notional="100", fee="0", base_fee="0.001"))
    rules = SimpleNamespace(
        step=D("0.01"), minimum=D("0.01"), maximum=D(100), min_amount=D(1), max_amount=D(1000)
    )
    with locked_journal(c.journal) as db:
        advance(db, p, c, None, spot, None, None, None, wall_clock=lambda: at + 1)
        assert p["residual"] == "0.001" and p["fees_base"] == "0.001" and p["fees_usdt"] == "0"
        advance(
            db,
            p,
            c,
            None,
            None,
            SimpleNamespace(drain=lambda _: ([make_book(at + 2, "2")], False)),
            D(".01"),
            rules,
            wall_clock=lambda: at + 2,
        )
        assert p["state"] == "STOPPED" and p["reason"] == "RESIDUAL_DUST_BELOW_EXCHANGE_LOT"
