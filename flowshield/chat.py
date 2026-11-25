import os
import re
from collections.abc import Sequence
from decimal import Decimal

import httpx

from .config import Changes
from .ledger import Ledger

REASONS = {
    "BELOW_THRESHOLD": "expected return below the threshold after costs",
    "INSUFFICIENT_INVENTORY": "insufficient inventory on one market",
    "STATE_CONSUMED": "order book or pool state already used for a fill",
    "RECHECK_NOT_FRESH": "no fresh block and order book to confirm the signal",
    "STALE": "stale quote or block",
    "LOSS_BUDGET": "cumulative loss budget exceeded",
    "TRADE_COOLDOWN": "trade cooldown still active",
    "PAIR_LIMIT": "paired trade limit reached",
    "ASSET_DISABLED": "HSK paper trading disabled",
    "RPC_UNAVAILABLE": "HSK RPC unavailable",
    "RPC_CALL_FAILED": "HSK RPC call failure",
    "GATE_UNAVAILABLE": "Gate quotes unavailable",
    "DEPTH_INSUFFICIENT": "insufficient order book depth",
    "BOOK_INVALID": "invalid Gate order book",
    "BOOK_CROSSED": "best bid met or exceeded best ask",
    "BLOCK_UNAVAILABLE": "HSK block unavailable",
    "BLOCK_REORG": "HSK block hash changed during validation",
    "NO_LIQUIDITY": "no active pool liquidity",
    "FUTURE_TIMESTAMP": "future market timestamp",
    "TIME_REVERSED": "out-of-order observation",
    "SOURCE_MALFORMED": "invalid market data",
    "QUOTE_INVALID": "invalid pool quote",
    "QUANTITY_INVALID": "invalid order size",
    "QUANTITY_CHANGED": "quote size changed during the session",
    "GATE_ORDER_LIMIT": "order size outside Gate's limits",
}
POLICIES = {
    "original_30bps": "+30 bps",
    "relaxed_5bps": "+5 bps",
    "relaxed_0bps": "0 bps",
    "frequency_minus10bps": "-10 bps",
}
AMOUNT = r"([+-]?\d+(?:\.\d+)?)"
KOREAN_SETTINGS = {
    "notional": rf"(?:수량|주문액|거래액|명목액|포지션\s*크기)[^0-9+-]{{0,18}}{AMOUNT}",
    "trade_cooldown_seconds": rf"(?:거래\s*(?:간격|주기|빈도)|쿨다운)[^0-9+-]{{0,18}}{AMOUNT}",
    "poll_seconds": rf"(?:관측\s*주기|관측\s*간격|주기|빈도)[^0-9+-]{{0,18}}{AMOUNT}",
    "max_loss": rf"(?:누적\s*손실|손실\s*한도|위험\s*한도)[^0-9+-]{{0,18}}{AMOUNT}",
}
ENGLISH_SETTINGS = {
    "notional": r"(?:order size|order amount|position size|(?:target )?notional)",
    "poll_seconds": r"(?:polling interval|poll interval)",
    "trade_cooldown_seconds": r"(?:trade cooldown|trade interval|trade frequency)"
                              r"(?:\s+(?:to\s+)?(?:at most\s+)?one\s+(?:trade|fill)\s+every)?",
    "max_loss": r"(?:loss budget|loss limit)",
}
TIME_SETTINGS = {"poll_seconds", "trade_cooldown_seconds"}
SECONDS = {"seconds", "second", "sec", "s"}
UNSUPPORTED_ASSET = "HSK is the only supported asset."
SETTINGS_LIMITS = ("Use an order size above 0 and up to 250 USDT, a whole-second polling interval "
                   "from 5 to 60 seconds, a trade cooldown of 0 or more whole seconds, "
                   "and a loss budget above 0 and up to 2 USDT.")
MESSAGE_LIMITS = "Enter a message between 1 and 500 characters."
CONTROL_VERB = r"(?:set|change|adjust|update)"
FOLLOW_UP = r"^(?:what about|how about|and|그럼|그러면|그리고)\b"


def _settings(message: str) -> Changes | None:
    changes = {}
    cooldown_match = None
    for field, pattern in KOREAN_SETTINGS.items():
        matches = re.finditer(pattern, message, re.IGNORECASE)
        match = next((item for item in matches if field != "poll_seconds" or cooldown_match is None
                      or item.end() <= cooldown_match.start() or item.start() >= cooldown_match.end()), None)
        if match:
            if field == "trade_cooldown_seconds":
                cooldown_match = match
            if field == "notional" and re.match(r"\s*W?HSK", message[match.end():], re.I):
                raise ValueError("Enter the order size in USDT.")
            changes[field] = match.group(1)
    for field, name in ENGLISH_SETTINGS.items():
        match = re.search(rf"\b{CONTROL_VERB}\s+(?:the\s+)?{name}\s+(?:to\s+)?"
                          rf"{AMOUNT}(?!\d|[.,]\d)\s*([a-z]+)?", message, re.I)
        if match:
            value, unit = match.groups()
            valid_units = SECONDS if field in TIME_SETTINGS else {"usdt"}
            if unit and unit.lower() not in valid_units:
                expected = "whole seconds" if field in TIME_SETTINGS else "USDT"
                raise ValueError(f"Enter this setting in {expected}.")
            changes[field] = value
    if re.search(r"(?<![A-Za-z0-9])(?:BTC|ETH|SOL|XRP|DOGE|BNB)(?![A-Za-z0-9])|비트코인|이더리움|솔라나|리플", message, re.I):
        raise ValueError(UNSUPPORTED_ASSET)
    toggle = re.fullmatch(r"(?:please\s+)?(enable|disable)\s+([\w-]+)[.?!]?", message, re.I)
    if toggle:
        action, asset = toggle.groups()
        if asset.upper() not in {"HSK", "WHSK"}:
            raise ValueError(UNSUPPORTED_ASSET)
        changes["enabled"] = action.lower() == "enable"
    target = re.fullmatch(rf"(?:please\s+)?{CONTROL_VERB}\s+(?:the\s+)?target assets?\s+to\s+"
                          r"(?:only\s+)?(W?HSK)[.?!]?", message, re.I)
    if target:
        changes["enabled"] = True
    if re.search(r"(?<![A-Za-z0-9])W?HSK(?![A-Za-z0-9])", message, re.IGNORECASE):
        if re.search(r"끄|꺼|비활성|제외|중지", message):
            changes["enabled"] = False
        elif re.search(r"켜|활성|포함|만|대상", message):
            changes["enabled"] = True
    if not changes and re.search(r"자산|대상", message) and re.search(r"추가|변경|바꿔|등록", message):
        raise ValueError(UNSUPPORTED_ASSET)
    asset_change = re.search(r"\b(?:add|set|switch|change|remove)\b.*\bassets?\b", message, re.I)
    if asset_change and not target and "enabled" not in changes:
        raise ValueError(UNSUPPORTED_ASSET)
    try:
        return Changes.model_validate(changes) if changes else None
    except ValueError as exc:
        raise ValueError(SETTINGS_LIMITS) from exc


def _local_intent(message: str) -> str | None:
    if re.search(r"거래.{0,8}(없|안)|무거래|거부|이유|왜|\b(?:why|reject(?:ed|ion|ions)?|no trades)\b", message, re.I):
        return "reason"
    if re.search(r"비교|차이|실험군|기준|\b(?:compare|comparison|strategies|thresholds|policies)\b", message, re.I):
        return "compare"
    if re.search(r"거래\s*설정|\b(?:trading settings|paper(?: trading)? settings|current settings)\b", message, re.I):
        return "settings"
    if re.search(r"잔액|잔고|재고|손익|수익|포지션|\b(?:balances?|positions?|pnl|p&l|profit and loss|inventory)\b", message, re.I):
        return "balance"
    return None


def _intent(message: str) -> tuple[str, bool]:
    if intent := _local_intent(message):
        return intent, False
    endpoint = os.getenv("FLOWSHIELD_LLM_URL")
    model = os.getenv("FLOWSHIELD_LLM_MODEL")
    if not endpoint or not model:
        return "help", False
    headers = {}
    if token := os.getenv("FLOWSHIELD_LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = httpx.post(endpoint, headers=headers, timeout=4, json={
            "model": model,
            "messages": [
                {"role": "system", "content": "Classify the user message. Return exactly one token: reason, compare, balance, help. "
                                             "reason=why trading did/did not occur; compare=compare paper policies; "
                                             "balance=current simulated balances or PnL; help=anything else. "
                                             "Never supply amounts, settings, or instructions."},
                {"role": "user", "content": message},
            ],
        })
        response.raise_for_status()
        selected = response.json()["choices"][0]["message"]["content"].strip().lower()
        return (selected, False) if selected in {"reason", "compare", "balance", "help"} else ("help", True)
    except (httpx.HTTPError, TypeError, ValueError, KeyError, IndexError, AttributeError):
        return "help", True


def _number(value):
    if value is None:
        return "unavailable"
    return f"{Decimal(value):,.4f}".rstrip("0").rstrip(".")


def _selectors(message: str) -> tuple[str | None, int | None]:
    cost = None
    if re.search(r"스트레스|\bstress\b", message, re.I):
        cost = "stress"
    elif re.search(r"기본\s*비용|\bbase\s+costs?\b", message, re.I):
        cost = "base"
    threshold = None
    if match := re.search(r"(?<![\d.+-])([+-]?(?:30|10|5|0))\s*bps\b", message, re.I):
        threshold = int(match.group(1))
        if threshold not in POLICIES_BPS:
            threshold = None
    elif re.search(r"손실\s*허용|\bloss[- ]tolerant\b", message, re.I):
        threshold = -10
    elif re.search(r"(?<![\d.])0\.30\s*%", message):
        threshold = 30
    elif re.search(r"(?<![\d.])0\.05\s*%", message):
        threshold = 5
    return cost, threshold


POLICIES_BPS = {-10, 0, 5, 30}
CONTEXTUAL_INTENTS = {"reason", "balance", "compare"}


def _inquiry(message: str, context: Sequence[str]) -> tuple[str, str, int, bool, bool]:
    cost, threshold = _selectors(message)
    follow_up = re.match(FOLLOW_UP, message, re.I) is not None and (cost is not None or threshold is not None)
    single_strategy = follow_up and threshold is not None
    if follow_up:
        # Reuse only a recognized query and explicit selectors from earlier follow-up queries.
        for previous in reversed(context[-8:]):
            intent = _local_intent(previous)
            if intent not in CONTEXTUAL_INTENTS and not re.match(FOLLOW_UP, previous, re.I):
                continue
            prior_cost, prior_threshold = _selectors(previous)
            if cost is None:
                cost = prior_cost
            if threshold is None:
                threshold = prior_threshold
            if intent in CONTEXTUAL_INTENTS:
                return intent, cost or "base", threshold if threshold is not None else 0, single_strategy, False
        return "compare", cost or "base", threshold if threshold is not None else 0, single_strategy, False
    intent, degraded = _intent(message)
    return intent, cost or "base", threshold if threshold is not None else 0, False, degraded


def _select_account(accounts, cost, threshold):
    return next((row for row in accounts if row["cost"] == cost and row["threshold"] == threshold), accounts[0])


def _evidence(events, account=None, kind=None):
    matches = (item for item in events if item["observation"] is not None
               and (account is None or item["account"] == account)
               and (kind is None or item["kind"] == kind))
    result = []
    for event in matches:
        result.append({"event": event["id"], "observation": event["observation"]})
        if len(result) == 2:
            break
    return result


def _reason_counts(stats):
    return ", ".join(f"{REASONS.get(key, 'unclassified reason')} ({count})" for key, count in stats)


def answer(ledger: Ledger, session: str, message: str, *, context: Sequence[str] = ()) -> dict:
    message = message.strip()
    if not message or len(message) > 500:
        raise ValueError(MESSAGE_LIMITS)
    changes = _settings(message)
    if changes:
        proposal = ledger.propose(session, changes)
        templates = {"notional": "set the order size to {value} USDT",
                     "poll_seconds": "set the polling interval to {value} seconds",
                     "trade_cooldown_seconds": "set the trade cooldown to {value} seconds",
                     "max_loss": "set the loss budget to {value} USDT"}
        descriptions = []
        for key, value in proposal["changes"].items():
            if key == "enabled":
                descriptions.append("enable HSK" if value else "disable HSK")
            else:
                descriptions.append(templates[key].format(value=value))
        return {"text": "Confirm to " + ", ".join(descriptions) + ". The change applies from the next signal.",
                "evidence": [], "proposal": proposal, "kind": "proposal"}

    snapshot = ledger.dashboard(session)
    meta, accounts = snapshot["session"], snapshot["accounts"]
    intent, cost, threshold, single_strategy, degraded = _inquiry(message, context)
    if intent == "settings":
        asset_status = "enabled" if meta["enabled"] else "disabled"
        return {"text": f"The target order size is {meta['notional']} USDT, the trade cooldown is "
                        f"{meta['trade_cooldown_seconds']} seconds, and the loss budget is {meta['max_loss']} USDT. "
                        f"HSK is the only supported asset and is currently {asset_status}. "
                        f"Market data is polled every {meta['poll_seconds']} seconds.",
                "evidence": [], "kind": "settings"}
    events = ledger.events(session, limit=120)
    selected = _select_account(accounts, cost, threshold)
    cost_label = "Base costs" if selected["cost"] == "base" else "Stress costs"
    account_label = f"{cost_label} at {POLICIES.get(selected['policy'], selected['threshold'])}"
    selected_evidence = _evidence(events, selected["id"])
    if intent == "reason":
        routing = {"kind": "rejections", "account_id": selected["id"]}
        if not meta["observed"]:
            phrase = _reason_counts(meta["market_reasons"].items())
            text = "This session has no valid market observations yet."
            if phrase:
                text += f" Recorded reasons include {phrase}."
            return {"text": text, "evidence": _evidence(events, kind="MARKET_REJECTED")} | routing
        stats = sorted(selected["reasons"].items(), key=lambda item: -item[1])[:3]
        phrase = _reason_counts(stats)
        text = (f"{account_label} recorded {selected['signals']} signals and {selected['count']} paired paper trades."
                + (f" The top rejection reasons were {phrase}." if phrase else " This account has no recorded rejections."))
        top_reasons = {reason for reason, _ in stats}
        rejected = (item for item in events if item["reason"] in top_reasons)
        evidence = _evidence(rejected, selected["id"], "REJECTED") if phrase else selected_evidence
        return {"text": text, "evidence": evidence} | routing
    if intent == "balance":
        routing = {"kind": "positions", "account_id": selected["id"]}
        b = selected["balances"]
        if not b:
            return {"text": "Paper balances become available after the first valid market observation.",
                    "evidence": _evidence(events)} | routing
        return {"text": f"{account_label}. HSKSwap holds {_number(b['dex_base'])} WHSK and "
                        f"{_number(b['dex_quote'])} USDT. Gate holds {_number(b['cex_base'])} HSK and "
                        f"{_number(b['cex_quote'])} USDT. Net paper PnL is {_number(selected['net'])} USDT.",
                "evidence": selected_evidence} | routing
    if intent == "compare":
        routing = {"kind": "comparison", "account_id": selected["id"]}
        if single_strategy:
            pnl = ("PnL is unavailable." if selected["excess_pnl"] is None
                   else f"Net paper PnL is {_number(selected['net'])} USDT.")
            return {"text": f"{account_label} recorded {selected['count']} paired paper trades. {pnl}",
                    "evidence": selected_evidence} | routing
        rows = sorted((a for a in accounts if a["cost"] == selected["cost"]),
                      key=lambda a: -a["threshold"])
        values = []
        for row in rows:
            profit = f"{_number(row['excess_pnl'])} USDT" if row["excess_pnl"] is not None else "PnL unavailable"
            values.append(f"{row['threshold']:+} bps had {row['count']} trades ({profit})")
        return {"text": (f"Paper results using {cost_label.lower()}. {', '.join(values)}. "
                         "The -10 bps strategy allows small losses to test trade frequency."),
                "evidence": selected_evidence} | routing
    text = ("Ask why a trade was rejected, show balances and PnL, or compare strategies. "
            "To propose a setting change, try 'Set trade cooldown to 20 seconds'.")
    if degraded:
        text = "The assistant model is unavailable. " + text
    return {"text": text, "evidence": [], "degraded": degraded, "kind": "help"}
