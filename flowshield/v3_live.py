"""Funded execution is available only to a local operator using a separate journal."""

import argparse
import fcntl
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, ROUND_FLOOR
from decimal import Decimal as D
from pathlib import Path

import httpx
from eth_utils import keccak

from .market import MarketError, Rpc, now_ms
from .v3_engine import GAS, SLIP, evidence, opportunities, quality
from .v3_live_signal import read_signal
from .v3_live_venues import FundedDex, GlobalSpot, VenueError, calldata, decimal
from .v3_live_watch import supervise
from .v3_market import (
    ASSETS, NETWORK,
    REST_URL,
    RPC_URL,
    SpotRules,
    active_books,
    observe,
    validate_identity,
)


@dataclass(frozen=True)
class Config:
    asset: str
    contract: str
    runtime_hash: str
    deployment_tx: str
    treasury: str
    owner: str
    operator: str
    account_id: str
    keystore: str
    password_file: str
    journal: str
    cap_quote_raw: int
    max_gas_wei: int
    hsk_usdt_upper_bound: str
    max_loss_usdt: str = "2"
    confirmations: int = 3
    cooldown_seconds: int = 60
    rpc_url: str = RPC_URL

    @classmethod
    def load(cls, path, *, require_signer=True):
        values = json.loads(Path(path).read_text())
        if not require_signer:
            values.update(keystore="", password_file="")
        c = cls(**values)
        if NETWORK.chain_id == 133 and (
            values.get("rpc_url") != RPC_URL or not Path(c.journal).name.startswith("testnet-")
        ):
            raise ValueError("Testnet requires its explicit RPC and a testnet- journal")
        if c.asset not in ASSETS or c.rpc_url != RPC_URL:
            raise ValueError("Expected ETH or BTC on the selected HashKey RPC")
        for addr in (c.contract, c.treasury, c.owner, c.operator):
            if not re.fullmatch(r"0x[0-9a-f]{40}", addr) or int(addr[2:], 16) == 0:
                raise ValueError("Set explicit lowercase deployment addresses")
        if not all(re.fullmatch(r"0x[0-9a-f]{64}", v) for v in (c.runtime_hash, c.deployment_tx)):
            raise ValueError("Set the verified deployed runtime bytecode keccak256 hash")
        if (
            not 2 <= c.confirmations <= 100
            or not 1 <= c.cap_quote_raw <= 101_000_000
            or not 1 <= c.max_gas_wei <= 10**18
            or not 1 <= c.cooldown_seconds <= 86400
        ):
            raise ValueError("Invalid operator limits")
        for file in (c.keystore, c.password_file) if require_signer else ():
            p = Path(file)
            if not p.is_absolute() or not p.is_file() or p.stat().st_mode & 0o077:
                raise ValueError("Signer files must be absolute owner-only files")
        if not Path(c.journal).is_absolute() or str(c.journal) in (c.keystore, c.password_file):
            raise ValueError("A separate absolute private journal path is required")
        decimal(c.hsk_usdt_upper_bound, positive=True)
        decimal(c.max_loss_usdt, positive=True)
        return c

    def identity(self):
        return {
            k: getattr(self, k)
            for k in (
                "asset",
                "contract",
                "operator",
                "owner",
                "treasury",
                "account_id",
                "runtime_hash",
                "deployment_tx",
            )
        }


@contextmanager
def locked_journal(path):
    # An exclusive process lock covers both DB transitions and each external side effect.
    # A process crash releases the lock; committed intent + IDs survive in SQLite.
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "rb") as journal:
        if os.fstat(journal.fileno()).st_mode & 0o077:
            raise ValueError("Operator journal must be owner-only")
    fd = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.fstat(fd).st_mode & 0o077:
            raise ValueError("Operator journal must be owner-only")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = sqlite3.connect(path)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.executescript("""CREATE TABLE IF NOT EXISTS live_plan(id TEXT PRIMARY KEY, state TEXT NOT NULL, data TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS live_event(n INTEGER PRIMARY KEY, id TEXT NOT NULL, at_ms INTEGER NOT NULL, state TEXT NOT NULL, data TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS live_spent(deployment TEXT NOT NULL, fingerprint TEXT NOT NULL, PRIMARY KEY(deployment,fingerprint));""")
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


def save(db, p, state, reason):
    p.update(state=state, reason=reason, updated_ms=now_ms())
    encoded = json.dumps(p, allow_nan=False, separators=(",", ":"))
    with db:
        db.execute(
            "INSERT INTO live_plan VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,data=excluded.data",
            (p["id"], state, encoded),
        )
        db.execute(
            "INSERT INTO live_event(id,at_ms,state,data) VALUES(?,?,?,?)",
            (p["id"], p["updated_ms"], state, encoded),
        )


def load(db, id_):
    row = db.execute("SELECT data FROM live_plan WHERE id=?", (id_,)).fetchone()
    return json.loads(row[0]) if row else None


def available_loss(db, cfg):
    now = now_ms()
    recent = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT data FROM live_plan WHERE state IN ('SETTLED','REVERTED') AND json_extract(data,'$.updated_ms')>?",
            (now - 86_400_000,),
        )
    ]
    if any(r.get("stop_loss") for r in recent):
        raise VenueError("STOP_LOSS_COOLDOWN")
    losses = sum(max(D(0), -D(r["pnl_after_gas_bound"])) for r in recent)
    remaining = D(cfg.max_loss_usdt) - losses
    gas_bound = D(cfg.max_gas_wei).scaleb(-18) * D(cfg.hsk_usdt_upper_bound)
    if remaining <= 0 or gas_bound > remaining:
        raise VenueError("DAILY_LOSS_LIMIT")
    if any(now - r["updated_ms"] < cfg.cooldown_seconds * 1000 for r in recent):
        raise VenueError("OPERATOR_COOLDOWN")
    return remaining


def reserve(db, p, cfg):
    if load(db, p["id"]):
        raise VenueError("INTENT_ID_ALREADY_EXISTS")
    if db.execute(
        "SELECT 1 FROM live_plan WHERE state NOT IN ('SETTLED','REVERTED','ABORTED') LIMIT 1"
    ).fetchone():
        raise VenueError("UNRESOLVED_LIVE_PLAN")
    remaining = available_loss(db, cfg)
    if db.execute(
        "SELECT 1 FROM live_spent WHERE deployment=? AND fingerprint=?",
        (cfg.contract, p["recheck"]["fingerprint"]),
    ).fetchone():
        raise VenueError("POOL_STATE_ALREADY_USED")
    p["loss_bound"] = str(min(D(p["loss_bound"]), remaining))
    db.execute("INSERT INTO live_spent VALUES(?,?)", (cfg.contract, p["recheck"]["fingerprint"]))
    save(db, p, "PREPARED", "RECHECK_AND_INVENTORY_PASSED")


def send_dex(db, p, dex, wall_clock=now_ms, confirm_signal=None):
    if p["state"] != "PREPARED":
        raise VenueError("DEX_ALREADY_DISPATCHED")
    try:
        raw, tx_hash = dex.sign(p)
        if confirm_signal is not None:
            confirm_signal()
        now = wall_clock()
        if any(
            not 0 <= now - p["recheck"][k] <= cap
            for k, cap in (("book_ms", 5000), ("received_ms", 5000), ("block_ms", 15000))
        ):
            raise VenueError("SIGNED_EVIDENCE_EXPIRED")
    except Exception:
        save(db, p, "ABORTED", "SIGN_OR_PREFLIGHT_FAILED_BEFORE_BROADCAST")
        raise
    p["tx_hash"] = tx_hash
    save(db, p, "DEX_PENDING", "SIGNED_HASH_RESERVED")
    if dex.broadcast(raw) != tx_hash:
        raise VenueError("RPC_BROADCAST_HASH_UNKNOWN")


def hedge_order(p, book, tick, rules):
    selling = p["buy_base"]
    side = "SELL" if selling else "BUY"
    levels = book["bids"] if selling else book["asks"]
    qty = D(p["residual"])
    if p.get("fee_asset") == p["asset"]:
        # A base-denominated commission consumes extra base on a sell and reduces base received on a buy.
        fee_rate = D(p["fee_rate"])
        qty /= 1 + fee_rate if selling else 1 - fee_rate
    qty = (qty / rules.step).to_integral_value(rounding=ROUND_FLOOR) * rules.step
    if qty < rules.minimum:
        raise VenueError("RESIDUAL_DUST_BELOW_EXCHANGE_LOT")
    available = D(0)
    for price, size in levels:
        available += decimal(size, positive=True)
        if available >= qty:
            break
    else:
        raise VenueError("INSUFFICIENT_HEDGE_DEPTH")
    limit = decimal(price, positive=True) * (1 - SLIP if selling else 1 + SLIP)
    # Tighten the bound at the tick, so tick rounding cannot increase permitted slippage.
    limit = (limit / tick).to_integral_value(rounding=ROUND_CEILING if selling else ROUND_FLOOR) * tick
    if (
        limit <= 0
        or qty % rules.step
        or not rules.minimum <= qty <= rules.maximum
        or not rules.min_amount <= qty * limit <= rules.max_amount
    ):
        raise VenueError("RESIDUAL_OUTSIDE_VENUE_LOT_OR_NOTIONAL")
    return dict(
        symbol=p["asset"] + "USDT",
        side=side,
        price=format(limit, "f"),
        quantity=format(qty, "f"),
        client_id="fs" + p["id"][2:42] + str(len(p["attempts"])),
        sequence=book["sequence"],
        received_ms=book["received_ms"],
        book_ms=book["book_ms"],
    )


def advance(db, p, cfg, dex, spot, books, tick, rules, *, wall_clock=now_ms):
    now = wall_clock()
    if p["identity"] != cfg.identity():
        raise VenueError("LIVE_PLAN_IDENTITY_MISMATCH")
    if p["state"] == "DEX_PENDING":
        result = dex.confirmed(p)
        if result is None:
            if now >= p["deadline"] * 1000 + 30000 and not p.get("reconciliation_overdue"):
                p["reconciliation_overdue"] = True
                save(db, p, "DEX_PENDING", "RECEIPT_UNKNOWN_NEW_PLANS_BLOCKED")
            return
        p["receipt"] = result
        p["gas_usdt_bound"] = str(D(result["gas_wei"]).scaleb(-18) * D(p["hsk_usdt_upper_bound"]))
        if result["status"] == "REVERTED":
            p["pnl_after_gas_bound"] = str(-D(p["gas_usdt_bound"]))
            if D(p["gas_usdt_bound"]) >= D(p["loss_bound"]):
                p["stop_loss"] = True
            save(db, p, "REVERTED", "CANONICAL_TRANSACTION_REVERTED")
            return
        p["residual"] = p["quantity"]
        p["confirmed_ms"] = wall_clock()
        p["dex_cash"] = str(
            D(-int(result["amount_in"]) if p["buy_base"] else int(result["amount_out"])).scaleb(-6)
        )
        save(db, p, "HEDGE_PENDING", "VERIFIED_EXECUTOR_AMOUNTS")
        return
    if p["state"] == "CEX_UNKNOWN":
        attempt = p["attempts"][-1]
        result = spot.reconcile(attempt)
        if result is None:
            if now - p["receipt"]["block_ms"] >= 30000 and not attempt.get("reconciliation_overdue"):
                attempt["reconciliation_overdue"] = True
                save(db, p, "CEX_UNKNOWN", "ORDER_UNKNOWN_NEW_PLANS_BLOCKED")
            return
        attempt["result"] = result
        base_fee = D(result.get("base_fee", "0"))
        base_delta = D(result["quantity"]) * (1 if attempt["side"] == "BUY" else -1) - base_fee
        p["fees_base"] = str(D(p.get("fees_base", "0")) + base_fee)
        p["residual"] = str(D(p["residual"]) + (1 if p["buy_base"] else -1) * base_delta)
        p["cex_cash"] = str(
            D(p["cex_cash"])
            + D(result["notional"]) * (1 if attempt["side"] == "SELL" else -1)
            - D(result["fee"])
        )
        p["fees_usdt"] = str(D(p["fees_usdt"]) + D(result["fee"]))
        if D(p["residual"]) == 0:
            p["quote_cash_pnl"] = str(D(p["dex_cash"]) + D(p["cex_cash"]))
            p["pnl_after_gas_bound"] = str(D(p["quote_cash_pnl"]) - D(p["gas_usdt_bound"]))
            if D(p["pnl_after_gas_bound"]) <= -D(p["loss_bound"]):
                p["stop_loss"] = True
            save(db, p, "SETTLED", "DEX_RECEIPT_AND_GLOBAL_TRADES_RECONCILED")
        elif D(p["residual"]) < 0:
            save(db, p, "STOPPED", "HEDGE_CROSSED_NEUTRAL_AFTER_FEES")
        elif attempt.get("operator_supplied"):
            save(db, p, "STOPPED", "MANUAL_IOC_WITH_RESIDUAL")
        else:
            save(db, p, "HEDGE_PENDING", "TERMINAL_IOC_WITH_RESIDUAL")
        return
    if p["state"] != "HEDGE_PENDING":
        return
    if now - p["receipt"]["block_ms"] >= 30000 or len(p["attempts"]) >= 4:
        save(db, p, "STOPPED", "UNHEDGED_EXPOSURE_REQUIRES_OPERATOR")
        return
    updates, gap = books.drain(p["asset"])
    if gap:
        save(db, p, "STOPPED", "BOOK_GAP_WITH_OPEN_EXPOSURE")
        return
    earliest = p["attempts"][-1]["received_ms"] if p["attempts"] else p["confirmed_ms"]
    for b in updates:
        if not all(earliest < b[k] <= now and now - b[k] <= 5000 for k in ("book_ms", "received_ms")):
            continue
        if any(a["sequence"] == b["sequence"] for a in p["attempts"]):
            continue
        try:
            attempt = hedge_order(p, b, tick, rules)
        except VenueError as exc:
            save(db, p, "STOPPED", str(exc))
            return
        marked_cash = (
            D(p["dex_cash"])
            + D(p["cex_cash"])
            + (1 if p["buy_base"] else -1) * D(p["residual"]) * D(attempt["price"])
        )
        if marked_cash - D(p["gas_usdt_bound"]) <= -D(p["loss_bound"]):
            p["stop_loss"] = True
        p["attempts"].append(attempt)
        save(db, p, "CEX_UNKNOWN", "CLIENT_ORDER_ID_RESERVED_BEFORE_IOC")
        spot.submit(attempt)
        return


def prepare(cfg, request_id, direction, notional, dex, spot, books, rpc, rules, tick, signal=None):
    buying = direction == "DEX_BUY"
    symbol = cfg.asset
    fixed = {}
    if signal:
        source_block = dex.block(hex(signal["observed"]["block"]))
        if source_block["hash"] != signal["observed"]["block_hash"]:
            raise VenueError("PAPER_SIGNAL_BLOCK_NOT_CANONICAL")
        quantities = rules.quantities(symbol, books.view(symbol))
        qty = decimal(signal["quantity"], positive=True)
        if qty % rules.step or not rules.minimum <= qty <= rules.maximum or qty.scaleb(ASSETS[symbol][2]) % 1:
            raise VenueError("PAPER_QUANTITY_DOES_NOT_MATCH_VENUE_LOT")
        quantities[(25, 50, 100).index(notional)] = qty
        fixed[symbol] = quantities

    def observe_candidate():
        # Check the accounts before taking the timestamped quotes each time.
        dx_base, dx_quote = dex.inventory("latest")
        cx_base, cx_quote = spot.inventory(symbol, buying)
        balances = dict(dex_base=dx_base, dex_quote=dx_quote, cex_base=cx_base, cex_quote=cx_quote)
        frame = observe(symbol, books, rpc, rules, fixed, time.monotonic() + 12, {}) | {"asset": symbol}
        issue = quality(frame)
        if issue:
            raise VenueError(issue)
        eligible, reason = opportunities(
            frame, {"policy": "baseline_ladder", "balances": balances}, {"max_notional": notional}
        )
        target = f"{symbol}-{direction}-{notional}"
        candidate = next((c for c in eligible if c["id"] == target), None)
        if not candidate:
            raise VenueError(reason)
        gas_bound = D(cfg.max_gas_wei).scaleb(-18) * D(cfg.hsk_usdt_upper_bound)
        profit_bound = D(candidate["expected_profit"]) + GAS - gas_bound
        if profit_bound < D(candidate["buy_cost"]) * D("0.003"):
            raise VenueError("LIVE_GAS_COST_BELOW_EDGE_FLOOR")
        return candidate, frame, str(profit_bound)

    if signal:
        first, before, selected = signal, signal["observed"], signal["selected_ms"]
    else:
        first, before, _ = observe_candidate()
        selected = now_ms()
    end = time.monotonic() + 15
    while time.monotonic() < end:
        current, frame, pnl_bound = observe_candidate()
        if (
            frame["block"] > before["block"]
            and frame["sequence"] != before["sequence"]
            and min(frame["book_ms"], frame["received_ms"]) > selected
        ):
            break
        time.sleep(0.15)
    else:
        raise VenueError("RECHECK_EXPIRED")
    if now_ms() - selected > 15000 or first["quantity"] != current["quantity"]:
        raise VenueError("RECHECK_INVALID")
    preview = dict(
        id=execution_id(cfg, request_id),
        asset=symbol,
        buy_base=buying,
        residual=current["quantity"],
        fee_asset=spot.fee_asset,
        fee_rate=str(spot.fee_rate),
        attempts=[],
    )
    trial = hedge_order(preview, frame, tick, rules)
    trial["client_id"] = "test" + trial["client_id"]
    if not buying and D(trial["price"]) * D(trial["quantity"]) * D("1.0012") > D(
        current["inventory"]["cex_quote"]
    ):
        raise VenueError("GLOBAL_LIMIT_BUY_REQUIRES_MORE_INVENTORY")
    spot.submit(trial, test_only=True)
    _, gap = books.drain(symbol)
    if gap:
        raise VenueError("BOOK_GAP_BEFORE_DISPATCH")
    amt = int(D(current["quantity"]).scaleb(ASSETS[symbol][2]))
    bound = int(
        D(current["dex_total"]).scaleb(6).to_integral_value(rounding=ROUND_FLOOR if buying else ROUND_CEILING)
    )
    if not 0 < bound <= cfg.cap_quote_raw or not 0 < D(current["buy_cost"]) <= D(cfg.cap_quote_raw).scaleb(
        -6
    ):
        raise VenueError("OPERATOR_NOTIONAL_CAP")
    id_ = execution_id(cfg, request_id)
    expiry = now_ms() // 1000 + 12
    return dict(
        id=id_,
        identity=cfg.identity(),
        asset=symbol,
        buy_base=buying,
        quantity_raw=amt,
        bound_raw=bound,
        deadline=expiry,
        quantity=current["quantity"],
        observed=evidence(before),
        selected_candidate=first,
        rechecked_candidate=current,
        rechecked_profit_bound=pnl_bound,
        recheck=evidence(frame),
        hsk_usdt_upper_bound=cfg.hsk_usdt_upper_bound,
        loss_bound=cfg.max_loss_usdt,
        calldata=calldata(id_, buying, amt, bound, expiry),
        attempts=[],
        cex_cash="0",
        fees_usdt="0",
        fees_base="0",
        fee_asset=spot.fee_asset,
        fee_rate=str(spot.fee_rate),
        residual="0",
    )


def funded_preflight(cfg, dex, spot, frame, rules, tick, verify_orders=False):
    """Check inventory for the smallest supported lot at the captured block and book."""
    problem = quality(frame)
    if problem:
        raise VenueError(problem)
    quote = next((q for q in frame["quotes"] if q["notional"] == "25"), None)
    if quote is None:
        raise VenueError("PREFLIGHT_LOT_UNAVAILABLE")
    tag = hex(frame["block"])
    dex_base, dex_quote = dex.inventory(tag)
    native = dex.native_balance(tag)
    base_cap = dex._getter("maxBaseInput", "uint256", tag)
    quote_cap = min(dex._getter("maxQuoteInput", "uint256", tag), cfg.cap_quote_raw)
    qty = D(quote["quantity"])
    sides = {}
    for buying in (True, False):
        cx_base, cx_quote = spot.inventory(cfg.asset, buying)
        probe = dict(
            id=execution_id(cfg, f"check-{frame['recorded_ms']}-{int(buying)}"),
            asset=cfg.asset,
            buy_base=buying,
            residual=str(qty),
            attempts=[],
            fee_asset=spot.fee_asset,
            fee_rate=str(spot.fee_rate),
        )
        trial = hedge_order(probe, frame, tick, rules)
        test_status = "UNCHECKED"
        if verify_orders:
            spot.submit(trial, test_only=True)
            test_status = "TEST_ACCEPTED"
        trial_cost = D(trial["price"]) * D(trial["quantity"]) * (1 + spot.fee_rate)
        if buying:
            need = D(quote["dex_buy"]) * (1 + SLIP)
            inventory_ok = D(dex_quote) >= need + GAS and D(cx_base) >= qty and need.scaleb(6) <= quote_cap
        else:
            min_output = D(quote["dex_sell"]) * (1 - SLIP)
            inventory_ok = (
                D(dex_base) >= qty
                and qty.scaleb(ASSETS[cfg.asset][2]) <= base_cap
                and D(dex_quote) >= GAS
                and D(cx_quote) >= trial_cost
                and max(trial_cost, min_output).scaleb(6) <= cfg.cap_quote_raw
            )
        sides["DEX_BUY" if buying else "DEX_SELL"] = dict(
            inventory_available=inventory_ok,
            order_access=test_status,
            global_available_base=cx_base,
            global_available_quote=cx_quote,
            global_taker_rate=str(spot.fee_rate),
            global_fee_asset=spot.fee_asset,
        )
    funded = native >= cfg.max_gas_wei and any(side["inventory_available"] for side in sides.values())
    return dict(
        state="CHECKED" if funded else "INSUFFICIENT_INVENTORY",
        asset=cfg.asset,
        checked_block=frame["block"],
        checked_block_hash=frame["block_hash"],
        probe_notional_usdt=25,
        probe_base_quantity=str(qty),
        global_spot_identity="MATCHED",
        native_available_wei=str(native),
        native_required_wei=str(cfg.max_gas_wei),
        dex_available_base=dex_base,
        dex_available_quote=dex_quote,
        directions=sides,
    )


def signal_limits(cfg, signal):
    # A PAPER session can ask for stricter risk limits within the private authorization.
    loss = decimal(signal["max_loss_usdt"], positive=True)
    cooldown = signal["cooldown_seconds"]
    if type(cooldown) is not int or cooldown < 0:
        raise VenueError("INVALID_SIGNAL_COOLDOWN")
    return replace(
        cfg,
        max_loss_usdt=str(min(loss, D(cfg.max_loss_usdt))),
        cooldown_seconds=max(cooldown, cfg.cooldown_seconds),
    )


def execution_id(cfg, request):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request):
        raise ValueError("Use a short alphanumeric intent ID")
    return "0x" + keccak(text=f"flowshield/v3/{NETWORK.chain_id}/{cfg.contract}/{request}").hex()


def reconcile_manual(db, p, cfg, spot, client_id):
    # Attach an existing operator order only after the exchange proves its identity and fills.
    if p["state"] != "STOPPED" or p["identity"] != cfg.identity():
        raise VenueError("ONLY_A_STOPPED_RESIDUAL_CAN_ATTACH_A_MANUAL_HEDGE")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", client_id):
        raise ValueError("Invalid Global client order ID")
    for (encoded,) in db.execute("SELECT data FROM live_plan"):
        if any(a["client_id"] == client_id for a in json.loads(encoded)["attempts"]):
            raise VenueError("GLOBAL_ORDER_ALREADY_ATTRIBUTED")
    order = spot.request("GET", "/api/v1/spot/order", origClientOrderId=client_id, accountId=cfg.account_id)
    stamp = int(order["time"])
    qty = decimal(order["origQty"], positive=True)
    if not p["receipt"]["block_ms"] <= stamp <= now_ms() or qty > abs(D(p["residual"])) * D("1.0013"):
        raise VenueError("MANUAL_ORDER_OUTSIDE_RESIDUAL_OR_TIME_WINDOW")
    attempt = dict(
        client_id=client_id,
        symbol=cfg.asset + "USDT",
        side="SELL" if p["buy_base"] == (D(p["residual"]) > 0) else "BUY",
        quantity=str(qty),
        price=str(decimal(order["price"], positive=True)),
        received_ms=stamp,
        book_ms=stamp,
        sequence="manual:" + client_id,
        operator_supplied=True,
    )
    if spot.reconcile(attempt) is None:
        raise VenueError("MANUAL_ORDER_AWAITS_TERMINAL_STATUS")
    p["attempts"].append(attempt)
    save(db, p, "CEX_UNKNOWN", "ATTACHED_OPERATOR_IOC_FOR_RECONCILIATION")


def parser():
    p = argparse.ArgumentParser(
        description="Private FlowShield operator execution on HashKey mainnet and Global spot"
    )
    p.add_argument("--config", required=True, type=Path)
    cmd = p.add_subparsers(dest="command", required=True)
    check = cmd.add_parser("check", help="Check deployed contract, venue identity, fees and inventory")
    check.add_argument(
        "--verify-order-access",
        action="store_true",
        help="Validate both IOC sides using the non-matching Global orderTest endpoint",
    )
    start = cmd.add_parser(
        "start", help="Attempt one bounded funded plan after fresh quotes and private preflight"
    )
    start.add_argument("--direction", choices=["DEX_BUY", "DEX_SELL"], required=True)
    start.add_argument("--notional", type=int, choices=[25, 50, 100], required=True)
    start.add_argument("--confirm-testnet" if NETWORK.chain_id == 133 else "--confirm-funded", dest="confirm_funded", action="store_true", required=True)
    auto = cmd.add_parser("auto", help="Process at most one eligible AI decision from a live-feed PAPER run")
    auto.add_argument("--paper-db", required=True, type=Path)
    auto.add_argument("--session", required=True)
    auto.add_argument("--wait-seconds", default=60, type=int, choices=range(1, 121), metavar="1..120")
    auto.add_argument("--confirm-testnet" if NETWORK.chain_id == 133 else "--confirm-funded", dest="confirm_funded", action="store_true", required=True)
    watch = cmd.add_parser("watch", help="Supervise a bounded private window of eligible AI decisions")
    watch.add_argument("--paper-db", required=True, type=Path)
    watch.add_argument("--session", required=True)
    watch.add_argument("--watch-id", required=True, help="Reuse this window ID after a restart")
    watch.add_argument(
        "--duration-seconds", required=True, type=int, choices=range(1, 86401), metavar="1..86400"
    )
    watch.add_argument("--max-new-plans", required=True, type=int, choices=range(1, 101), metavar="1..100")
    watch.add_argument("--confirm-testnet" if NETWORK.chain_id == 133 else "--confirm-funded", dest="confirm_funded", action="store_true", required=True)
    manual = cmd.add_parser(
        "reconcile-manual", help="Verify a separate operator IOC hedge for a stopped residual"
    )
    manual.add_argument("--client-id", required=True)
    for item in (start, cmd.add_parser("resume"), cmd.add_parser("status"), manual):
        item.add_argument("--id", required=True, help="Stable operator intent ID, reused across recovery")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    cfg = Config.load(args.config)
    if args.command == "status":
        journal = Path(cfg.journal)
        if not journal.is_file():
            raise VenueError("UNKNOWN_INTENT_ID")
        if journal.stat().st_mode & 0o077:
            raise ValueError("Operator journal must be owner-only")
        with closing(sqlite3.connect(journal.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            p = load(db, execution_id(cfg, args.id))
        if p is None:
            raise VenueError("UNKNOWN_INTENT_ID")
        if p["identity"] != cfg.identity():
            raise VenueError("LIVE_PLAN_IDENTITY_MISMATCH")
        print(json.dumps(p, indent=2))
        return
    with locked_journal(cfg.journal) as db:
        p = load(db, execution_id(cfg, args.id)) if hasattr(args, "id") else None
        if args.command in ("resume", "reconcile-manual") and p is None:
            raise VenueError("UNKNOWN_INTENT_ID")
        if p is not None and p["identity"] != cfg.identity():
            raise VenueError("LIVE_PLAN_IDENTITY_MISMATCH")
        if args.command == "start" and p is not None:
            raise VenueError("INTENT_ID_ALREADY_EXISTS_USE_RESUME")
        dex = FundedDex(cfg)
        try:
            with (
                httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client,
                active_books([cfg.asset]) as books,
            ):
                spot = GlobalSpot(
                    client,
                    os.environ.get(NETWORK.credential_prefix + "_KEY"),
                    os.environ.get(NETWORK.credential_prefix + "_SECRET"),
                    cfg.account_id,
                )
                rpc = Rpc(cfg.rpc_url, client)
                info = client.get(REST_URL).raise_for_status().json()
                rules = SpotRules.from_info(cfg.asset, info)
                symbol_info = next(s for s in info["symbols"] if s["symbol"] == cfg.asset + "USDT")
                tick = decimal(
                    next(f for f in symbol_info["filters"] if f["filterType"] == "PRICE_FILTER")["tickSize"],
                    positive=True,
                )
                if args.command == "check":
                    dex.verify("latest")
                    validate_identity(rpc, cfg.asset, time.monotonic() + 30)
                    frame = observe(cfg.asset, books, rpc, rules, {}, time.monotonic() + 12, {})
                    report = funded_preflight(cfg, dex, spot, frame, rules, tick, args.verify_order_access)
                    print(json.dumps(report, indent=2))
                    if report["state"] != "CHECKED":
                        raise SystemExit(2)
                    return
                if args.command == "reconcile-manual":
                    reconcile_manual(db, p, cfg, spot, args.client_id)

                def dispatch(request, direction, notional, signal=None, check_window=None):
                    def authorize():
                        if check_window:
                            check_window()
                        if signal:
                            current = read_signal(
                                args.paper_db, args.session, cfg.asset, now_ms(), signal["paper_plan"]
                            )
                            if current != signal:
                                raise VenueError("PAPER_SIGNAL_EXPIRED_OR_CHANGED")

                    authorize()
                    validate_identity(rpc, cfg.asset, time.monotonic() + 30)
                    dex.verify("latest")
                    limits = signal_limits(cfg, signal) if signal else cfg
                    plan = prepare(
                        limits, request, direction, notional, dex, spot, books, rpc, rules, tick, signal
                    )
                    authorize()
                    reserve(db, plan, limits)
                    send_dex(db, plan, dex, confirm_signal=authorize)
                    return plan

                if args.command == "watch":
                    result = supervise(
                        db,
                        cfg,
                        args,
                        lambda req: execution_id(cfg, req),
                        lambda: read_signal(args.paper_db, args.session, cfg.asset, now_ms()),
                        lambda req, signal, guard: dispatch(
                            req, signal["direction"], signal["notional"], signal, guard
                        ),
                        lambda plan: advance(db, plan, cfg, dex, spot, books, tick, rules),
                        lambda plan: save(db, plan, "ABORTED", "RESTART_BEFORE_SIGNED_HASH"),
                        eligible=lambda signal: available_loss(db, signal_limits(cfg, signal)),
                        notify=lambda event: print(json.dumps(event), flush=True),
                    )
                    print(json.dumps(result), flush=True)
                    if result["state"] != "COMPLETE":
                        raise SystemExit(2)
                    return
                if args.command == "start":
                    p = dispatch(args.id, args.direction, args.notional)
                elif args.command == "auto":
                    if args.paper_db.samefile(cfg.journal):
                        raise ValueError("Separate PAPER and funded journals are required")
                    until = time.monotonic() + args.wait_seconds
                    signal = None
                    while time.monotonic() < until:
                        signal = read_signal(args.paper_db, args.session, cfg.asset, now_ms())
                        if signal:
                            break
                        time.sleep(0.25)
                    if not signal:
                        print(json.dumps({"state": "WAIT", "reason": "NO_FRESH_ELIGIBLE_MODEL_DECISION"}))
                        return
                    request = "ai-" + signal["paper_plan"]
                    print(json.dumps({"operator_intent": request, "session": args.session}), flush=True)
                    if load(db, execution_id(cfg, request)):
                        raise VenueError("INTENT_ID_ALREADY_EXISTS_USE_RESUME")
                    p = dispatch(request, signal["direction"], signal["notional"], signal)
                elif p["state"] == "PREPARED":
                    save(db, p, "ABORTED", "RESTART_BEFORE_SIGNED_HASH")
                end = time.monotonic() + 60
                while (
                    p["state"] in ("DEX_PENDING", "HEDGE_PENDING", "CEX_UNKNOWN") and time.monotonic() < end
                ):
                    advance(db, p, cfg, dex, spot, books, tick, rules)
                    time.sleep(0.25 if p["state"] == "HEDGE_PENDING" else 1)
                print(json.dumps(p, indent=2))
        finally:
            dex.close()


if __name__ == "__main__":
    try:
        main()
    except (VenueError, MarketError) as exc:
        sys.exit(str(exc))
