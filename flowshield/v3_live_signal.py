"""Read one current live-feed PAPER decision into the private runner."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .v3_live_venues import VenueError
from .v3_market import SCHEMA, SOURCE


def read_signal(path, session, asset, now, plan_id=None):
    # Explicit local operator path. A public HTTP request can never supply a funded intent.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        run = db.execute("SELECT * FROM v3_sessions WHERE id=?", (session,)).fetchone()
        if not run or (run["mode"], run["source"], run["status"]) != ("PAPER", "live", "RUNNING"):
            raise VenueError("A_RUNNING_LIVE_FEED_PAPER_SESSION_IS_REQUIRED")
        account_id = asset + "/ai_ladder/0"
        account = json.loads(
            db.execute(
                "SELECT data FROM v3_accounts WHERE session=? AND id=?", (session, account_id)
            ).fetchone()[0]
        )
        if account["paused"] or not account["open_plan"] or (plan_id and plan_id != account["open_plan"]):
            return None
        row = db.execute(
            "SELECT data FROM v3_plans WHERE session=? AND id=?", (session, plan_id or account["open_plan"])
        ).fetchone()
        latest = db.execute(
            "SELECT frame FROM v3_market WHERE session=? AND asset=?", (session, asset)
        ).fetchone()
        if not (row and latest):
            return None
        plan, frame, cfg = json.loads(row[0]), json.loads(latest[0]), json.loads(run["settings"])
        if (
            frame.get("error")
            or frame["source"] != SOURCE
            or frame["schema"] != SCHEMA
            or frame["asset"] != asset
            or not 0 <= now - frame["recorded_ms"] <= 15000
            or plan["version"] != run["version"]
            or plan["account"] != account_id
            or plan["state"] not in {"RECHECK", "DEX_PENDING", "CEX_HEDGE_PENDING"}
            or asset not in cfg["assets"]
            or plan.get("stop_loss")
            or not 0 <= now - plan["selected_ms"] <= 15000
        ):
            return None
        decision = plan["selection"]
        if (
            not decision.get("model")
            or decision.get("reason") not in {"MODEL_DECISION", "LEARNED_SELECTION"}
            or decision.get("id") != plan["candidate_id"]
            or plan["candidate_id"] not in plan["eligible"]
            or plan["direction"] not in {"DEX_BUY", "DEX_SELL"}
        ):
            return None
        n = int(plan["candidate_id"].split("-")[-1])
        if (
            n not in (25, 50, 100)
            or n > cfg["max_notional"]
            or plan["candidate_id"] != f"{asset}-{plan['direction']}-{n}"
        ):
            return None
        return dict(
            session=session,
            max_loss_usdt=cfg["max_loss"],
            cooldown_seconds=cfg["cooldown_seconds"],
            paper_plan=plan["id"],
            candidate_id=plan["candidate_id"],
            model=decision["model"],
            selected_ms=plan["selected_ms"],
            observed=plan["observed"],
            direction=plan["direction"],
            notional=n,
            quantity=plan["quantity"],
            version=run["version"],
        )
