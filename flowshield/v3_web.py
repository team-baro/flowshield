"""English paper controls and evidence-backed answers for ETH/BTC sessions."""

import json
import re
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from .v3_engine import V3Engine, valid_settings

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


def summarize(snap, message):
    text = message.lower()
    settings = snap["settings"]
    if any(
        k in text
        for k in ("setting", "risk appetite", "frequency", "target assets", "cooldown")
    ):
        return (
            f"Settings v{snap['version']}: position cap {settings['max_notional']} USDT, "
            f"cooldown {settings['cooldown_seconds']} seconds, loss budget {settings['max_loss']} USDT. "
            f"Target assets: {', '.join(settings['assets']) or 'none'}."
        )
    assets = [a for a in ("ETH", "BTC") if re.search(rf"\b{a.lower()}\b", text)] or [
        "ETH",
        "BTC",
    ]
    selected = [
        a for a in snap["accounts"] if a["asset"] in assets and a["delay_seconds"] == 0
    ]
    if any(k in text for k in ("compare", "strateg", "performance")):
        return (
            "Zero-delay comparison on the same inputs (separate paper accounts):\n"
            + "\n".join(
                f"{a['asset']} {a['policy']}: {Decimal(a['settled_pnl']):+.4f} USDT settled, {a['completed']} completed."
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
            return "No matching decision appears in the recent ledger for these assets."
        e = choices[0]
        return (
            f"Event {e['id']} / {e['asset']} / {e['kind']}. {e['reason'].replace('_', ' ').lower()}."
            + (f" Plan {e['plan_id']}." if e["plan_id"] else "")
            + " Open the dashboard for the recorded observation and related decisions."
        )
    if any(
        k in text
        for k in ("position", "profit", "pnl", "p&l", "balance", "loss", "inventory")
    ):
        lines = [
            "AI ladder, zero added hedge delay. Each asset has its own paper account."
        ]
        for a in selected:
            if a["policy"] != "ai_ladder":
                continue
            b = a["balances"]
            lines.append(
                f"{a['asset']}: {Decimal(a['settled_pnl']):+.4f} USDT settled P&L, {a['completed']} completed pairs."
            )
            if b:
                lines.append(
                    f"DEX {Decimal(b['dex_base']):.8f} {a['asset']} / {Decimal(b['dex_quote']):.2f} USDT; "
                    f"CEX {Decimal(b['cex_base']):.8f} {a['asset']} / {Decimal(b['cex_quote']):.2f} USDT."
                )
            if a["open_plan"]:
                mark = a["open_mark_pnl"]
                lines.append(
                    f"Open P&L at the last observed book: {Decimal(mark):+.4f} USDT."
                    if mark is not None
                    else "Open P&L unavailable for the current book or fill status."
                )
                plan = next(
                    (p for p in snap["plans"] if p["id"] == a["open_plan"]), None
                )
                if plan:
                    lines.append(
                        f"Open plan {plan['id']}: {plan['state']}, residual {'unconfirmed' if plan.get('unknown_leg') else plan['residual'] + ' ' + a['asset']}."
                    )
        return "\n".join(lines)
    return "Ask about positions and P&L, a rejected signal, strategy comparisons or settings. Try: Set position size to 50 USDT."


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
                "assets": "target assets",
                "max_loss": "loss budget in USDT",
                "max_notional": "maximum position in USDT",
                "cooldown_seconds": "trade cooldown in seconds",
            }
            value = (", ".join(value) or "none") if isinstance(value, list) else value
            text = f"Set the {labels[label]} to {value}? The change applies to subsequent paper decisions."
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
                    (session, visitor, f"Settings v{version} confirmed."),
                )
            return {"text": f"Settings v{version} confirmed."}

    @router.post("/{session}/replay")
    def replay(session: Session):
        from .v3_runner import replay_run

        try:
            return replay_run(engine, session)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    return router
