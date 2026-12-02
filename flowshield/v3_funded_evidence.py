"""Publish a bounded, read-only snapshot of operator-verified HashKey settlements."""

import argparse
import json
import os
import sqlite3
import stat
import tempfile
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .market import now_ms
from .v3_live import Config, execution_id
from .v3_live_venues import FundedDex, GlobalSpot
from .v3_market import ASSETS, NETWORK

LIMIT = 50
MAX_BYTES = 128 * 1024
Hash = Annotated[str, Field(pattern=r"^0x[0-9a-f]{64}$")]
Address = Annotated[str, Field(pattern=r"^0x[0-9a-f]{40}$")]
Amount = Annotated[str, Field(max_length=96, pattern=r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")]
Wei = Annotated[str, Field(max_length=78, pattern=r"^[1-9][0-9]*$")]
Timestamp = Annotated[int, Field(gt=0, le=253402300799999)]  # End of UTC year 9999.


class EvidenceUnavailable(ValueError):
    """A configured publication could not be safely read."""


class FundedTrade(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    asset: Literal["ETH", "BTC"]
    direction: Literal["DEX_BUY", "DEX_SELL"]
    selection_source: Literal["live_feed_agent", "operator", "unrecorded"]
    operator_assisted_hedge: bool
    chain_id: Literal[177]
    execution_id: Hash
    contract: Address
    deployment_tx: Hash
    transaction_hash: Hash
    block_number: Annotated[int, Field(gt=0, lt=2**53)]
    block_hash: Hash
    settled_ms: Timestamp
    quantity: Amount
    quote_cash_pnl: Amount
    pnl_after_gas_bound: Amount
    gas_wei: Wei
    hsk_usdt_upper_bound: Amount
    fees_usdt: Amount
    fees_base: Amount
    cex_fills: Annotated[int, Field(gt=0, le=100_000)]
    residual: Amount

    @model_validator(mode="after")
    def check_settlement(self):
        if (
            Decimal(self.quantity) <= 0 or Decimal(self.residual) != 0
            or Decimal(self.fees_base) < 0 or Decimal(self.fees_usdt) < 0
            or Decimal(self.hsk_usdt_upper_bound) <= 0
            or Decimal(self.quote_cash_pnl) - Decimal(self.gas_wei).scaleb(-18) * Decimal(self.hsk_usdt_upper_bound)
            != Decimal(self.pnl_after_gas_bound)
        ):
            raise ValueError("Inconsistent funded settlement")
        return self


class OpenIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    execution_id: Hash
    direction: Literal["DEX_BUY", "DEX_SELL"]
    state: Literal["PREPARED", "DEX_PENDING", "HEDGE_PENDING", "CEX_UNKNOWN", "STOPPED"]
    as_of_ms: Timestamp
    residual_base: Amount | None

    @model_validator(mode="after")
    def check_exposure(self):
        unknown = self.state in ("DEX_PENDING", "CEX_UNKNOWN")
        if (self.residual_base is None) != unknown:
            raise ValueError("Uncertain executions require an unknown residual")
        if self.state == "PREPARED" and Decimal(self.residual_base) != 0:
            raise ValueError("An unsigned intent cannot have exposure")
        return self


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    asset: Literal["ETH", "BTC"]
    contract: Address
    observed_ms: Timestamp
    block_number: Annotated[int, Field(gt=0, lt=2**53)]
    block_hash: Hash
    dex_spendable_base: Amount
    dex_spendable_usdt: Amount
    cex_available_base: Amount
    cex_available_usdt: Amount
    open_intents: Annotated[list[OpenIntent], Field(max_length=16)]

    @model_validator(mode="after")
    def check_inventory(self):
        balances = [self.dex_spendable_base, self.dex_spendable_usdt,
                    self.cex_available_base, self.cex_available_usdt]
        if any(Decimal(value) < 0 for value in balances) or any(
            intent.as_of_ms > self.observed_ms for intent in self.open_intents
        ):
            raise ValueError("Invalid position observation")
        return self


class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["published"]
    as_of_ms: Timestamp
    trades: Annotated[list[FundedTrade], Field(max_length=LIMIT)]
    positions: Annotated[list[Position], Field(max_length=16)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_trade_set(self):
        hashes = {trade.transaction_hash for trade in self.trades}
        if len(hashes) != len(self.trades) or any(trade.settled_ms > self.as_of_ms for trade in self.trades):
            raise ValueError("Invalid published transaction set")
        contracts = {position.contract for position in self.positions}
        intent_ids = [intent.execution_id for position in self.positions for intent in position.open_intents]
        if len(contracts) != len(self.positions) or any(p.observed_ms > self.as_of_ms for p in self.positions):
            raise ValueError("Invalid inventory snapshot")
        if len(set(intent_ids)) != len(intent_ids) or set(intent_ids) & {trade.execution_id for trade in self.trades}:
            raise ValueError("Duplicate open execution")
        return self


def _read(path: Path, model=Publication):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Invalid publication file")
        data = file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Publication exceeds the size limit")
        return model.model_validate_json(data)


def read_public_results() -> dict:
    path = os.environ.get("FLOWSHIELD_FUNDED_RESULTS_FILE")
    if not path:
        return {"status": "unpublished", "as_of_ms": None, "trades": []}
    try:
        return _read(Path(path)).model_dump(exclude_unset=True)
    except (OSError, ValueError, ArithmeticError) as exc:
        raise EvidenceUnavailable("Configured publication is unavailable") from exc


def _journal(cfg: Config, include_positions: bool):
    path = Path(cfg.journal)
    if not path.is_absolute() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Provide an existing operator-only funded journal")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        # Filter before limiting. A single treasury journal can hold both assets or a previous deployment.
        rows = db.execute(
            """SELECT data FROM live_plan WHERE state='SETTLED'
               AND json_extract(data,'$.identity.contract')=? AND json_extract(data,'$.asset')=?
               ORDER BY json_extract(data,'$.updated_ms') DESC, id DESC LIMIT ?""",
            (cfg.contract, cfg.asset, LIMIT),
        )
        settled = [json.loads(row[0]) for row in rows]
        opened = []
        if include_positions:
            entries = db.execute(
                """SELECT data FROM live_plan WHERE state NOT IN ('SETTLED','REVERTED','ABORTED')
                   AND json_extract(data,'$.identity.contract')=? AND json_extract(data,'$.asset')=?
                   ORDER BY id LIMIT 17""", (cfg.contract, cfg.asset),
            )
            opened = [json.loads(row[0]) for row in entries]
            if len(opened) > 16:
                raise ValueError("Too many open intents for a complete position report")
        return settled, opened


def _selection_source(cfg, plan, direction):
    selected = plan.get("selected_candidate") or {}
    if not selected:
        return "unrecorded"
    expected = f"{cfg.asset}-{direction}-{selected['notional']}"
    if selected["direction"] != direction or Decimal(selected["quantity"]) != Decimal(plan["quantity"]):
        raise ValueError("Selected candidate differs from execution")
    if "paper_plan" in selected:
        if (not selected.get("model") or selected.get("candidate_id") != expected
            or execution_id(cfg, "ai-" + selected["paper_plan"]) != plan["id"]):
            raise ValueError("Live-feed decision does not identify this execution")
        return "live_feed_agent"
    if selected.get("id") != expected:
        raise ValueError("Operator selection does not identify this candidate")
    return "operator"


def _fill_id(row):
    return str(row["id"])


def _reconcile_hedges(cfg, plan, receipt, spot, seen_orders):
    delta = Decimal(0)
    cex_cash = fees_usdt = fees_base = Decimal(0)
    fill_count = 0
    for attempt in plan["attempts"]:
        if attempt["symbol"] != cfg.asset + "USDT" or attempt["side"] not in ("BUY", "SELL"):
            raise ValueError("Hedge belongs to a different instrument")
        actual = spot.reconcile(attempt)  # Authenticated GETs only; order submission is never called.
        recorded = attempt["result"]
        if actual is None or actual["order_id"] != recorded["order_id"] or actual["status"] != recorded["status"]:
            raise ValueError("Global order is unavailable or no longer matches")
        order = (cfg.account_id, attempt["symbol"], actual["order_id"])
        if order in seen_orders:
            raise ValueError("Global order is already attributed to another hedge")
        seen_orders.add(order)
        if sorted(actual["fills"], key=_fill_id) != sorted(recorded["fills"], key=_fill_id):
            raise ValueError("Global trade history differs from the funded journal")
        if any(not receipt["block_ms"] <= int(fill["time"]) <= plan["updated_ms"] for fill in actual["fills"]):
            raise ValueError("Global fill is outside the funded execution window")
        fee, base_fee = Decimal(actual["fee"]), Decimal(actual["base_fee"])
        side = 1 if attempt["side"] == "BUY" else -1
        delta += side * Decimal(actual["quantity"]) - base_fee
        cex_cash -= side * Decimal(actual["notional"]) + fee
        fees_usdt += fee
        fees_base += base_fee
        fill_count += len(actual["fills"])
    return delta, cex_cash, fees_usdt, fees_base, fill_count


def _verified_trade(cfg, plan, dex, spot, seen_orders, *, model=FundedTrade):
    if (plan["identity"] != cfg.identity() or plan["asset"] != cfg.asset
        or plan["state"] != "SETTLED" or plan["reason"] != "DEX_RECEIPT_AND_GLOBAL_TRADES_RECONCILED"):
        raise ValueError("Settlement does not match the configured deployment")
    receipt = dex.confirmed(plan)
    if receipt is None or receipt != plan["receipt"] or receipt["status"] != "FILLED":
        raise ValueError("Canonical DEX receipt does not match the funded journal")
    dex.verify(hex(receipt["block"]))
    buy = plan["buy_base"]
    if not isinstance(buy, bool):
        raise ValueError("Invalid DEX direction")
    quantity_raw = int(receipt["amount_out"] if buy else receipt["amount_in"])
    quantity = Decimal(quantity_raw).scaleb(-ASSETS[cfg.asset][2])
    dex_cash = Decimal(-int(receipt["amount_in"]) if buy else int(receipt["amount_out"])).scaleb(-6)
    if quantity != Decimal(plan["quantity"]) or dex_cash != Decimal(plan["dex_cash"]):
        raise ValueError("Journal DEX cash or quantity differs from the confirmed swap")

    delta, cex_cash, fees_usdt, fees_base, fill_count = _reconcile_hedges(cfg, plan, receipt, spot, seen_orders)
    residual = (quantity if buy else -quantity) + delta
    pnl = dex_cash + cex_cash
    if any(value != Decimal(plan[key]) for key, value in (
        ("residual", residual), ("cex_cash", cex_cash), ("quote_cash_pnl", pnl),
        ("fees_usdt", fees_usdt), ("fees_base", fees_base),
    )):
        raise ValueError("Journal settlement differs from authenticated Global fills")

    direction = "DEX_BUY" if buy else "DEX_SELL"
    return model(
        asset=cfg.asset, direction=direction, chain_id=NETWORK.chain_id,
        selection_source=_selection_source(cfg, plan, direction),
        operator_assisted_hedge=any(a.get("operator_supplied") is True for a in plan["attempts"]),
        execution_id=plan["id"], contract=cfg.contract, deployment_tx=cfg.deployment_tx,
        transaction_hash=plan["tx_hash"], block_number=receipt["block"], block_hash=receipt["block_hash"],
        settled_ms=plan["updated_ms"], quantity=format(quantity, "f"), quote_cash_pnl=format(pnl, "f"),
        pnl_after_gas_bound=format(Decimal(plan["pnl_after_gas_bound"]), "f"), gas_wei=str(receipt["gas_wei"]),
        hsk_usdt_upper_bound=format(Decimal(plan["hsk_usdt_upper_bound"]), "f"),
        fees_usdt=format(fees_usdt, "f"), fees_base=format(fees_base, "f"),
        cex_fills=fill_count, residual=format(residual, "f"),
    )


def _open_intent(cfg, plan, dex, spot, seen_orders):
    if plan["identity"] != cfg.identity() or type(plan["buy_base"]) is not bool:
        raise ValueError("Open execution identity does not match")
    state = plan["state"]
    residual = None
    if state == "PREPARED":
        if plan.get("tx_hash") or plan["attempts"]:
            raise ValueError("Prepared execution has an unexpected external attempt")
        residual = "0"
    elif state in ("HEDGE_PENDING", "STOPPED"):
        receipt = dex.confirmed(plan)
        if not receipt or receipt["status"] != "FILLED" or receipt != plan.get("receipt"):
            raise ValueError("Open execution does not have a canonical swap")
        if any("result" not in attempt for attempt in plan["attempts"]):
            raise ValueError("Open execution has an unreconciled IOC")
        delta, *_ = _reconcile_hedges(cfg, plan, receipt, spot, seen_orders)
        buying = plan["buy_base"]
        value = int(receipt["amount_out"] if buying else receipt["amount_in"])
        quantity = Decimal(value if buying else -value).scaleb(-ASSETS[cfg.asset][2])
        signed = quantity + delta
        if signed != Decimal(plan["residual"]) * (1 if buying else -1):
            raise ValueError("Open exposure differs from the verified hedge")
        residual = format(signed, "f")
    return OpenIntent(execution_id=plan["id"], direction="DEX_BUY" if plan["buy_base"] else "DEX_SELL",
                      state=state, as_of_ms=plan["updated_ms"], residual_base=residual)


def _position(cfg, plans, dex, spot, seen_orders):
    head = int(dex.rpc("eth_blockNumber", []), 16)
    height = head - cfg.confirmations + 1
    tag = hex(height)
    block = dex.block(tag)
    if int(block["number"], 16) != height:
        raise ValueError("Inventory block differs from requested height")
    dex.verify(tag)
    base, quote = dex.inventory(tag)
    cex_base, cex_quote = spot.available_balances(cfg.asset)
    opened = [_open_intent(cfg, plan, dex, spot, seen_orders) for plan in plans]
    if dex.block(tag)["hash"] != block["hash"]:
        raise ValueError("Inventory block changed during verification")
    return Position(asset=cfg.asset, contract=cfg.contract, observed_ms=now_ms(),
                    block_number=height, block_hash=block["hash"], open_intents=opened,
                    dex_spendable_base=format(Decimal(base), "f"), dex_spendable_usdt=format(Decimal(quote), "f"),
                    cex_available_base=format(Decimal(cex_base), "f"), cex_available_usdt=format(Decimal(cex_quote), "f"))


def _write(output: Path, publication):
    # Only replace an existing valid publication. In particular, never overwrite a key, config or database.
    if output.suffix != ".json" or output.is_symlink():
        raise ValueError("Choose a regular .json output file")
    if output.exists():
        _read(output, type(publication))
    data = publication.model_dump_json(exclude_unset=True).encode() + b"\n"
    if len(data) > MAX_BYTES:
        raise ValueError("Publication exceeds the size limit")
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".funded-", delete=False) as temp:
        name = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(name, output)
        finally:
            name.unlink(missing_ok=True)


def publish(configs: list[Config], output: Path, *, include_positions: bool = False):
    if NETWORK.chain_id != 177 or any(cfg.rpc_url != NETWORK.rpc_url for cfg in configs):
        raise ValueError("Funded results require the HashKey mainnet environment")
    journals = {cfg: _journal(cfg, include_positions) for cfg in configs}
    plans = [(cfg, p) for cfg, (settled, _) in journals.items() for p in settled]
    plans.sort(key=lambda pair: (pair[1]["updated_ms"], pair[1]["id"]), reverse=True)
    selected = plans[:LIMIT]
    trades, positions, seen_orders = [], [], set()
    with httpx.Client(timeout=10, trust_env=False) as client:
        for cfg in configs:
            with closing(FundedDex(cfg)) as dex:
                spot = GlobalSpot(client, os.getenv("FLOWSHIELD_GLOBAL_KEY"), os.getenv("FLOWSHIELD_GLOBAL_SECRET"), cfg.account_id)
                for owner, plan in selected:
                    if owner is cfg:
                        trades.append(_verified_trade(cfg, plan, dex, spot, seen_orders))
                if include_positions:
                    positions.append(_position(cfg, journals[cfg][1], dex, spot, seen_orders))
    if include_positions and any(_journal(cfg, True) != saved for cfg, saved in journals.items()):
        raise ValueError("Private journal changed during export; retry publication")
    trades.sort(key=lambda trade: (trade.settled_ms, trade.execution_id), reverse=True)
    optional = {"positions": positions} if include_positions else {}
    publication = Publication(status="published", as_of_ms=now_ms(), trades=trades, **optional)
    _write(output, publication)
    return len(trades)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", action="append", required=True, help="Private operator configuration, repeat for each deployment")
    parser.add_argument("--output", type=Path, required=True, help="Local publication file for the hosted reader")
    parser.add_argument("--include-positions", action="store_true", help="Also disclose available inventory and open execution exposure")
    args = parser.parse_args()
    try:
        count = publish([Config.load(path, require_signer=False) for path in args.config], args.output,
                        include_positions=args.include_positions)
    except (ValueError, OSError, sqlite3.Error, RuntimeError, KeyError, TypeError, ArithmeticError) as exc:
        # Database fields, authenticated endpoints and configuration details stay on the operator host.
        parser.exit(1, f"Funded evidence export failed ({type(exc).__name__}). Previous publication retained.\n")
    print(f"Published {count} reconciled trades.")


if __name__ == "__main__":
    main()
