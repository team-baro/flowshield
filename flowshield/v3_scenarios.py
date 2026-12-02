"""Read-only size and frequency comparisons using the session's timestamped market evidence."""

import re
from datetime import datetime, timezone
from decimal import Decimal

from .i18n import t
from .market import now_ms
from .v3_engine import FEE, GAS, RESERVE, SLIP, quality
from .v3_market import SCHEMA, SOURCE


def _size_comparison(snap, asset, sizes):
    frame = snap.get("market", {}).get(asset)
    live = snap.get("source") == "live"
    clock = now_ms()
    if (snap.get("source") not in ("live", "recorded") or not frame or frame.get("schema") != SCHEMA
        or frame.get("source") != SOURCE or frame.get("book_gap") or quality(frame)
        or (live and (snap.get("status") != "RUNNING" or not 0 <= clock - frame["recorded_ms"] <= 5000
                      or not 0 <= clock - frame["book_ms"] <= 5000 or not 0 <= clock - frame["block_ms"] <= 15000))):
        return [t("run.scenario.unavailable", asset=asset)]
    quotes = {Decimal(q["notional"]): q for q in frame["quotes"]}
    stamp = datetime.fromtimestamp(frame["recorded_ms"] / 1000, tz=timezone.utc)
    source = t("run.scenario.live" if live else "run.scenario.recorded")
    lines = [t("run.scenario.frame", asset=asset, source=source, time=stamp.strftime("%Y-%m-%d %H:%M:%S UTC"),
               block=frame["block"], sequence=frame["sequence"])]
    for size in sizes:
        quote = quotes.get(size)
        if not quote:
            lines.append(t("run.scenario.missingSize", size=size))
            continue
        sell_value = Decimal(quote["cex_sell"]) * (1 - SLIP)
        buy_cost = Decimal(quote["cex_buy"]) * (1 + SLIP)
        dex_buy = sell_value * (1 - FEE) - Decimal(quote["dex_buy"]) * (1 + SLIP) - GAS - RESERVE
        dex_sell = Decimal(quote["dex_sell"]) * (1 - SLIP) - buy_cost * (1 + FEE) - GAS - RESERVE
        lines.append(t("run.scenario.quote", size=size, quantity=quote["quantity"], asset=asset,
                       buy=dex_buy, sell=dex_sell, sell_fee=sell_value * FEE, buy_fee=buy_cost * FEE))
    return lines


def scenario_answer(snap, text, assets):
    compare = re.search(r"\b(?:what if|what would|how would|compare|simulate|suppose|estimate|versus|vs\.?)\b", text)
    size = re.search(r"\b(?:sizes?|notionals?|usdt)\b", text)
    cooldown = re.search(r"\b(?:cooldowns?|frequenc(?:y|ies)|seconds?)\b", text)
    targets = re.search(r"\b(?:assets?|target|enable|disable|only|switch)\b", text)
    if not compare or not (size or cooldown or targets):
        return None
    settings = snap["settings"]
    lines = []
    if size:
        amounts = [Decimal(x) for x in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.]|\s*(?:s(?:ec(?:ond)?)?s?)\b)", text)]
        sizes = list(dict.fromkeys(amounts or (25, 50, 100)))
        if len(sizes) == 1 and sizes[0] != settings["max_notional"]:
            sizes.insert(0, settings["max_notional"])
        lines.append(t("run.scenario.model", cap=settings["max_notional"], fee=FEE * 100,
                       slip=SLIP * 100, gas=GAS, reserve=RESERVE))
        for asset in assets:
            lines.extend(_size_comparison(snap, asset, sizes))
    if cooldown:
        requested = re.search(r"(\d+)\s*(?:s|secs?|seconds?)\b", text)
        lines.append(t("run.scenario.cooldown", seconds=settings["cooldown_seconds"]))
        if requested:
            lines.append(t("run.scenario.wait", seconds=int(requested[1])))
    if targets and (not size or re.search(r"\b(?:target|enable|disable|only|switch)\b", text)):
        lines.append(t("run.scenario.assets", assets=", ".join(settings["assets"]) or t("common.none")))
    return "\n".join(lines)
