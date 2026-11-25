from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from .config import Cost
from .market import Observation

D = Decimal


@dataclass(frozen=True)
class Edge:
    direction: str
    buy: Decimal
    sell: Decimal
    fee: Decimal
    gas: Decimal
    reserve: Decimal
    raw_buy: Decimal
    raw_sell: Decimal

    @property
    def net(self) -> Decimal:
        return self.sell - self.buy - self.gas - self.reserve

    @property
    def bps(self) -> Decimal:
        return self.net / self.buy * 10000

    @property
    def volume(self) -> Decimal:
        return self.raw_buy + self.raw_sell

    def eligible(self, threshold_bps: int) -> bool:
        return self.net * 10000 >= self.buy * threshold_bps


def edges(obs: Observation, cost: Cost) -> tuple[Edge, Edge]:
    cb = obs.cex_buy * (1 + cost.cex_slippage)
    cs = obs.cex_sell * (1 - cost.cex_slippage)
    db = obs.dex_buy * (1 + cost.dex_slippage)
    ds = obs.dex_sell * (1 - cost.dex_slippage)
    return (
        Edge("DEX_BUY", db, cs * (1 - cost.cex_fee), cs * cost.cex_fee, cost.gas,
             cost.reserve, obs.dex_buy, obs.cex_sell),
        Edge("CEX_BUY", cb * (1 + cost.cex_fee), ds, cb * cost.cex_fee, cost.gas,
             cost.reserve, obs.cex_buy, obs.dex_sell),
    )


def new_balance(capital: Decimal, midpoint: Decimal, precision: int) -> dict:
    half = capital / 2
    base = (half / 2 / midpoint).quantize(D(1).scaleb(-precision), ROUND_DOWN)
    quote = half - base * midpoint
    return {"dex_base": base, "dex_quote": quote, "cex_base": base, "cex_quote": quote}


def next_balance(balance: dict, q: Decimal, edge: Edge) -> dict:
    direction = 1 if edge.direction == "DEX_BUY" else -1
    return {
        "dex_base": balance["dex_base"] + direction * q,
        "cex_base": balance["cex_base"] - direction * q,
        "dex_quote": balance["dex_quote"] + (-edge.buy if direction > 0 else edge.sell) - edge.gas - edge.reserve,
        "cex_quote": balance["cex_quote"] + (edge.sell if direction > 0 else -edge.buy),
    }
