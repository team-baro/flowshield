from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from flowshield import v3_probe as q


def test_cache_singleflight_and_failure():
    started, release = Event(), Event()
    calls = []

    def collect(asset):
        calls.append(asset)
        started.set()
        release.wait(2)
        return q._unavailable(asset, "BOOK_STALE", book_ms=100)

    service = q.QuoteProbe(collect)
    try:
        with ThreadPoolExecutor(1) as caller:
            active = caller.submit(service.get, "ETH")
            assert started.wait(1)
            assert service.get("BTC")["reason"] == "PROBE_IN_PROGRESS"
            assert service.get("ETH")["reason"] == "PROBE_IN_PROGRESS"
            release.set()
            first = active.result()
        second = service.get("ETH")
        assert first == second and first["book_ms"] == 100 and calls == ["ETH"]
        second["reason"] = "CHANGED"
        assert service.get("ETH")["reason"] == "BOOK_STALE"
        assert service.get("BTC")["asset"] == "BTC" and calls == ["ETH", "BTC"]
        with pytest.raises(ValueError):
            service.get("https://example.test")
    finally:
        release.set()
        service.worker.shutdown()


def test_slow_worker_finishes_in_background(monkeypatch):
    monkeypatch.setattr(q, "REQUEST_SECONDS", 0.01)
    release = Event()

    def collect(asset):
        release.wait(1)
        return {"status": "ok", "asset": asset}

    service = q.QuoteProbe(collect)
    try:
        assert service.get("BTC")["reason"] == "PROBE_IN_PROGRESS"
        release.set()
        service.worker.shutdown()
        assert service.get("BTC") == {"status": "ok", "asset": "BTC"}
    finally:
        release.set()
        service.worker.shutdown()


def test_paired_quote_uses_verified_market_and_exact_size(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock

    books = Mock()
    books.view.return_value = {"book_ms": 1000}
    books.evidence.return_value = {"book_ms": 1000}
    monkeypatch.setattr(q, "active_books", lambda assets: nullcontext(books))
    monkeypatch.setattr(q, "now_ms", lambda: 1001)
    client = Mock()
    monkeypatch.setattr(q.httpx, "Client", lambda **kwargs: nullcontext(client))
    monkeypatch.setattr(q.SpotRules, "from_info", lambda *_: "rules")
    identity = Mock()
    monkeypatch.setattr(q, "validate_identity", identity)
    matching = dict(
        notional="50", quantity=".025", dex_buy="49", dex_sell="48", cex_buy="50", cex_sell="49.8"
    )
    frame = dict(
        block=20,
        block_hash="hash",
        recorded_ms=1001,
        book_ms=1000,
        quotes=[matching | {"notional": "25", "quantity": ".0125"}, matching],
    )

    def observe(asset, book_source, rpc, rules, fixed, deadline, raw):
        identity.assert_called_once_with(rpc, asset, deadline)
        assert book_source is books and rules == "rules"
        raw["block"] = {"number": "0x14", "hash": "hash"}
        return frame

    monkeypatch.setattr(q, "observe", observe)
    result = q._collect("ETH")
    assert result["status"] == "ok" and result["quantity"] == ".025" and result["dex_buy"] == "49"
    assert result["book_ms"] == 1000 and result["block"] == 20
    identity.reset_mock()
    frame["quotes"] = frame["quotes"][:1]
    failed = q._collect("ETH")
    assert failed["status"] == "unavailable" and failed["reason"] == "SIZE_50_UNAVAILABLE"
    assert failed["quantity"] is None and failed["book_ms"] == 1000 and failed["block"] == 20
