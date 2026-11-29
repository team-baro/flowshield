import hashlib
import json
from decimal import Decimal as D

import pytest
from eth_abi import decode, encode

from flowshield import v3_market as m
from flowshield.market import MarketError


def raw_book(**overrides):
    return {
        "o": 0,
        "s": "ETHUSDT",
        "v": "200_18",
        "t": 10_000,
        "b": [["1999", "2"]],
        "a": [["2001", "2"]],
    } | overrides


def rules():
    return m.SpotRules(D("0.0001"), D("0.0001"), D(100), D(1), D(200000))


def test_snapshots_and_versions():
    books = m.Books(("ETH",))
    first = m.snapshot(raw_book(), 10_050)
    books.accept("ETH", first)
    books.accept("ETH", first)
    # Each push is a complete book and may cover many exchange revisions.
    books.accept("ETH", m.snapshot(raw_book(v="219_18"), 10_100))
    seen, gap = books.drain("ETH", through_ms=10_075)
    assert [x["sequence"] for x in seen] == ["200_18"] and not gap
    seen, gap = books.drain("ETH")
    assert [x["sequence"] for x in seen] == ["219_18"] and not gap
    with pytest.raises(MarketError, match="BOOK_VERSION_CONFLICT"):
        books.accept("ETH", m.snapshot(raw_book(v="219_18", b=[["1998", "2"]]), 10_200))
    with pytest.raises(MarketError, match="BOOK_VERSION_REGRESSION"):
        books.accept("ETH", first)
    with pytest.raises(MarketError, match="BOOK_INVALID_VERSION"):
        m.snapshot(raw_book(o=1), 10_100)
    with pytest.raises(MarketError, match="BOOK_TIME_INVALID"):
        m.snapshot(raw_book(), 16_000)


class Quotes:
    block = {"number": "0x8", "timestamp": "0xa", "hash": "0x" + "1" * 64}

    def __init__(self, reorg=False):
        self.reorg = reorg

    def batch(self, calls, deadline):
        if len(calls) == 1:
            if calls[0] == ("eth_getBlockByNumber", ["latest", False]):
                return [self.block]
            assert calls[0] == ("eth_getBlockByNumber", ["0x8", False])
            return [self.block | {"hash": "changed"}] if self.reorg else [self.block]
        assert all(method == "eth_call" and params[1] == "0x8" for method, params in calls)
        values = ["0x01", "0x10"]
        for i, (method, params) in enumerate(calls[2:]):
            data = bytes.fromhex(params[0]["data"][2:])
            tokens = decode(["(address,address,uint256,uint24,uint160)"], data[4:])[0]
            amount = tokens[2]
            assert tokens[:2] == (
                (m.USDT, m.ASSETS["ETH"][0]) if i % 2 == 0 else (m.ASSETS["ETH"][0], m.USDT)
            )
            values.append(
                "0x"
                + encode(
                    ["uint256", "uint160", "uint32", "uint256"], [amount * 2000 // 10**12, 1, 1, 1]
                ).hex()
            )
        return values


def test_pinned_both_directions_and_fixed_size(monkeypatch):
    monkeypatch.setattr(m, "now_ms", lambda: 10_350)
    books = m.Books(("ETH",))
    books.accept("ETH", m.snapshot(raw_book(), 10_050))
    fixed = {}
    frame = m.observe("ETH", books, Quotes(), rules(), fixed, 999, {})
    assert [D(q["quantity"]) for q in frame["quotes"]] == [D("0.0125"), D("0.025"), D("0.05")]
    assert [D(q["dex_buy"]) for q in frame["quotes"]] == list(map(D, m.LADDER))
    assert D(frame["quotes"][0]["cex_buy"]) == D("25.0125")
    # The next book can have too little depth for large sizes. Smaller sizes still survive.
    books.accept(
        "ETH", m.snapshot(raw_book(v="220_18", b=[["2999", "0.013"]], a=[["3001", "0.015"]]), 10_150)
    )
    second = m.observe("ETH", books, Quotes(), rules(), fixed, 999, {})
    assert [D(q["quantity"]) for q in second["quotes"]] == [D("0.0125")]
    with pytest.raises(MarketError, match="BLOCK_REORG"):
        m.observe("ETH", books, Quotes(reorg=True), rules(), fixed, 999, {})


def test_checksummed_replay_and_interrupted_tail(tmp_path):
    path = tmp_path / "recording.jsonl"
    row = dict(schema=m.SCHEMA, source=m.SOURCE, asset="ETH", error="BOOK_STALE", recorded_ms=1, raw={})
    line = (json.dumps(row) + "\n").encode()
    path.write_bytes(line + b'{"half":')
    manifest = {
        "schema": m.SCHEMA,
        "sha256": hashlib.sha256(line).hexdigest(),
        "byte_count": len(line),
        "complete": False,
    }
    m._checkpoint(tmp_path / "recording.jsonl.manifest.json", manifest)
    assert list(m.read_recording(path)) == [row]
    m._checkpoint(tmp_path / "recording.jsonl.manifest.json", manifest | {"complete": True})
    with pytest.raises(ValueError, match="size mismatch"):
        list(m.read_recording(path))
    path.write_bytes(line.replace(b"BOOK_STALE", b"BOOK_FRESH"))
    with pytest.raises(ValueError, match="checksum"):
        list(m.read_recording(path))


def test_quiet_market_stays_subscribed_and_does_not_drop_other_book():
    books = m.Books(("ETH", "BTC"))
    books.receive("ETH", raw_book(), 16_000)
    books.receive("BTC", raw_book(t=15_990), 16_000)
    with pytest.raises(MarketError, match="BOOK_TIME_INVALID"):
        books.view("ETH")
    assert books.evidence("ETH")["book_ms"] == 10_000
    assert books.view("BTC")["book_ms"] == 15_990
    books.receive("ETH", raw_book(t=17_000, v="220_18"), 17_050)
    assert books.view("ETH")["book_ms"] == 17_000
    assert not books.drain("BTC")[1]
