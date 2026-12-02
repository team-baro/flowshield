"""Read-only HashKey testnet status at one canonical block."""

import logging
import re
import threading
import time

import httpx
from eth_abi.exceptions import DecodingError

from .market import MarketError, Rpc, call_at, now_ms, unpack
from .v3_market import validate_identity
from .v3_network import TESTNET

CACHE_SECONDS = 30
ERROR_SECONDS = 10
DEADLINE_SECONDS = 9
LOG = logging.getLogger(__name__)


class StatusUnavailable(Exception):
    """Public, retryable failure reading testnet evidence."""


def read_status(rpc, deadline):
    chain, block = rpc.batch([("eth_chainId", []), ("eth_getBlockByNumber", ["latest", False])], deadline)
    if int(chain, 16) != 133 or TESTNET.chain_id != 133:
        raise MarketError("TESTNET_CHAIN_MISMATCH")
    tag = block["number"]
    height = int(tag, 16)
    block_hash = block["hash"]
    if height <= 0 or not re.fullmatch(r"0x[0-9a-fA-F]{64}", block_hash):
        raise MarketError("INVALID_BLOCK")
    calls = []
    for asset in ("ETH", "BTC"):
        validate_identity(rpc, asset, deadline, network=TESTNET, tag=tag)
        base, _, _ = TESTNET.assets[asset]
        calls.append(call_at(TESTNET.quoter, tag, "quoteExactInputSingle((address,address,uint256,uint24,uint160))",
                             ("(address,address,uint256,uint24,uint160)",),
                             ((TESTNET.usdt, base, 25 * 10**6, TESTNET.fee, 0),)))
    results = rpc.batch(calls, deadline)
    checked, = rpc.batch([("eth_getBlockByNumber", [tag, False])], deadline)
    if not checked or checked["number"] != tag or checked["hash"] != block_hash:
        raise MarketError("BLOCK_REORG")

    quotes = []
    for asset, raw in zip(("ETH", "BTC"), results, strict=True):
        amount, *_ = unpack(raw, "uint256", "uint160", "uint32", "uint256")
        if amount <= 0:
            raise MarketError("QUOTE_UNAVAILABLE")
        _, pool, decimals = TESTNET.assets[asset]
        integer, fractional = divmod(amount, 10**decimals)
        output = (f"{integer}.{fractional:0{decimals}d}").rstrip("0").rstrip(".")
        quotes.append({"asset": asset, "pool": pool, "quote_input": "25", "base_output": output})
    return {"chain_id": 133, "mode": "TESTNET", "observed_ms": now_ms(), "block_number": height,
            "block_hash": block_hash, "quotes": quotes, "dex_tx": None, "cex_fill": None}


def _collect():
    deadline = time.monotonic() + DEADLINE_SECONDS
    with httpx.Client(trust_env=False, headers={"User-Agent": "FlowShield/0.3"}) as client:
        return read_status(Rpc(TESTNET.rpc_url, client), deadline)


class StatusProbe:
    def __init__(self, collect):
        self.collect = collect
        self.lock = threading.Lock()
        self.expires = 0.0
        self.cached = None

    def get(self):
        # At most one RPC fan-out per process. A concurrent HTTP request never queues another probe.
        if not self.lock.acquire(blocking=False):
            raise StatusUnavailable()
        try:
            if time.monotonic() >= self.expires:
                try:
                    self.cached = self.collect()
                except (MarketError, httpx.HTTPError, ValueError, TypeError, KeyError, ArithmeticError, DecodingError):
                    self.cached = None
                    self.expires = time.monotonic() + ERROR_SECONDS
                    LOG.warning("HashKey testnet status verification failed")
                else:
                    self.expires = time.monotonic() + CACHE_SECONDS
            if self.cached is None:
                raise StatusUnavailable()
            return self.cached
        finally:
            self.lock.release()


status_probe = StatusProbe(_collect)
