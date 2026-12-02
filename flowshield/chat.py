import os
import re
from collections.abc import Sequence
from decimal import Decimal

import httpx

from .i18n import t
from .config import Changes
from .ledger import Ledger

REASONS = {
    "BELOW_THRESHOLD": t("legacy.reason.BELOW_THRESHOLD"),
    "INSUFFICIENT_INVENTORY": t("legacy.reason.INSUFFICIENT_INVENTORY"),
    "STATE_CONSUMED": t("legacy.reason.STATE_CONSUMED"),
    "RECHECK_NOT_FRESH": t("legacy.reason.RECHECK_NOT_FRESH"),
    "STALE": t("legacy.reason.STALE"),
    "LOSS_BUDGET": t("legacy.reason.LOSS_BUDGET"),
    "TRADE_COOLDOWN": t("legacy.reason.TRADE_COOLDOWN"),
    "PAIR_LIMIT": t("legacy.reason.PAIR_LIMIT"),
    "ASSET_DISABLED": t("legacy.reason.ASSET_DISABLED"),
    "RPC_UNAVAILABLE": t("legacy.reason.RPC_UNAVAILABLE"),
    "RPC_CALL_FAILED": t("legacy.reason.RPC_CALL_FAILED"),
    "GATE_UNAVAILABLE": t("legacy.reason.GATE_UNAVAILABLE"),
    "DEPTH_INSUFFICIENT": t("legacy.reason.DEPTH_INSUFFICIENT"),
    "BOOK_INVALID": t("legacy.reason.BOOK_INVALID"),
    "BOOK_CROSSED": t("legacy.reason.BOOK_CROSSED"),
    "BLOCK_UNAVAILABLE": t("legacy.reason.BLOCK_UNAVAILABLE"),
    "BLOCK_REORG": t("legacy.reason.BLOCK_REORG"),
    "NO_LIQUIDITY": t("legacy.reason.NO_LIQUIDITY"),
    "FUTURE_TIMESTAMP": t("legacy.reason.FUTURE_TIMESTAMP"),
    "TIME_REVERSED": t("legacy.reason.TIME_REVERSED"),
    "SOURCE_MALFORMED": t("legacy.reason.SOURCE_MALFORMED"),
    "QUOTE_INVALID": t("legacy.reason.QUOTE_INVALID"),
    "QUANTITY_INVALID": t("legacy.reason.QUANTITY_INVALID"),
    "QUANTITY_CHANGED": t("legacy.reason.QUANTITY_CHANGED"),
    "GATE_ORDER_LIMIT": t("legacy.reason.GATE_ORDER_LIMIT"),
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
UNSUPPORTED_ASSET = t("legacy.validation.asset")
SETTINGS_LIMITS = t("legacy.validation.limits")
MESSAGE_LIMITS = t("legacy.validation.message")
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
                raise ValueError(t("legacy.validation.usdt"))
            changes[field] = match.group(1)
    for field, name in ENGLISH_SETTINGS.items():
        match = re.search(rf"\b{CONTROL_VERB}\s+(?:the\s+)?{name}\s+(?:to\s+)?"
                          rf"{AMOUNT}(?!\d|[.,]\d)\s*([a-z]+)?", message, re.I)
        if match:
            value, unit = match.groups()
            valid_units = SECONDS if field in TIME_SETTINGS else {"usdt"}
            if unit and unit.lower() not in valid_units:
                expected = t("legacy.validation.seconds") if field in TIME_SETTINGS else "USDT"
                raise ValueError(t("legacy.validation.unit", unit=expected))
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
        return t("legacy.unavailable")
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
    return ", ".join(t("legacy.reason.count", reason=REASONS.get(key, t("legacy.reason.other")), count=count) for key, count in stats)


def answer(ledger: Ledger, session: str, message: str, *, context: Sequence[str] = ()) -> dict:
    message = message.strip()
    if not message or len(message) > 500:
        raise ValueError(MESSAGE_LIMITS)
    changes = _settings(message)
    if changes:
        proposal = ledger.propose(session, changes)
        templates = {"notional": "legacy.proposal.size",
                     "poll_seconds": "legacy.proposal.poll",
                     "trade_cooldown_seconds": "legacy.proposal.cooldown",
                     "max_loss": "legacy.proposal.loss"}
        descriptions = []
        for key, value in proposal["changes"].items():
            if key == "enabled":
                descriptions.append(t("legacy.proposal.enable") if value else t("legacy.proposal.disable"))
            else:
                descriptions.append(t(templates[key], value=value))
        return {"text": t("legacy.proposal.confirm", changes=", ".join(descriptions)),
                "evidence": [], "proposal": proposal, "kind": "proposal"}

    snapshot = ledger.dashboard(session)
    meta, accounts = snapshot["session"], snapshot["accounts"]
    intent, cost, threshold, single_strategy, degraded = _inquiry(message, context)
    if intent == "settings":
        asset_status = t("legacy.enabled") if meta["enabled"] else t("legacy.disabled")
        text = t(
            "legacy.settings",
            size=meta["notional"],
            cooldown=meta["trade_cooldown_seconds"],
            loss=meta["max_loss"],
            status=asset_status,
            poll=meta["poll_seconds"],
        )
        return {"text": text, "evidence": [], "kind": "settings"}
    events = ledger.events(session, limit=120)
    selected = _select_account(accounts, cost, threshold)
    cost_label = t("legacy.cost.base") if selected["cost"] == "base" else t("legacy.cost.stress")
    account_label = t(
        "legacy.account",
        cost=cost_label,
        threshold=POLICIES.get(selected["policy"], selected["threshold"]),
    )
    selected_evidence = _evidence(events, selected["id"])
    if intent == "reason":
        routing = {"kind": "rejections", "account_id": selected["id"]}
        if not meta["observed"]:
            phrase = _reason_counts(meta["market_reasons"].items())
            text = t("legacy.market.empty")
            if phrase:
                text += t("legacy.rejection.recorded", reasons=phrase)
            return {"text": text, "evidence": _evidence(events, kind="MARKET_REJECTED")} | routing
        stats = sorted(selected["reasons"].items(), key=lambda item: -item[1])[:3]
        phrase = _reason_counts(stats)
        text = t(
            "legacy.rejection.count",
            account=account_label,
            signals=selected["signals"],
            count=selected["count"],
        )
        text += t("legacy.rejection.top", reasons=phrase) if phrase else t("legacy.rejection.none")
        top_reasons = {reason for reason, _ in stats}
        rejected = (item for item in events if item["reason"] in top_reasons)
        evidence = _evidence(rejected, selected["id"], "REJECTED") if phrase else selected_evidence
        return {"text": text, "evidence": evidence} | routing
    if intent == "balance":
        routing = {"kind": "positions", "account_id": selected["id"]}
        b = selected["balances"]
        if not b:
            return {"text": t("legacy.balances.unavailable"),
                    "evidence": _evidence(events)} | routing
        text = t(
            "legacy.balances",
            account=account_label,
            dex_base=_number(b["dex_base"]),
            dex_quote=_number(b["dex_quote"]),
            cex_base=_number(b["cex_base"]),
            cex_quote=_number(b["cex_quote"]),
            pnl=_number(selected["net"]),
        )
        return {"text": text, "evidence": selected_evidence} | routing
    if intent == "compare":
        routing = {"kind": "comparison", "account_id": selected["id"]}
        if single_strategy:
            pnl = (t("legacy.pnl.unavailable") if selected["excess_pnl"] is None
                   else t("legacy.pnl.net", pnl=_number(selected["net"])))
            return {"text": t("legacy.comparison.account", account=account_label, count=selected["count"], pnl=pnl),
                    "evidence": selected_evidence} | routing
        rows = sorted((a for a in accounts if a["cost"] == selected["cost"]),
                      key=lambda a: -a["threshold"])
        values = []
        for row in rows:
            profit = t("legacy.pnl.usdt", amount=_number(row["excess_pnl"])) if row["excess_pnl"] is not None else t("legacy.pnl.shortUnavailable")
            values.append(t("legacy.comparison.row", threshold=row["threshold"], count=row["count"], profit=profit))
        return {"text": t("legacy.comparison", cost=cost_label.lower(), results=", ".join(values)),
                "evidence": selected_evidence} | routing
    text = t("legacy.help")
    if degraded:
        text = t("legacy.modelUnavailable") + text
    return {"text": text, "evidence": [], "degraded": degraded, "kind": "help"}
