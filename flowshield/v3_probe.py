"""Bounded, read-only ETH/BTC venue quote for the public dashboard."""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError

import httpx

from .market import MarketError, Rpc, now_ms
from .v3_market import (
    ASSETS,
    BOOK_MAX_MS,
    REST_URL,
    RPC_URL,
    SpotRules,
    active_books,
    observe,
    validate_identity,
)

CACHE_SECONDS = 30
COLLECT_SECONDS = 8
REQUEST_SECONDS = 8.5
LOG = logging.getLogger(__name__)


def _unavailable(asset, reason, **evidence):
    return {
        "status": "unavailable",
        "asset": asset,
        "checked_ms": now_ms(),
        "block": None,
        "block_hash": None,
        "book_ms": None,
        "quantity": None,
        "dex_buy": None,
        "dex_sell": None,
        "cex_buy": None,
        "cex_sell": None,
        "reason": reason,
        **evidence,
    }


def _collect(asset):
    deadline = time.monotonic() + COLLECT_SECONDS
    raw = {}
    with (
        active_books((asset,)) as books,
        httpx.Client(timeout=3.0, headers={"User-Agent": "FlowShield/0.3"}) as client,
    ):
        try:
            rules = SpotRules.from_info(asset, client.get(REST_URL).raise_for_status().json())
            rpc = Rpc(RPC_URL, client)
            validate_identity(rpc, asset, deadline)
            # Wait for a fresh snapshot while leaving enough time for the block, Quoter and hash recheck.
            while True:
                try:
                    book = books.view(asset)
                    if not 0 <= now_ms() - book["book_ms"] <= BOOK_MAX_MS:
                        raise MarketError("BOOK_STALE")
                    break
                except MarketError:
                    if time.monotonic() + 3.5 >= deadline:
                        raise
                time.sleep(0.1)
            frame = observe(asset, books, rpc, rules, {}, deadline, raw)
            quote = next((q for q in frame["quotes"] if str(q["notional"]) == "50"), None)
            if quote is None:
                raise MarketError(raw.get("size_rejections", {}).get("50", "SIZE_50_UNAVAILABLE"))
            return {
                "status": "ok",
                "asset": asset,
                "checked_ms": frame["recorded_ms"],
                "block": frame["block"],
                "block_hash": frame["block_hash"],
                "book_ms": frame["book_ms"],
                "reason": None,
                **{k: quote[k] for k in ("quantity", "dex_buy", "dex_sell", "cex_buy", "cex_sell")},
            }
        except (
            MarketError,
            httpx.HTTPError,
            ValueError,
            ArithmeticError,
            KeyError,
            TypeError,
            IndexError,
        ) as exc:
            reason = exc.code if isinstance(exc, MarketError) else "SOURCE_UNAVAILABLE"
            block = raw.get("block") or {}
            evidence = books.evidence(asset)
            return _unavailable(
                asset,
                reason,
                block=int(block["number"], 16) if block.get("number") else None,
                block_hash=block.get("hash"),
                book_ms=evidence.get("book_ms"),
            )


class QuoteProbe:
    def __init__(self, collect):
        self.collect = collect
        self.cache = {}
        self.lock = threading.Lock()
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="quote-probe")
        self.busy = False

    def _run(self, asset):
        try:
            result = self.collect(asset)
        except Exception:
            LOG.exception("Unable to complete the %s market probe", asset)
            result = _unavailable(asset, "SOURCE_UNAVAILABLE")
        with self.lock:
            self.cache[asset] = (time.monotonic() + CACHE_SECONDS, result)
            self.busy = False
        return result

    def get(self, asset):
        if not isinstance(asset, str) or asset not in ASSETS:
            raise ValueError("Choose ETH or BTC.")
        with self.lock:
            cached = self.cache.get(asset)
            if cached and cached[0] > time.monotonic():
                return cached[1].copy()
            if self.busy:
                return _unavailable(asset, "PROBE_IN_PROGRESS")
            self.busy = True
            job = self.worker.submit(self._run, asset)
        try:
            return job.result(timeout=REQUEST_SECONDS).copy()
        except TimeoutError:
            return _unavailable(asset, "PROBE_IN_PROGRESS")


_quotes = QuoteProbe(_collect)


def probe(symbol):
    return _quotes.get(symbol)
