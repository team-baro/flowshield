import time
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest
from eth_abi import encode

from flowshield.config import Config
from flowshield.market import Market, MarketError, Rpc, now_ms, retry_after_seconds, unpack, walk


def test_gate_book_walk_requires_depth():
    levels = [(D("1.05"), D(2)), (D("1.10"), D(3))]
    assert walk(levels, D(4)) == D("4.30")
    with pytest.raises(MarketError, match="DEPTH_INSUFFICIENT"):
        walk(levels, D(6))


def test_rpc_batch_restores_response_order_and_respects_retry_after():
    seen = []

    def route(request):
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(429, headers={"Retry-After": "75"})
        return httpx.Response(200, json=[{"id": 1, "result": "b"}, {"id": 0, "result": "a"}])

    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        rpc = Rpc("https://example.test", client)
        deadline = time.monotonic() + 1
        with pytest.raises(MarketError, match="SESSION_DEADLINE"):
            rpc.batch([("first", []), ("second", [])], deadline)
        assert rpc.next_at - time.monotonic() > 70
        rpc.next_at = 0
        assert rpc.batch([("first", []), ("second", [])], deadline) == ["a", "b"]
    assert retry_after_seconds(None) == 5


def test_exact_quote_currency_and_explicit_block(monkeypatch):
    config = Config.load(Path("config/paper-v0.2.yaml"))
    block = {"number": "0x10", "timestamp": hex(now_ms() // 1000), "hash": "0xconfirmed"}

    rpc_calls = []
    def fake_rpc(calls, deadline):
        rpc_calls.append(calls)
        if len(calls) == 1:
            return [block]
        assert all(name == "eth_call" for name, _ in calls)
        assert all(payload[-1] == "0x10" for name, payload in calls if name == "eth_call")
        buy, sell = [payload[0]["data"] for _, payload in calls[:2]]
        types = ("address", "address", "uint256", "uint24", "uint160")
        expected_types = ("uint256", "uint160", "uint32", "uint256")
        buy_tokens = unpack("0x" + buy[10:], *types)
        sell_tokens = unpack("0x" + sell[10:], *types)
        assert buy[:10] == "0xbd21704a"
        assert sell[:10] == "0xc6a5026a"
        assert buy_tokens == (config.quote_token, config.base_token, 625 * 10**18, 3000, 0)
        assert sell_tokens == (config.base_token, config.quote_token, 625 * 10**18, 3000, 0)
        return ["0x" + encode(expected_types, [number, 1, 1, 1]).hex() for number in (49_100_000, 49_000_000)
                ] + ["0x123", "0x456"]

    with httpx.Client() as client:
        market = Market(config, client)
        market.precision = 0
        market.metadata = {"min_base_amount": "1", "min_quote_amount": "3", "max_quote_amount": None}
        monkeypatch.setattr(market.rpc, "batch", fake_rpc)
        monkeypatch.setattr(market, "gate", lambda *args, **kw: {
            "id": 123, "current": now_ms(), "update": now_ms() - 50,
            "bids": [["0.0799", "850"]], "asks": [["0.0801", "850"]]
        })
        got = market.read(config, None, time.monotonic() + 5)
    assert rpc_calls[-1] == [("eth_getBlockByNumber", ["0x10", False])]
    assert got.error is None
    assert (got.quantity, got.dex_buy, got.dex_sell, got.cex_buy) == (D(625), D("49.1"), D(49), D("50.0625"))
