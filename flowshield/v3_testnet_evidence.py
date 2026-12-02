"""Export only a reconciled chain-133 swap and matched HashKey Global SIM IOC fills."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, model_validator

from .market import now_ms
from .v3_funded_evidence import EvidenceUnavailable, FundedTrade, Timestamp, _journal, _read, _verified_trade, _write
from .v3_live import Config
from .v3_live_venues import FundedDex, GlobalSpot
from .v3_market import NETWORK
from .v3_network import TESTNET

RESULTS_ENV = "FLOWSHIELD_TESTNET_RESULTS_FILE"


class SandboxTrade(FundedTrade):
    chain_id: Literal[133]


class SandboxPublication(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    mode: Literal["TESTNET"]
    chain_id: Literal[133]
    venue: Literal["HashKey Global SIM"]
    as_of_ms: Timestamp
    trade: SandboxTrade

    @model_validator(mode="after")
    def check_time(self):
        if self.trade.settled_ms > self.as_of_ms:
            raise ValueError("Execution settled after publication")
        return self


def publish(configs, output):
    if NETWORK != TESTNET or any(cfg.rpc_url != TESTNET.rpc_url for cfg in configs):
        raise ValueError("Start the dedicated HashKey testnet exporter")
    # Pick exactly one settled candidate. An incomplete or unverified pair cannot replace a good snapshot.
    selected = [(cfg, plans[0]) for cfg in configs if (plans := _journal(cfg, False)[0])]
    if not selected:
        raise ValueError("No reconciled sandbox pair has been recorded")
    cfg, plan = max(selected, key=lambda pair: (pair[1]["updated_ms"], pair[1]["id"]))
    with httpx.Client(timeout=10, trust_env=False) as client, closing(FundedDex(cfg)) as dex:
        spot = GlobalSpot(client, os.getenv("FLOWSHIELD_SIM_KEY"), os.getenv("FLOWSHIELD_SIM_SECRET"), cfg.account_id)
        trade = _verified_trade(cfg, plan, dex, spot, set(), model=SandboxTrade)
    doc = SandboxPublication(mode="TESTNET", chain_id=133, venue="HashKey Global SIM", as_of_ms=now_ms(), trade=trade)
    _write(output, doc)


def public_pair():
    file = os.getenv(RESULTS_ENV)
    if not file:
        return {"dex_tx": None, "cex_fill": None}
    try:
        doc = _read(Path(file), SandboxPublication)
    except FileNotFoundError:
        return {"dex_tx": None, "cex_fill": None}
    except (OSError, ValueError, ArithmeticError) as exc:
        raise EvidenceUnavailable("The testnet pair publication is unavailable") from exc
    trade = doc.trade
    dex = trade.model_dump(include={"asset", "direction", "contract", "execution_id", "transaction_hash",
                                   "block_number", "block_hash", "quantity"})
    hedge = {"execution_id": trade.execution_id, "venue": doc.venue, "fill_count": trade.cex_fills,
             "residual_base": trade.residual, "settled_ms": trade.settled_ms}
    return {"dex_tx": dex, "cex_fill": hedge}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, action="append", help="Testnet ETH or BTC configuration, repeatable")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        publish([Config.load(path, require_signer=False) for path in args.config], args.output)
    except (ValueError, OSError, sqlite3.Error, RuntimeError, KeyError, TypeError, ArithmeticError) as exc:
        parser.exit(1, f"Testnet evidence export failed ({type(exc).__name__}).\n")
    print("Published one reconciled HashKey testnet and Global SIM pair.")
