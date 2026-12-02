"""English paper controls and evidence-backed answers for ETH/BTC sessions."""

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from .i18n import t, trade_label
from .v3_engine import V3Engine, valid_settings
from .v3_scenarios import scenario_answer
from .v3_notifications import notification_routes

Session = Annotated[str, Path(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")]


Visitor = Annotated[
    str, Header(alias="X-FlowShield-Visitor", pattern=r"^[a-f0-9]{32}$")
]


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=500)


class Confirmation(BaseModel):
    proposal: str = Field(pattern=r"^[a-f0-9]{32}$")


def settings_request(text, settings):
    patterns = [
        (
            r"(?:set |change )?(?:the )?(?:position size|order size|max notional)(?: to)? (\d+)\s*(?:usdt)?",
            "max_notional",
            int,
        ),
        (
            r"(?:set |change )?(?:the )?(?:trade cooldown|cooldown|trade frequency)(?: to)? (\d+)\s*(?:seconds?|s)?",
            "cooldown_seconds",
            int,
        ),
        (
            r"(?:set |change )?(?:the )?(?:risk budget|loss budget|max loss|risk appetite)(?: to)? (\d+(?:\.\d+)?)\s*(?:usdt)?",
            "max_loss",
            str,
        ),
    ]
    for pattern, key, convert in patterns:
        if match := re.fullmatch(pattern, text):
            return {key: convert(match[1])}
    if match := re.fullmatch(
        r"(?:target|trade|set target assets? to) (eth|btc|eth and btc|btc and eth|both assets)(?: only)?",
        text,
    ):
        return {
            "assets": [match[1].upper()]
            if match[1] in ("eth", "btc")
            else ["BTC", "ETH"]
        }
    if match := re.fullmatch(r"(enable|disable) (eth|btc)", text):
        assets = set(settings["assets"])
        if match[1] == "enable":
            assets.add(match[2].upper())
        else:
            assets.discard(match[2].upper())
        return {"assets": sorted(assets)}
    return None


def funded_inventory(publication, assets):
    if "positions" not in publication:
        return [t("run.funded.positions")]
    entries = [item for item in publication["positions"] if item["asset"] in assets]
    if not entries:
        return [t("run.funded.noInventory", assets=", ".join(assets))]
    lines = []
    for item in entries:
        time = datetime.fromtimestamp(item["observed_ms"] // 1000, timezone.utc)
        lines.append(t("run.funded.inventory", asset=item["asset"], time=time.strftime("%Y-%m-%d %H:%M:%S"),
                       dex_base=item["dex_spendable_base"], dex_quote=item["dex_spendable_usdt"],
                       cex_base=item["cex_available_base"], cex_quote=item["cex_available_usdt"],
                       count=len(item["open_intents"]), contract=item["contract"]))
        for intent in item["open_intents"]:
            residual = intent["residual_base"]
            exposure = t("run.funded.unknownResidual") if residual is None else t(
                "run.funded.residual", quantity=residual, asset=item["asset"])
            lines.append(t("run.funded.intent", state=trade_label(intent["state"]), exposure=exposure))
    lines.append(t("run.funded.sharedBalances"))
    return lines


def funded_answer(assets, asks_for_positions):
    from .v3_funded_evidence import EvidenceUnavailable, read_public_results

    lines = []
    try:
        publication = read_public_results()
    except EvidenceUnavailable:
        return "\n".join([*lines, t("run.funded.unavailable")])
    if publication["status"] == "unpublished":
        if asks_for_positions:
            lines.append(t("run.funded.positions"))
        return "\n".join([*lines, t("run.funded.unpublished")])
    try:
        as_of = datetime.fromtimestamp(publication["as_of_ms"] // 1000, timezone.utc)
        if asks_for_positions:
            lines.extend(funded_inventory(publication, assets))
    except (OverflowError, OSError, ValueError):
        return "\n".join([*lines, t("run.funded.unavailable")])
    lines.append(t("run.funded.published", time=as_of.strftime("%Y-%m-%d %H:%M:%S")))
    trades = [trade for trade in publication["trades"] if trade["asset"] in assets]
    if not trades:
        return "\n".join([*lines, t("run.funded.empty", assets=", ".join(assets))])
    lines.append(t(
        "run.funded.total", count=len(trades), assets=", ".join(assets),
        before=sum(Decimal(item["quote_cash_pnl"]) for item in trades),
        after=sum(Decimal(item["pnl_after_gas_bound"]) for item in trades),
    ))
    latest = max(trades, key=lambda trade: trade["settled_ms"])
    lines.append(t(
        "run.funded.latest", quantity=latest["quantity"], asset=latest["asset"],
        fills=latest["cex_fills"], tx=latest["transaction_hash"],
    ))
    return "\n".join(lines)


def summarize(snap, message):
    text = message.lower()
    assets = [a for a in ("ETH", "BTC") if re.search(rf"\b{a.lower()}\b", text)] or [
        "ETH",
        "BTC",
    ]
    execution_query = re.search(
        r"\b(?:trades?|fills?|orders?|executions?|results?|receipts?|positions?|balances?|inventory|"
        r"performance|profits?|loss(?:es)?|pnl)\b|p&l", text
    )
    explicit_funding = re.search(r"\b(?:funded|mainnet|real money|real-money)\b", text)
    live_results = re.search(r"\b(?:live|actual|real) (?:trading |trade |execution )?(?:trades?|fills?|"
                             r"orders?|executions?|results?|receipts?|positions?|balances?|profits?|pnl|p&l)\b", text)
    if execution_query and (explicit_funding or live_results):
        asks_for_positions = re.search(r"\b(?:positions?|balances?|inventory)\b", text) is not None
        return funded_answer(assets, asks_for_positions)
    scenario = scenario_answer(snap, text, assets)
    if scenario is not None:
        return scenario
    settings = snap["settings"]
    if any(
        k in text
        for k in ("setting", "risk appetite", "frequency", "target assets", "cooldown")
    ):
        return t(
            "run.settings",
            version=snap["version"],
            cap=settings["max_notional"],
            cooldown=settings["cooldown_seconds"],
            loss=settings["max_loss"],
            assets=", ".join(settings["assets"]) or t("common.none"),
        )
    selected = [
        a for a in snap["accounts"] if a["asset"] in assets and a["delay_seconds"] == 0
    ]
    if any(k in text for k in ("compare", "strateg", "performance")):
        return (
            t("run.comparison.intro")
            + "\n".join(
                t(
                    "run.comparison.account",
                    asset=a["asset"],
                    policy=trade_label(a["policy"]),
                    pnl=Decimal(a["settled_pnl"]),
                    completed=a["completed"],
                )
                for a in selected
            )
        )
    if any(
        k in text
        for k in (
            "reject",
            "decision",
            "why",
            "signal",
            "opportun",
            "stop",
            "hedge",
            "fault",
            "evidence",
        )
    ):
        events = [e for e in snap["events"] if e["asset"] in assets]
        preferred = (
            ("WAIT", "REJECTED")
            if "reject" in text
            else ("STOP_LOSS", "PAUSED_UNRESOLVED")
            if "stop" in text
            else ()
        )
        choices = [e for e in events if e["kind"] in preferred] if preferred else events
        if not choices:
            return t("run.decision.noMatch")
        e = choices[0]
        return (
            t(
                "run.decision.event",
                id=e["id"],
                asset=e["asset"],
                kind=trade_label(e["kind"]),
                reason=trade_label(e["reason"]),
            )
            + (t("run.decision.plan", plan=e["plan_id"]) if e["plan_id"] else "")
            + t("run.decision.openDashboard")
        )
    if any(
        k in text
        for k in ("position", "profit", "pnl", "p&l", "balance", "loss", "inventory")
    ):
        lines = [t("run.positions.intro")]
        for a in selected:
            if a["policy"] != "ai_ladder":
                continue
            b = a["balances"]
            lines.append(
                t(
                    "run.positions.account",
                    asset=a["asset"],
                    pnl=Decimal(a["settled_pnl"]),
                    completed=a["completed"],
                )
            )
            if b:
                lines.append(
                    t(
                        "run.positions.balances",
                        dex_base=Decimal(b["dex_base"]),
                        asset=a["asset"],
                        dex_quote=Decimal(b["dex_quote"]),
                        cex_base=Decimal(b["cex_base"]),
                        cex_quote=Decimal(b["cex_quote"]),
                    )
                )
            if a["open_plan"]:
                mark = a["open_mark_pnl"]
                lines.append(
                    t("run.positions.openPnl", mark=Decimal(mark))
                    if mark is not None
                    else t("run.positions.unavailable")
                )
                plan = next(
                    (p for p in snap["plans"] if p["id"] == a["open_plan"]), None
                )
                if plan:
                    residual = (
                        t("run.positions.unconfirmed")
                        if plan.get("unknown_leg")
                        else plan["residual"] + " " + a["asset"]
                    )
                    lines.append(
                        t(
                            "run.positions.openPlan",
                            plan=plan["id"],
                            state=trade_label(plan["state"]),
                            residual=residual,
                        )
                    )
        return "\n".join(lines)
    return t("run.help")


def router_for(path):
    engine = V3Engine(path)
    with engine.connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS v3_dialogue (
            id INTEGER PRIMARY KEY, session TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
            visitor TEXT NOT NULL, proposal TEXT UNIQUE, version INTEGER, changes TEXT, applied INTEGER
        );
        CREATE INDEX IF NOT EXISTS v3_dialogue_history ON v3_dialogue(session,visitor,id);
        """)
    router = APIRouter(prefix="/api/v3/sessions")
    router.include_router(notification_routes(engine))

    @router.get("")
    def sessions():
        return {"items": engine.sessions()}

    @router.get("/{session}")
    def detail(session: Session):
        return engine.snapshot(session)

    @router.get("/{session}/plans/{plan_id}")
    def plan_details(
        session: Session, plan_id: Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]
    ):
        with engine.connection() as db:
            db.execute("BEGIN")
            row = db.execute(
                "SELECT data FROM v3_plans WHERE session=? AND id=?", (session, plan_id)
            ).fetchone()
            if not row:
                raise KeyError(plan_id)
            events = db.execute(
                "SELECT id,asset,plan_id,kind,reason,at_ms,details FROM v3_events WHERE session=? AND plan_id=? ORDER BY id",
                (session, plan_id),
            )
            return {
                "plan": json.loads(row[0]),
                "events": [
                    dict(e) | {"details": json.loads(e["details"])} for e in events
                ],
            }

    @router.get("/{session}/results")
    def results(session: Session):
        with engine.connection() as db:
            db.execute("BEGIN")
            info = engine.row(db, session)
            accounts = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM v3_accounts WHERE session=? ORDER BY id",
                    (session,),
                )
            ]
            counts = {
                r["account"]: dict(r)
                for r in db.execute(
                    """SELECT json_extract(details,'$.account') AS account,
                SUM(CASE WHEN kind='CANDIDATE' THEN 1 ELSE 0 END) AS selected_plans,
                SUM(CASE WHEN json_array_length(details,'$.eligible')>0 THEN 1 ELSE 0 END) AS eligible_observations
                FROM v3_events WHERE session=? AND kind IN ('CANDIDATE','WAIT') GROUP BY account""",
                    (session,),
                )
            }
            first, last = db.execute(
                "SELECT MIN(at_ms),MAX(at_ms) FROM v3_events WHERE session=?",
                (session,),
            ).fetchone()
            return {
                "schema": "flowshield.results.v3",
                **info,
                "first_event_ms": first,
                "last_event_ms": last,
                "accounts": [
                    a
                    | {
                        k: counts.get(a["id"], {}).get(k, 0)
                        for k in ("selected_plans", "eligible_observations")
                    }
                    for a in accounts
                ],
            }

    @router.get("/{session}/chat")
    def history(session: Session, visitor: Visitor):
        with engine.connection() as db:
            engine.row(db, session)
            messages = []
            for row in db.execute(
                "SELECT * FROM v3_dialogue WHERE session=? AND visitor=? ORDER BY id DESC LIMIT 100",
                (session, visitor),
            ):
                turn = {"role": row["role"], "text": row["text"]}
                if row["proposal"] and not row["applied"]:
                    turn["proposal"] = {
                        "id": row["proposal"],
                        "changes": json.loads(row["changes"]),
                        "version": row["version"],
                    }
                messages.append(turn)
            return {"messages": messages[::-1]}

    @router.post("/{session}/chat")
    def chat(session: Session, body: Question, visitor: Visitor):
        snap = engine.snapshot(session)
        changes = settings_request(
            body.message.lower().strip().rstrip(".!?"), snap["settings"]
        )
        proposal = None
        if changes is not None:
            try:
                valid_settings(snap["settings"], changes)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            proposal = {
                "id": uuid4().hex,
                "version": snap["version"],
                "changes": changes,
            }
            label, value = next(iter(changes.items()))
            labels = {
                "assets": t("run.setting.assets"),
                "max_loss": t("run.setting.loss"),
                "max_notional": t("run.setting.cap"),
                "cooldown_seconds": t("run.setting.cooldown"),
            }
            value = (", ".join(value) or t("common.none")) if isinstance(value, list) else value
            text = t("run.proposal", label=labels[label], value=value)
        else:
            text = summarize(snap, body.message)
        with engine.connection() as db:
            db.execute(
                "INSERT INTO v3_dialogue(session,visitor,role,text) VALUES(?,?,'user',?)",
                (session, visitor, body.message),
            )
            db.execute(
                "INSERT INTO v3_dialogue(session,visitor,role,text,proposal,version,changes) VALUES(?,?,'assistant',?,?,?,?)",
                (
                    session,
                    visitor,
                    text,
                    proposal["id"] if proposal else None,
                    snap["version"],
                    json.dumps(changes),
                ),
            )
        return {"text": text, **({"proposal": proposal} if proposal else {})}

    @router.post("/{session}/confirm")
    def confirm(session: Session, body: Confirmation, visitor: Visitor):
        with engine.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM v3_dialogue WHERE session=? AND proposal=? AND visitor=?",
                (session, body.proposal, visitor),
            ).fetchone()
            if not row:
                raise KeyError(body.proposal)
            version = row["version"] + 1
            if not row["applied"]:
                try:
                    engine.configure_in(
                        db, session, json.loads(row["changes"]), row["version"]
                    )
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from exc
                db.execute(
                    "UPDATE v3_dialogue SET applied=? WHERE id=?", (version, row["id"])
                )
                db.execute(
                    "INSERT INTO v3_dialogue(session,visitor,role,text) VALUES(?,?,'assistant',?)",
                    (session, visitor, t("run.confirmed", version=version)),
                )
            return {"text": t("run.confirmed", version=version)}

    @router.post("/{session}/replay")
    def replay(session: Session):
        from .v3_runner import replay_run

        try:
            return replay_run(engine, session)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    return router
