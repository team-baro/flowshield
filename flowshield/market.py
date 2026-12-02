import time
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation, localcontext
from email.utils import parsedate_to_datetime

import httpx
from eth_abi import decode, encode
from eth_abi.exceptions import DecodingError
from eth_utils import keccak

from .config import Config, canonical


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class MarketError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass
class Observation:
    recorded_ms: int
    block: int | None = None
    block_hash: str | None = None
    fingerprint: str | None = None
    book_id: int | None = None
    quantity: Decimal | None = None
    quantity_raw: int | None = None
    midpoint: Decimal | None = None
    dex_buy: Decimal | None = None
    dex_sell: Decimal | None = None
    cex_buy: Decimal | None = None
    cex_sell: Decimal | None = None
    error: str | None = None
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict) -> "Observation":
        data = data.copy()
        for name in ("quantity", "midpoint", "dex_buy", "dex_sell", "cex_buy", "cex_sell"):
            if data.get(name) is not None:
                data[name] = Decimal(data[name])
        return cls(**data)


def timing_error(raw: dict, recorded_ms: int, *, historical: bool = False) -> str | None:
    try:
        generated = int(raw["book"]["current"])
        updated = int(raw["book"]["update"])
        gate_received = int(raw["gate_received_ms"])
        dex_received = int(raw["dex_received_ms"])
        block = int(raw["block"]["timestamp"], 16) * 1000
    except (KeyError, TypeError, ValueError, OverflowError):
        return "MISSING_SOURCE_TIMESTAMPS" if historical else "SOURCE_MALFORMED"
    stamps = (generated, updated, gate_received, dex_received)
    if any(stamp > recorded_ms for stamp in (*stamps, block)) or updated > generated:
        return "FUTURE_TIMESTAMP"
    if any(recorded_ms - stamp > 5000 for stamp in stamps) or recorded_ms - block > 15000:
        return "STALE"
    if historical and abs(gate_received - dex_received) > 3000:
        return "CROSS_VENUE_SKEW"
    if historical and max(abs(block - generated), abs(block - updated)) > 5000:
        return "BLOCK_TO_SOURCE_SKEW"
    return None


def historical_quality(obs: Observation) -> Observation:
    if obs.error:
        return obs
    error = timing_error(obs.raw, obs.recorded_ms, historical=True)
    return replace(obs, error=error) if error else obs


def call_data(signature: str, types=(), args=()) -> str:
    return "0x" + (keccak(text=signature)[:4] + encode(types, args)).hex()


def call_at(target: str, block: str, signature: str, types=(), args=()) -> tuple:
    return "eth_call", [{"to": target, "data": call_data(signature, types, args)}, block]


def unpack(data: str, *types):
    return decode(types, bytes.fromhex(data.removeprefix("0x")))


def retry_after_seconds(header: str | None) -> float:
    if header is None:
        return 5
    try:
        return max(0, int(header))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 5


class Rpc:
    def __init__(self, url: str, client: httpx.Client):
        self.url = url
        self.client = client
        self.next_at = 0.0

    def batch(self, calls, deadline: float):
        if not 1 <= len(calls) <= 20:
            raise ValueError("RPC batch size must be between 1 and 20")
        body = [{"jsonrpc": "2.0", "id": i, "method": method, "params": params}
                for i, (method, params) in enumerate(calls)]
        backoffs = iter((5, 15, 30))
        while True:
            delay = max(0, self.next_at - time.monotonic())
            if time.monotonic() + delay >= deadline:
                raise MarketError("SESSION_DEADLINE")
            time.sleep(delay)
            try:
                response = self.client.post(self.url, json=body,
                                            timeout=min(5, max(0.01, deadline - time.monotonic())))
            except httpx.TransportError as exc:
                backoff = next(backoffs, None)
                if backoff is None:
                    raise MarketError("RPC_UNAVAILABLE") from exc
                self.next_at = time.monotonic() + backoff
                continue
            self.next_at = time.monotonic() + 1
            if response.status_code == 429:
                self.next_at = time.monotonic() + max(1, retry_after_seconds(response.headers.get("Retry-After")))
                continue
            if response.is_error:
                raise MarketError("RPC_UNAVAILABLE")
            items = {item["id"]: item for item in response.json()}
            if set(items) != set(range(len(calls))) or any("result" not in item for item in items.values()):
                raise MarketError("RPC_CALL_FAILED")
            return [items[i]["result"] for i in range(len(calls))]


def _levels(raw, descending: bool):
    levels = [(Decimal(price), Decimal(size)) for price, size in raw]
    if not levels or any(not p.is_finite() or not q.is_finite() or p <= 0 or q <= 0 for p, q in levels):
        raise MarketError("BOOK_INVALID")
    prices = [level[0] for level in levels]
    if prices != sorted(set(prices), reverse=descending):
        raise MarketError("BOOK_INVALID")
    return levels


def walk(levels, quantity: Decimal) -> Decimal:
    remaining = quantity
    value = Decimal(0)
    for price, available in levels:
        size = min(remaining, available)
        value += size * price
        remaining -= size
        if remaining == 0:
            return value
    raise MarketError("DEPTH_INSUFFICIENT")


class Market:
    def __init__(self, config: Config, client: httpx.Client):
        self.config = config
        self.client = client
        self.rpc = Rpc(config.rpc, client)
        self.precision: int | None = None
        self.metadata: dict = {}

    def gate(self, path: str, deadline: float, **params):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MarketError("SESSION_DEADLINE")
        try:
            response = self.client.get(self.config.gate_api + path, params=params, timeout=min(5, remaining))
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            raise MarketError("GATE_UNAVAILABLE") from exc

    def validate(self, deadline: float) -> dict:
        c = self.config
        addresses = (c.factory, c.quoter, c.pool, c.router, c.base_token, c.quote_token)
        block = "latest"
        values = self.rpc.batch(
            [("eth_chainId", [])] + [("eth_getCode", [a, block]) for a in addresses] + [
                call_at(c.pool, block, "token0()"),
                call_at(c.pool, block, "token1()"),
                call_at(c.pool, block, "fee()"),
                call_at(c.pool, block, "liquidity()"),
                call_at(c.quoter, block, "factory()"),
                call_at(c.router, block, "factory()"),
                call_at(c.factory, block, "getPool(address,address,uint24)",
                        ("address", "address", "uint24"), (c.base_token, c.quote_token, c.pool_fee)),
                call_at(c.base_token, block, "decimals()"),
                call_at(c.quote_token, block, "decimals()"),
            ], deadline)
        chain, *rest = values
        code = rest[:len(addresses)]
        token0, token1, fee, liquidity, quoter_factory, router_factory, pool, base_dp, quote_dp = rest[len(addresses):]
        if int(chain, 16) != c.chain_id or any(value == "0x" for value in code):
            raise MarketError("CHAIN_OR_CODE_MISMATCH")
        tokens = {unpack(value, "address")[0] for value in (token0, token1)}
        if (tokens != {c.base_token.lower(), c.quote_token.lower()}
                or int(fee, 16) != c.pool_fee or int(liquidity, 16) <= 0
                or unpack(pool, "address")[0] != c.pool.lower()
                or any(unpack(value, "address")[0] != c.factory.lower()
                       for value in (quoter_factory, router_factory))
                or (int(base_dp, 16), int(quote_dp, 16)) != (c.base_decimals, c.quote_decimals)):
            raise MarketError("POOL_IDENTITY_MISMATCH")
        metadata = self.gate("/spot/currency_pairs/" + c.pair, deadline)
        if (metadata.get("base"), metadata.get("quote"), metadata.get("trade_status")) != ("HSK", "USDT", "tradable"):
            raise MarketError("GATE_PAIR_MISMATCH")
        amount_dp = metadata.get("amount_precision")
        if type(amount_dp) is not int or not 0 <= amount_dp <= 30:
            raise MarketError("GATE_PRECISION_INVALID")
        if any(not _positive_decimal(metadata.get(name)) for name in ("min_base_amount", "min_quote_amount")):
            raise MarketError("GATE_ORDER_LIMIT_INVALID")
        currency = self.gate("/spot/currencies/HSK", deadline)
        chains = {entry["name"]: entry.get("addr", "").lower() for entry in currency["chains"]}
        if (currency.get("currency") != "HSK" or currency.get("chain") != "HSK"
                or currency.get("delisted") or currency.get("trade_disabled")
                or chains.get("HSK") != "" or chains.get("ETH") != c.cex_asset_ethereum.lower()):
            raise MarketError("GATE_ASSET_MISMATCH")
        self.precision = min(c.base_decimals, amount_dp)
        self.metadata = metadata
        return {
            "chain_id": c.chain_id, "factory": c.factory, "quoter": c.quoter, "router": c.router,
            "pool": c.pool, "tokens": sorted(tokens), "fee": c.pool_fee, "liquidity": str(int(liquidity, 16)),
            "quantity_precision": self.precision, "gate": metadata, "gate_asset": currency, "checked_ms": now_ms(),
        }

    def _limits(self, quantity, buy, sell):
        checks = (
            ("min_base_amount", quantity, False), ("max_base_amount", quantity, True),
            ("min_quote_amount", min(buy, sell), False), ("max_quote_amount", max(buy, sell), True),
            ("market_order_max_stock", quantity, True), ("market_order_max_money", buy, True),
        )
        for key, amount, is_maximum in checks:
            limit = self.metadata.get(key)
            if limit not in (None, ""):
                bound = Decimal(limit)
                if (is_maximum and amount > bound) or (not is_maximum and amount < bound):
                    raise MarketError("GATE_ORDER_LIMIT")

    def read(self, config: Config, fixed_quantity: Decimal | None, deadline: float) -> Observation:
        if self.precision is None:
            raise RuntimeError("Validate market identity before collecting")
        raw: dict = {}
        with localcontext() as context:
            context.prec = 60
            try:
                return self._read(config, fixed_quantity, deadline, raw)
            except MarketError as exc:
                return Observation(now_ms(), error=exc.code, raw=raw)
            except (ValueError, KeyError, TypeError, OverflowError, InvalidOperation, DecodingError):
                return Observation(now_ms(), error="SOURCE_MALFORMED", raw=raw)

    def _read(self, c: Config, fixed_quantity, deadline, raw):
        block, = self.rpc.batch([("eth_getBlockByNumber", ["latest", False])], deadline)
        if not block:
            raise MarketError("BLOCK_UNAVAILABLE")
        raw["block"] = {field: block[field] for field in ("number", "hash", "timestamp")}
        raw["gate_request_ms"] = now_ms()
        raw["gate_request_monotonic_ns"] = time.monotonic_ns()
        book = self.gate("/spot/order_book", deadline, currency_pair=c.pair, limit=50, interval=0, with_id="true")
        raw["gate_received_ms"] = now_ms()
        raw["gate_received_monotonic_ns"] = time.monotonic_ns()
        raw["book"] = book
        bids, asks = _levels(book["bids"], True), _levels(book["asks"], False)
        if bids[0][0] >= asks[0][0]:
            raise MarketError("BOOK_CROSSED")
        book_id = int(book["id"])
        if book_id < 0:
            raise MarketError("BOOK_INVALID")
        midpoint = (bids[0][0] + asks[0][0]) / 2
        step = Decimal(1).scaleb(-self.precision)
        q = fixed_quantity if fixed_quantity is not None else (c.notional / midpoint).quantize(step, ROUND_DOWN)
        if q <= 0 or q != q.quantize(step, ROUND_DOWN):
            raise MarketError("QUANTITY_INVALID")
        raw_q = int(q.scaleb(c.base_decimals))
        buy, sell = walk(asks, q), walk(bids, q)
        self._limits(q, buy, sell)
        block_tag = block["number"]
        sell_args = (c.base_token, c.quote_token, raw_q, c.pool_fee, 0)
        buy_args = (c.quote_token, c.base_token, raw_q, c.pool_fee, 0)
        tuple_type = "(address,address,uint256,uint24,uint160)"
        raw["dex_request_ms"] = now_ms()
        raw["dex_request_monotonic_ns"] = time.monotonic_ns()
        dex_buy, dex_sell, slot, liquidity = self.rpc.batch([
            call_at(c.quoter, block_tag, "quoteExactOutputSingle" + "(" + tuple_type + ")", (tuple_type,), (buy_args,)),
            call_at(c.quoter, block_tag, "quoteExactInputSingle" + "(" + tuple_type + ")", (tuple_type,), (sell_args,)),
            call_at(c.pool, block_tag, "slot0()"),
            call_at(c.pool, block_tag, "liquidity()"),
        ], deadline)
        raw["dex_received_ms"] = now_ms()
        raw["dex_received_monotonic_ns"] = time.monotonic_ns()
        raw.update(dex_buy=dex_buy, dex_sell=dex_sell, slot0=slot, liquidity=liquidity)
        checked_block, = self.rpc.batch([("eth_getBlockByNumber", [block_tag, False])], deadline)
        end = now_ms()
        raw["block_check_received_ms"] = end
        raw["checked_block_hash"] = checked_block["hash"] if checked_block else None
        if not checked_block or checked_block["hash"] != block["hash"]:
            raise MarketError("BLOCK_REORG")
        if int(liquidity, 16) <= 0:
            raise MarketError("NO_LIQUIDITY")
        issue = timing_error(raw, end)
        if issue:
            raise MarketError(issue)
        amount_out_types = ("uint256", "uint160", "uint32", "uint256")
        dex_cost = Decimal(unpack(dex_buy, *amount_out_types)[0]).scaleb(-c.quote_decimals)
        dex_proceeds = Decimal(unpack(dex_sell, *amount_out_types)[0]).scaleb(-c.quote_decimals)
        if min(dex_cost, dex_proceeds) <= 0:
            raise MarketError("QUOTE_INVALID")
        fingerprint = keccak(text=canonical([slot, liquidity])).hex()
        return Observation(end, int(block_tag, 16), block["hash"], fingerprint, book_id, q, raw_q,
                           midpoint, dex_cost, dex_proceeds, buy, sell, raw=raw)


def _positive_decimal(value) -> bool:
    try:
        parsed = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return False
    return parsed.is_finite() and parsed > 0
