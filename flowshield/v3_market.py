"""Read-only HashKey Global spot depth and block-pinned HSKSwap market capture."""

import argparse
import hashlib
import json
import os
import re
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from pathlib import Path

import httpx
from eth_abi.exceptions import DecodingError
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from .i18n import t
from .config import canonical
from .market import MarketError, Rpc, _levels, call_at, now_ms, unpack, walk

SCHEMA = "flowshield.market.v3"
SOURCE = "hashkey-global-ws+hsk-mainnet"
RPC_URL = "https://mainnet.hsk.xyz"
REST_URL = "https://api-glb.hashkey.com/api/v1/exchangeInfo"
WS_URL = "wss://stream-glb.hashkey.com/quote/ws/v1"
FACTORY = "0x972ca9d1662f5e029cd18327d29026532e84c742"
QUOTER = "0x603f70466fddbe3f238220b9a74fff419a2bbfdd"
ROUTER = "0x2c16f75b95cf1390c328ab70e2cee7f4b80bd8f3"
USDT = "0xf1b50ed67a9e2cc94ad3c477779e2d4cbfff9029"
FEE = 3000
BOOK_MAX_MS = 5000
BLOCK_MAX_MS = 15000
LADDER = (25, 50, 100)
ASSETS = {
    "ETH": (
        "0xefd4bc9afd210517803f293ababd701caeecdfd0",
        "0xb92b79ed6b370d5cfee2e14b1d0983c258304c16",
        18,
    ),
    "BTC": (
        "0x6119ca49a79f5825c8b345f8d7ac36b272565b14",
        "0xd9ea2ce468957ba49ccc38c4758ed6ecd561449a",
        8,
    ),
}


def validate_identity(rpc, asset, deadline):
    base, pool, decimals = ASSETS[asset]
    addresses = (FACTORY, QUOTER, ROUTER, pool, base, USDT)
    calls = [("eth_chainId", [])] + [("eth_getCode", [a, "latest"]) for a in addresses]
    calls += [call_at(pool, "latest", fn) for fn in ("token0()", "token1()", "fee()", "liquidity()")]
    calls += [call_at(a, "latest", "factory()") for a in (QUOTER, ROUTER)]
    calls += [
        call_at(
            FACTORY,
            "latest",
            "getPool(address,address,uint24)",
            ("address", "address", "uint24"),
            (base, USDT, FEE),
        ),
        call_at(base, "latest", "decimals()"),
        call_at(USDT, "latest", "decimals()"),
    ]
    values = rpc.batch(calls, deadline)
    if int(values[0], 16) != 177 or any(v in ("0x", "0x0") for v in values[1:7]):
        raise MarketError("CHAIN_OR_CODE_MISMATCH")
    (
        token0,
        token1,
        fee,
        liquidity,
        q_factory,
        r_factory,
        factory_pool,
        base_dp,
        quote_dp,
    ) = values[7:]

    def address(v):
        return unpack(v, "address")[0].lower()

    if (
        {address(token0), address(token1)} != {base, USDT}
        or int(fee, 16) != FEE
        or int(liquidity, 16) <= 0
        or address(q_factory) != FACTORY
        or address(r_factory) != FACTORY
        or address(factory_pool) != pool
        or (int(base_dp, 16), int(quote_dp, 16)) != (decimals, 6)
    ):
        raise MarketError("POOL_IDENTITY_MISMATCH")


def snapshot(data, received):
    if data["o"] != 0 or not re.fullmatch(r"\d+_\d+", data["v"]):
        raise MarketError("BOOK_INVALID_VERSION")
    bids, asks = _levels(data["b"], True), _levels(data["a"], False)
    if bids[0][0] >= asks[0][0]:
        raise MarketError("BOOK_CROSSED")
    stamp = int(data["t"])
    if not 0 <= received - stamp <= BOOK_MAX_MS:
        raise MarketError("BOOK_TIME_INVALID")
    return dict(
        sequence=data["v"],
        book_ms=stamp,
        received_ms=received,
        bids=data["b"],
        asks=data["a"],
    )


class Books:
    """Keep full snapshots. Global depth versions can skip numbers between independent snapshots."""

    def __init__(self, assets):
        self.assets = assets
        self.lock = threading.Lock()
        self.latest = {}
        self.rejected = {}
        self.pending = {a: deque(maxlen=1024) for a in assets}
        self.gap = {a: False for a in assets}
        self.problem = "WAITING_FOR_BOOK"
        self.stop = threading.Event()

    def accept(self, asset, book):
        with self.lock:
            old = self.latest.get(asset)
            if old:
                if book["sequence"] == old["sequence"]:
                    if (old["bids"], old["asks"]) != (book["bids"], book["asks"]):
                        raise MarketError("BOOK_VERSION_CONFLICT")
                    return
                current_version, current_feed = book["sequence"].split("_")
                old_version, old_feed = old["sequence"].split("_")
                if (
                    book["book_ms"] < old["book_ms"]
                    or current_feed != old_feed
                    or int(current_version) <= int(old_version)
                ):
                    raise MarketError("BOOK_VERSION_REGRESSION")
            self.rejected.pop(asset, None)
            self.latest[asset] = book
            q = self.pending[asset]
            if len(q) == q.maxlen:
                self.gap[asset] = True
            q.append(book)

    def receive(self, asset, data, received):
        try:
            book = snapshot(data, received)
        except MarketError as exc:
            if exc.code != "BOOK_TIME_INVALID":
                raise
            # A stale initial snapshot is common in quiet markets. Stay subscribed
            # so fresh pushes can arrive, including on independently healthy symbols.
            with self.lock:
                self.rejected[asset] = dict(book_ms=int(data["t"]), received_ms=received, sequence=data["v"])
            return
        self.accept(asset, book)

    def evidence(self, asset):
        with self.lock:
            book = self.rejected.get(asset) or self.latest.get(asset) or {}
            return {k: book[k] for k in ("book_ms", "received_ms", "sequence") if k in book}

    def view(self, asset):
        with self.lock:
            if asset in self.rejected:
                raise MarketError("BOOK_TIME_INVALID")
            if asset not in self.latest:
                raise MarketError(self.problem)
            return self.latest[asset]

    def drain(self, asset, through_ms=None):
        with self.lock:
            queue = self.pending[asset]
            history = []
            while queue and (through_ms is None or queue[0]["received_ms"] <= through_ms):
                history.append(queue.popleft())
            gap = self.gap[asset]
            self.gap[asset] = False
            return history, gap

    def run(self):
        while not self.stop.is_set():
            try:
                with connect(WS_URL, open_timeout=5, close_timeout=1, max_size=2**20) as ws:
                    for a in self.assets:
                        ws.send(
                            canonical(
                                dict(
                                    topic="depth",
                                    event="sub",
                                    symbol=a + "USDT",
                                    params=dict(binary=False, limit=200),
                                )
                            )
                        )
                    next_ping = time.monotonic() + 10
                    while not self.stop.is_set():
                        if time.monotonic() >= next_ping:
                            ws.send(canonical({"ping": now_ms()}))
                            next_ping = time.monotonic() + 10
                        try:
                            packet = json.loads(ws.recv(timeout=0.5))
                        except TimeoutError:
                            continue
                        received = now_ms()
                        if packet.get("topic") != "depth":
                            continue
                        symbol = packet["symbol"]
                        asset = symbol.removesuffix("USDT")
                        if asset not in self.assets or symbol != asset + "USDT":
                            raise MarketError("BOOK_SYMBOL_MISMATCH")
                        for data in packet["data"]:
                            if data["s"] != symbol:
                                raise MarketError("BOOK_SYMBOL_MISMATCH")
                            self.receive(asset, data, received)
            except (
                OSError,
                WebSocketException,
                ValueError,
                TypeError,
                KeyError,
                InvalidOperation,
                MarketError,
            ) as exc:
                with self.lock:
                    self.problem = exc.code if isinstance(exc, MarketError) else "WS_UNAVAILABLE"
                    self.latest.clear()
                    self.rejected.clear()
                    for asset in self.assets:
                        self.gap[asset] = True
                self.stop.wait(1)


@contextmanager
def active_books(assets):
    books = Books(assets)
    thread = threading.Thread(target=books.run, name="hashkey-depth", daemon=True)
    thread.start()
    try:
        yield books
    finally:
        books.stop.set()
        thread.join(timeout=7)


@dataclass
class SpotRules:
    step: Decimal
    minimum: Decimal
    maximum: Decimal
    min_amount: Decimal
    max_amount: Decimal

    @classmethod
    def from_info(cls, asset, info):
        row = next((s for s in info["symbols"] if s["symbol"] == asset + "USDT"), {})
        if (
            row.get("baseAsset"),
            row.get("quoteAsset"),
            row.get("status"),
            row.get("tradeStatus"),
        ) != (asset, "USDT", "TRADING", "TRADABLE"):
            raise MarketError("GLOBAL_MARKET_UNAVAILABLE")
        filters = {f["filterType"]: f for f in row["filters"]}
        lot, amt = filters["LOT_SIZE"], filters["TRADE_AMOUNT"]
        rules = cls(
            Decimal(lot["stepSize"]),
            max(Decimal(lot[k]) for k in ("minQty", "marketOrderMinQty")),
            min(Decimal(lot[k]) for k in ("maxQty", "marketOrderMaxQty")),
            max(
                Decimal(filters["MIN_NOTIONAL"]["minNotional"]),
                Decimal(amt["marketOrderMinAmount"]),
            ),
            Decimal(amt["marketOrderMaxAmount"]),
        )
        if any(not d.is_finite() or d <= 0 for d in vars(rules).values()):
            raise MarketError("GLOBAL_LIMIT_INVALID")
        return rules

    def quantities(self, asset, book):
        mid = (Decimal(book["asks"][0][0]) + Decimal(book["bids"][0][0])) / 2
        quantities = [
            (Decimal(n) / mid / self.step).to_integral_value(rounding=ROUND_DOWN) * self.step for n in LADDER
        ]
        return self.validate(asset, quantities)

    def validate(self, asset, quantities):
        if len(quantities) != len(LADDER):
            raise MarketError("QUANTITY_INVALID")
        for q in quantities:
            atomic = q.scaleb(ASSETS[asset][2])
            if not self.minimum <= q <= self.maximum or atomic != atomic.to_integral_value() or q % self.step:
                raise MarketError("QUANTITY_INVALID")
        return quantities


def observe(asset, books, rpc, rules, fixed, deadline, raw):
    base, pool, decimals = ASSETS[asset]
    book = books.view(asset)
    raw["book"] = book
    if not 0 <= now_ms() - book["book_ms"] <= BOOK_MAX_MS:
        raise MarketError("BOOK_STALE")
    if asset not in fixed:
        fixed[asset] = rules.quantities(asset, book)
    (block,) = rpc.batch([("eth_getBlockByNumber", ["latest", False])], deadline)
    tag = block["number"]
    raw["block"] = {k: block[k] for k in ("number", "timestamp", "hash")}
    calls = [call_at(pool, tag, "slot0()"), call_at(pool, tag, "liquidity()")]
    params = "(address,address,uint256,uint24,uint160)"
    for quantity in fixed[asset]:
        units = int(quantity.scaleb(decimals))
        for fn, token_in, token_out in (
            ("quoteExactOutputSingle", USDT, base),
            ("quoteExactInputSingle", base, USDT),
        ):
            calls.append(
                call_at(
                    QUOTER,
                    tag,
                    fn + "(" + params + ")",
                    (params,),
                    ((token_in, token_out, units, FEE, 0),),
                )
            )
    raw["quote_requested_ms"] = now_ms()
    slot, liquidity, *values = rpc.batch(calls, deadline)
    raw["quote_received_ms"] = now_ms()
    # The node can process batch requests in any order. Verify the hash after
    # every block-pinned quote result has returned.
    (check,) = rpc.batch([("eth_getBlockByNumber", [tag, False])], deadline)
    raw["block_verified_ms"] = now_ms()
    raw.update(
        pool=pool,
        quoter=QUOTER,
        slot0=slot,
        liquidity=liquidity,
        quote_results=values,
        base_quantities=[str(q) for q in fixed[asset]],
        checked_block_hash=check["hash"] if check else None,
    )
    book = books.view(asset)
    raw["book"] = book
    end = now_ms()
    block_ms = int(block["timestamp"], 16) * 1000
    if raw["checked_block_hash"] != block["hash"]:
        raise MarketError("BLOCK_REORG")
    if int(liquidity, 16) <= 0:
        raise MarketError("NO_LIQUIDITY")
    if not 0 <= end - block_ms <= BLOCK_MAX_MS:
        raise MarketError("BLOCK_TIME_INVALID")
    if not all(0 <= end - book[k] <= BOOK_MAX_MS for k in ("book_ms", "received_ms")):
        raise MarketError("BOOK_STALE")
    asks, bids = _levels(book["asks"], False), _levels(book["bids"], True)
    quotes = []
    for i, (n, q) in enumerate(zip(LADDER, fixed[asset], strict=True)):
        types = ("uint256", "uint160", "uint32", "uint256")
        d_buy, d_sell = [Decimal(unpack(v, *types)[0]).scaleb(-6) for v in values[2 * i : 2 * i + 2]]
        if min(d_buy, d_sell) <= 0:
            raise MarketError("QUOTE_INVALID")
        try:
            c_buy, c_sell = walk(asks, q), walk(bids, q)
        except MarketError as exc:
            raw.setdefault("size_rejections", {})[str(n)] = exc.code
            continue
        if min(c_buy, c_sell) < rules.min_amount or max(c_buy, c_sell) > rules.max_amount:
            raw.setdefault("size_rejections", {})[str(n)] = "GLOBAL_ORDER_LIMIT"
            continue
        quotes.append(
            dict(
                notional=str(n),
                quantity=str(q),
                dex_buy=str(d_buy),
                dex_sell=str(d_sell),
                cex_buy=str(c_buy),
                cex_sell=str(c_sell),
            )
        )
    if not quotes:
        raise MarketError("NO_EXECUTABLE_SIZE")
    fingerprint = hashlib.sha256(canonical([pool, slot, liquidity]).encode()).hexdigest()
    return dict(
        **book,
        block=int(tag, 16),
        block_hash=block["hash"],
        block_ms=block_ms,
        recorded_ms=end,
        fingerprint=fingerprint,
        quotes=quotes,
    )


def read_recording(path):
    path = Path(path)
    manifest = json.loads(Path(str(path) + ".manifest.json").read_text())
    with path.open("rb") as f:
        if manifest.get("schema") != SCHEMA:
            raise ValueError(t("recording.schema"))
        size = manifest.get("byte_count", os.fstat(f.fileno()).st_size)
        if not isinstance(size, int) or size < 0:
            raise ValueError(t("recording.invalidSize"))
        if manifest.get("complete", True) and os.fstat(f.fileno()).st_size != size:
            raise ValueError(t("recording.sizeMismatch"))
        digest = hashlib.sha256()
        remaining = size
        while remaining:
            chunk = f.read(min(remaining, 1 << 20))
            if not chunk:
                raise ValueError(t("recording.truncated"))
            digest.update(chunk)
            remaining -= len(chunk)
        if digest.hexdigest() != manifest.get("sha256"):
            raise ValueError(t("recording.checksum"))
        f.seek(0)
        while f.tell() < size:
            row = json.loads(f.readline(size - f.tell()))
            if row.get("schema") != SCHEMA or row.get("asset") not in ASSETS or row.get("source") != SOURCE:
                raise ValueError(t("recording.invalidRow"))
            yield row


def _checkpoint(path, manifest):
    # Publish the verified prefix only after the corresponding rows have reached the volume.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        temp_path = Path(f.name)
        try:
            f.write(canonical(manifest) + "\n")
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temp_path.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def capture(path, assets=("ETH", "BTC"), seconds=60, interval=5, on_frame=None, initial_quantities=None):
    """Create one immutable recording. The callback runs after its row is durable."""
    path = Path(path)
    assets = tuple(assets)
    if not assets or len(set(assets)) != len(assets) or not set(assets) <= ASSETS.keys():
        raise ValueError("Choose distinct ETH and/or BTC assets")
    if not 1 <= seconds <= 86400 or not 1 <= interval <= 300:
        raise ValueError("Invalid capture duration or interval")
    manifest_path = Path(str(path) + ".manifest.json")
    if manifest_path.exists():
        raise FileExistsError(manifest_path)
    path.parent.mkdir(exist_ok=True, parents=True)
    digest = hashlib.sha256()
    count = 0
    fixed = {asset: [Decimal(v) for v in sizes] for asset, sizes in (initial_quantities or {}).items()}
    with (
        httpx.Client(timeout=5, headers={"User-Agent": "FlowShield/0.3"}) as client,
        active_books(assets) as books,
    ):
        rpc = Rpc(RPC_URL, client)
        metadata = client.get(REST_URL).raise_for_status().json()
        rules = {a: SpotRules.from_info(a, metadata) for a in assets}
        for asset in assets:
            if asset in fixed:
                rules[asset].validate(asset, fixed[asset])
            validate_identity(rpc, asset, time.monotonic() + 30)
        start = now_ms()
        until = time.monotonic() + seconds
        manifest = dict(
            schema=SCHEMA,
            source=SOURCE,
            chain_id=177,
            started_ms=start,
            rows=0,
            sha256=digest.hexdigest(),
            byte_count=0,
            complete=False,
            book_max_age_ms=BOOK_MAX_MS,
            block_max_age_ms=BLOCK_MAX_MS,
            assets={
                a: dict(
                    pool=ASSETS[a][1],
                    base_token=ASSETS[a][0],
                    base_decimals=ASSETS[a][2],
                    limits=vars(rules[a]),
                )
                for a in assets
            },
        )
        with path.open("xb") as output:
            _checkpoint(manifest_path, manifest)
            while time.monotonic() < until:
                tick = time.monotonic()
                for asset in assets:
                    raw = {}
                    row = dict(schema=SCHEMA, asset=asset, source=SOURCE, error=None, raw=raw)
                    try:
                        row.update(observe(asset, books, rpc, rules[asset], fixed, until, raw))
                    except MarketError as exc:
                        if exc.code == "SESSION_DEADLINE":
                            break
                        row.update(books.evidence(asset), error=exc.code, recorded_ms=now_ms())
                        if "block" in raw:
                            block = raw["block"]
                            row.update(
                                block=int(block["number"], 16),
                                block_hash=block["hash"],
                                block_ms=int(block["timestamp"], 16) * 1000,
                            )
                    except (
                        ValueError,
                        KeyError,
                        TypeError,
                        InvalidOperation,
                        DecodingError,
                    ):
                        row.update(error="SOURCE_MALFORMED", recorded_ms=now_ms())
                    row["book_updates"], row["book_gap"] = books.drain(asset, through_ms=row["recorded_ms"])
                    line = (canonical(row) + "\n").encode()
                    output.write(line)
                    output.flush()
                    os.fsync(output.fileno())
                    digest.update(line)
                    count += 1
                    manifest.update(rows=count, byte_count=output.tell(), sha256=digest.hexdigest())
                    _checkpoint(manifest_path, manifest)
                    if on_frame:
                        on_frame(row)
                time.sleep(max(0, min(tick + interval, until) - time.monotonic()))
    manifest["complete"] = True
    _checkpoint(manifest_path, manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Record HashKey Global spot depth and HSKSwap quotes")
    parser.add_argument("path", type=Path)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--interval", type=int, default=5)
    parser.add_argument("--assets", choices=tuple(ASSETS), nargs="+", default=list(ASSETS))
    args = parser.parse_args()
    print(canonical(capture(args.path, args.assets, args.seconds, args.interval)))
