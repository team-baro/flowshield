import re
from decimal import Decimal

from eth_abi.exceptions import DecodingError
from eth_utils import keccak
from pydantic import BaseModel, ConfigDict, Field

from flowshield.config import Config, canonical
from flowshield.market import Observation, call_data, now_ms
from flowshield.paper import edges

from .rpc import RpcError

ADDRESS = r"^0x[0-9a-fA-F]{40}$"
HASH = r"0x[0-9a-fA-F]{64}"


class ExecutionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    router: str = Field(pattern=ADDRESS)
    base: str = Field(pattern=ADDRESS)
    quote: str = Field(pattern=ADDRESS)
    quoter: str = Field(pattern=ADDRESS)
    treasury: str = Field(pattern=ADDRESS)
    fee: int = Field(gt=0, lt=1_000_000)
    quote_decimals: int = Field(ge=0, le=18)
    entry_quote_raw: int = Field(gt=0, lt=2**256)
    max_base_raw: int = Field(gt=0, lt=2**256)
    max_daily_loss_quote_raw: int = Field(gt=0, lt=2**256)
    entry_bps: int = Field(default=30, ge=0, le=10000)
    slippage_bps: int = Field(default=30, ge=0, le=100)
    stop_bps: int = Field(default=100, gt=0, le=1000)
    take_profit_bps: int = Field(default=100, gt=0, le=10000)
    max_hold_seconds: int = Field(default=300, ge=1, le=86400)
    expiry_seconds: int = Field(default=20, ge=1, le=60)
    confirmations: int = Field(default=2, ge=1, le=32)

    def matches(self, config: Config):
        return (self.router.lower(), self.base.lower(), self.quote.lower(), self.quoter.lower(),
                self.fee, self.quote_decimals) == (
                    config.router.lower(), config.base_token.lower(), config.quote_token.lower(),
                    config.quoter.lower(), config.pool_fee, config.quote_decimals)


class Executor:
    def __init__(self, store, transport, policy: ExecutionPolicy, config: Config):
        if not policy.matches(config) or transport.chain_id != config.chain_id:
            raise ValueError("Execution policy must use the configured chain and pair")
        if transport.allow_local_submit and transport.chain_id != 31337:
            raise ValueError("Submission requires Anvil chain ID 31337")
        if not re.fullmatch(ADDRESS, transport.contract) or not re.fullmatch(ADDRESS, transport.operator):
            raise ValueError("Invalid contract or operator address")
        self.store = store
        self.transport = transport
        self.policy = policy
        self.config = config
        self.scope = f"{transport.chain_id}/{transport.contract}"
        self.entry_candidate = None

    def _entry_signal(self, obs: Observation):
        values = [obs.dex_buy, obs.dex_sell, obs.cex_buy, obs.cex_sell]
        if any(not isinstance(value, Decimal) or not value.is_finite() or value <= 0 for value in values):
            return False
        return edges(obs, self.config.costs["base"])[0].eligible(self.policy.entry_bps)

    def _fresh(self, obs):
        age = now_ms() - obs.recorded_ms
        return (self.config.enabled and not obs.error and obs.block is not None and obs.book_id is not None
                and 0 <= age <= 5000
                and (self.transport.chain_id == 31337 or obs.raw.get("source") != "synthetic"))

    def _day_loss(self, status, stamp):
        cost = 0
        gross_loss = 0
        for row in status["orders"]:
            if row["state"] != "FILLED":
                continue
            result = row["result"]
            if row["order"]["buy_base"]:
                cost = row["order"]["amount_in"]
            elif result["timestamp"] // 86400 == stamp // 86400:
                gross_loss += max(0, cost - result["amount_out"])
        return gross_loss

    def _entry_order(self, status, current, previous, stamp):
        if not self._fresh(current) or not self._entry_signal(current):
            return None, "ENTRY_SIGNAL_MISSING"
        if (previous is None or previous.error or previous.block is None or previous.book_id is None
                or previous.quantity != current.quantity or not self._entry_signal(previous)
                or current.recorded_ms <= previous.recorded_ms
                or current.recorded_ms - previous.recorded_ms > 15000 or current.block <= previous.block
                or current.book_id <= previous.book_id):
            return None, "ENTRY_RECHECK_REQUIRED"
        spent = self._day_loss(status, stamp) + self.policy.entry_quote_raw
        if spent > self.policy.max_daily_loss_quote_raw:
            return None, "DAILY_LOSS_LIMIT"
        # Entry signal is measured at a specific q. Never increase the DEX quote amount beyond that sample.
        if Decimal(self.policy.entry_quote_raw).scaleb(-self.policy.quote_decimals) > current.dex_buy:
            return None, "ENTRY_SIZE_ABOVE_SAMPLE"
        return self.policy.entry_quote_raw, "ENTRY"

    def _order(self, status, observation_id, observation, previous, block):
        p = self.policy
        stamp = int(block["timestamp"], 16)
        if abs(now_ms() // 1000 - stamp) > 15:
            return None, "CHAIN_CLOCK_STALE"
        position = status["position"]
        buy = position is None
        if buy:
            if observation.block is not None and observation.block > int(block["number"], 16):
                return None, "OBSERVATION_BLOCK_AHEAD"
            amount, reason = self._entry_order(status, observation, previous, stamp)
            if amount is None:
                return None, reason
        else:
            amount, reason = position["base_raw"], "HOLD"
        block_tag = block["number"]
        out = self.transport.quote(p, buy, amount, block_tag)
        floor = out * (10000 - p.slippage_bps) // 10000
        if floor <= 0 or (buy and out > p.max_base_raw):
            return None, "OUTPUT_OUTSIDE_LIMIT"
        if not buy:
            basis = position["cost_quote_raw"]
            if out * 10000 <= basis * (10000 - p.stop_bps):
                reason = "STOP_LOSS"
            elif floor * 10000 >= basis * (10000 + p.take_profit_bps):
                reason = "TAKE_PROFIT"
            elif stamp - position["opened_at"] >= p.max_hold_seconds:
                reason = "TIME_EXIT"
            else:
                return None, reason
        identifier = keccak(text=canonical([self.scope, observation_id, buy]))
        deadline = stamp + p.expiry_seconds
        calldata = call_data("execute(bytes32,bool,uint256,uint256,uint256)",
                             ("bytes32", "bool", "uint256", "uint256", "uint256"),
                             (identifier, buy, amount, floor, deadline))
        return {"id": "0x" + identifier.hex(), "scope": self.scope, "observation": observation_id,
                "buy_base": buy, "reason": reason, "amount_in": amount, "quoted_out": out, "min_out": floor,
                "max_base_raw": p.max_base_raw, "deadline": deadline, "block": int(block_tag, 16),
                "block_hash": block["hash"], "calldata": calldata}, reason

    def cycle(self, observation_id: str, observation: Observation, *, previous: Observation | None = None):
        if not observation_id or len(observation_id) > 256:
            raise ValueError("Provide a unique observation reference")
        status = self.store.status()
        if status["scope"] not in (None, self.scope):
            raise ValueError("Choose an execution database for this contract")
        if status["pending"]:
            return self.reconcile()
        if any(row["observation"] == observation_id for row in status["orders"]):
            return {"state": "OBSERVATION_ALREADY_USED"}
        prior = previous if previous is not None else self.entry_candidate
        self.entry_candidate = observation if self._fresh(observation) else None
        try:
            self.transport.checked_chain()
            block = self.transport.block()
            order, reason = self._order(status, observation_id, observation, prior, block)
            if order is None:
                return {"state": reason}
            self.transport.validate(self.policy, block["number"])
            if self.transport.block(block["number"])["hash"] != order["block_hash"]:
                return {"state": "QUOTE_BLOCK_CHANGED", "order": order}
            simulated = self.transport.preflight(order)
            if now_ms() // 1000 >= order["deadline"] or (order["buy_base"] and not self._fresh(observation)):
                return {"state": "PREFLIGHT_EXPIRED", "order": order}
        except (RpcError, DecodingError) as exc:
            return {"state": "PREFLIGHT_REJECTED", "detail": str(exc)}
        if not self.transport.allow_local_submit:
            return {"state": "SIMULATED", "order": order, "simulated_out": simulated}
        if not self.store.reserve(order, status["revision"]):
            return {"state": "EXECUTION_STATE_CHANGED"}
        try:
            tx_hash = self.transport.submit(order)
            if not isinstance(tx_hash, str) or not re.fullmatch(HASH, tx_hash):
                raise RpcError("TRANSACTION_HASH_INVALID")
        except RpcError as exc:
            self.store.set_state(order["id"], "UNKNOWN", result={"detail": str(exc)})
            return {"state": "UNKNOWN", "order": order}
        tx_hash = tx_hash.lower()
        self.store.set_state(order["id"], "PENDING", tx_hash=tx_hash)
        return {"state": "PENDING", "order": order, "tx_hash": tx_hash}

    def reconcile(self, tx_hash: str | None = None):
        status = self.store.status()
        if status["scope"] not in (None, self.scope):
            raise ValueError("Choose an execution database for this contract")
        pending = status["pending"]
        if pending is None:
            return {"state": "NO_PENDING_EXECUTION", "position": status["position"]}
        order = pending["order"]
        try:
            self.transport.checked_chain()
            if tx_hash is not None:
                if not re.fullmatch(HASH, tx_hash):
                    raise ValueError("Invalid transaction hash")
                tx_hash = tx_hash.lower()
                if pending["tx_hash"] not in (None, tx_hash):
                    raise ValueError("A different transaction is already recorded")
                if not self.transport.matching_transaction(order, tx_hash):
                    return {"state": "TRANSACTION_NOT_FOUND", "order": order}
            else:
                tx_hash = pending["tx_hash"] or self.transport.recover_hash(order, "latest")
            if tx_hash is None:
                return {"state": "UNRESOLVED", "order": order}
            settled = self.transport.settlement(order, tx_hash, self.policy.confirmations)
            if settled is None:
                self.store.set_state(order["id"], "PENDING", tx_hash=tx_hash)
                return {"state": "PENDING", "order": order, "tx_hash": tx_hash}
            state, result = settled
            if state == "FILLED" and not order["buy_base"]:
                result["gross_pnl_quote_raw"] = result["amount_out"] - status["position"]["cost_quote_raw"]
            self.store.set_state(order["id"], state, tx_hash=tx_hash, result=result)
            return {"state": state, "order": order, "tx_hash": tx_hash, "result": result}
        except (RpcError, DecodingError) as exc:
            return {"state": "UNRESOLVED", "order": order, "detail": str(exc)}
