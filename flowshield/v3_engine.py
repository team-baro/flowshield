"""Durable, DEX-first paper execution for live observations and recorded replay."""

import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from decimal import Decimal as D
from itertools import product
from pathlib import Path

from .i18n import t
from .market import MarketError, walk
from .paper import new_balance
from .v3_selector import local_selection, select_candidate

FEE, SLIP, GAS, RESERVE = map(D, ("0.0012", "0.0005", "0.01", "0.05"))
DEFAULTS = {
    "max_notional": 100,
    "cooldown_seconds": 0,
    "max_loss": "2",
    "assets": ["ETH", "BTC"],
}
POLICIES = ("ai_ladder", "baseline_ladder", "fixed_100")
DELAYS = (0, 2, 5)
DDL = """
CREATE TABLE IF NOT EXISTS v3_sessions(id TEXT PRIMARY KEY, mode TEXT, source TEXT, status TEXT, version INTEGER, settings TEXT);
CREATE TABLE IF NOT EXISTS v3_configs(session TEXT, version INTEGER, settings TEXT, PRIMARY KEY(session,version));
CREATE TABLE IF NOT EXISTS v3_market(session TEXT,asset TEXT,at_ms INTEGER,frame TEXT, PRIMARY KEY(session,asset));
CREATE TABLE IF NOT EXISTS v3_handoffs(session TEXT PRIMARY KEY, predecessor TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS v3_entry_cutoffs(session TEXT PRIMARY KEY, cutoff_ms INTEGER);
CREATE TABLE IF NOT EXISTS v3_ladders(session TEXT, asset TEXT, sizes TEXT, PRIMARY KEY(session,asset));
CREATE TABLE IF NOT EXISTS v3_accounts(session TEXT, id TEXT, data TEXT, PRIMARY KEY(session,id));
CREATE TABLE IF NOT EXISTS v3_plans(session TEXT,id TEXT,data TEXT,PRIMARY KEY(session,id));
CREATE TABLE IF NOT EXISTS v3_events(id INTEGER PRIMARY KEY,session TEXT,asset TEXT,plan_id TEXT,kind TEXT,reason TEXT,at_ms INTEGER,details TEXT);
CREATE INDEX IF NOT EXISTS v3_recent_events ON v3_events(session,id);
CREATE TABLE IF NOT EXISTS v3_learning(session TEXT, asset TEXT, direction TEXT, n INTEGER, total TEXT, squares TEXT, PRIMARY KEY(session,asset,direction));
CREATE TABLE IF NOT EXISTS v3_spent(session TEXT,account TEXT,fingerprint TEXT, PRIMARY KEY(session,account,fingerprint));
"""


def dump(value):
    return json.dumps(value, separators=(",", ":"), default=str, allow_nan=False)


def valid_settings(original, changes):
    if not isinstance(changes, dict) or changes.keys() - DEFAULTS.keys():
        raise ValueError(t("settings.unknown"))
    s = original | changes
    if type(s["max_notional"]) is not int or s["max_notional"] not in (25, 50, 100):
        raise ValueError(t("settings.size"))
    if type(s["cooldown_seconds"]) is not int or not 0 <= s["cooldown_seconds"] <= 3600:
        raise ValueError(t("settings.cooldown"))
    try:
        loss = D(str(s["max_loss"]))
        if not loss.is_finite() or not 0 < loss <= 2:
            raise ValueError(t("settings.loss"))
    except ArithmeticError as exc:
        raise ValueError(t("settings.loss")) from exc
    assets = s["assets"]
    if (
        not isinstance(assets, list)
        or any(a not in ("ETH", "BTC") for a in assets)
        or len(set(assets)) != len(assets)
    ):
        raise ValueError(t("settings.assets"))
    return s | {"max_loss": str(loss), "assets": sorted(assets)}


def initial_account(asset, policy, delay):
    return {
        "id": f"{asset}/{policy}/{delay}",
        "asset": asset,
        "policy": policy,
        "delay_seconds": delay,
        "balances": None,
        "settled_pnl": "0",
        "loss": "0",
        "completed": 0,
        "paused": False,
        "open_plan": None,
        "last_fill_ms": None,
        "peak_exposure": "0",
    }


def event(db, session, frame, kind, reason, details, plan=None):
    db.execute(
        "INSERT INTO v3_events(session,asset,plan_id,kind,reason,at_ms,details) VALUES (?,?,?,?,?,?,?)",
        (
            session,
            frame["asset"],
            plan,
            kind,
            reason,
            frame["recorded_ms"],
            dump(details),
        ),
    )


def write_plan(db, session, p):
    db.execute("INSERT OR REPLACE INTO v3_plans VALUES(?,?,?)", (session, p["id"], dump(p)))


def quality(frame):
    if frame.get("error"):
        return str(frame["error"])
    at = frame["recorded_ms"]
    try:
        if any(
            not 0 <= at - frame[k] <= limit
            for k, limit in (
                ("book_ms", 5000),
                ("received_ms", 5000),
                ("block_ms", 15000),
            )
        ):
            return "STALE_OR_FUTURE"
        if not frame["fingerprint"] or not frame["block_hash"] or not frame["sequence"] or not frame["quotes"]:
            return "MISSING_EVIDENCE"
        if D(frame["asks"][0][0]) <= D(frame["bids"][0][0]):
            return "CROSSED_BOOK"
        for q in frame["quotes"]:
            if not all(
                D(q[k]).is_finite() and D(q[k]) > 0
                for k in ("quantity", "dex_buy", "dex_sell", "cex_buy", "cex_sell")
            ):
                return "INVALID_QUOTE"
        for side in ("bids", "asks"):
            if any(not D(v).is_finite() or D(v) <= 0 for level in frame[side] for v in level):
                return "INVALID_DEPTH"
    except (KeyError, IndexError, ValueError, TypeError, ArithmeticError):
        return "INVALID_FRAME"
    return None


def opportunities(frame, account, settings):
    balance = account["balances"]
    options = []
    rejection = "NET_EDGE_BELOW_30_BPS"
    for quote in frame["quotes"]:
        n = int(quote["notional"])
        if n > settings["max_notional"] or (account["policy"] == "fixed_100" and n != 100):
            continue
        cb = D(quote["cex_buy"]) * (1 + SLIP) * (1 + FEE)
        cs = D(quote["cex_sell"]) * (1 - SLIP) * (1 - FEE)
        if account["policy"] != "fixed_100" and cb - cs > D("0.50"):
            rejection = "ROUND_TRIP_COST_FILTER"
            continue
        q = D(quote["quantity"])
        for direction in ("DEX_BUY", "DEX_SELL"):
            buying = direction == "DEX_BUY"
            dx = D(quote["dex_buy"]) * (1 + SLIP) if buying else D(quote["dex_sell"]) * (1 - SLIP)
            cost, receipt = (dx, cs) if buying else (cb, dx)
            net = receipt - cost - GAS - RESERVE
            if net < cost * D("0.003"):
                continue
            if buying:
                sufficient = D(balance["dex_quote"]) >= dx + GAS and D(balance["cex_base"]) >= q
            else:
                sufficient = (
                    D(balance["dex_base"]) >= q
                    and D(balance["cex_quote"]) >= cb
                    and D(balance["dex_quote"]) >= GAS
                )
            if not sufficient:
                rejection = "INSUFFICIENT_INVENTORY"
                continue
            options.append(
                {
                    "id": f"{frame['asset']}-{direction}-{n}",
                    "direction": direction,
                    "notional": n,
                    "quantity": str(q),
                    "expected_profit": str(net),
                    "net_bps": str(net / cost * 10000),
                    "buy_cost": str(cost),
                    "dex_total": str(dx),
                    "cex_total": str(cs if buying else cb),
                    "book_age_ms": frame["recorded_ms"] - frame["book_ms"],
                    "available_depth_base": str(sum(D(level[1]) for level in frame["bids" if buying else "asks"])),
                    "inventory": balance,
                }
            )
    return options, rejection


def initialize(account, frame):
    if account["balances"] is None:
        mid = (D(frame["asks"][0][0]) + D(frame["bids"][0][0])) / 2
        account["balances"] = {
            k: str(v) for k, v in new_balance(D(1000), mid, 18 if account["asset"] == "ETH" else 8).items()
        }


def apply_delta(account, key, delta):
    account["balances"][key] = str(D(account["balances"][key]) + delta)


def open_mark(plan, frame):
    """Cost to flatten the known residual at the recorded book, including fees and gas."""
    if plan.get("unknown_leg"):
        return None
    if "dex_success_ms" not in plan:
        return "0"
    if not frame or quality(frame) or frame.get("book_gap"):
        return None
    selling = plan["direction"] == "DEX_BUY"
    levels = frame["bids" if selling else "asks"]
    try:
        quote = walk(((D(price), D(size)) for price, size in levels), D(plan["residual"]))
    except MarketError:
        return None
    close_cash = quote * (1 - SLIP) * (1 - FEE) if selling else -quote * (1 + SLIP) * (1 + FEE)
    return str(D(plan["dex_cash_delta"]) + D(plan["cex_cash_delta"]) + close_cash - D(plan["gas"]))


def audit_hash(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def evidence(frame):
    summary = {
        k: frame.get(k)
        for k in (
            "recorded_ms",
            "book_ms",
            "received_ms",
            "sequence",
            "block",
            "block_hash",
            "fingerprint",
        )
    }
    if "asks" in frame and "bids" in frame:
        summary["book_hash"] = audit_hash({"asks": frame["asks"], "bids": frame["bids"]})
    elif frame.get("book_hash"):
        summary["book_hash"] = frame["book_hash"]
    return summary


class V3Engine:
    def __init__(self, path, selector=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.selector = selector
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, session, mode="REPLAY", source="recorded", settings=None):
        if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", session) or mode not in (
            "PAPER",
            "REPLAY",
        ):
            raise ValueError("Invalid paper session")
        s = valid_settings(DEFAULTS, settings or {})
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM v3_sessions WHERE id=?", (session,)).fetchone():
                raise ValueError("Session already exists")
            db.execute(
                "INSERT INTO v3_sessions VALUES(?,?,?,?,?,?)",
                (session, mode, source, "RUNNING", 1, dump(s)),
            )
            db.execute("INSERT INTO v3_configs VALUES(?,?,?)", (session, 1, dump(s)))
            for asset, policy, delay in product(("ETH", "BTC"), POLICIES, DELAYS):
                a = initial_account(asset, policy, delay)
                db.execute("INSERT INTO v3_accounts VALUES(?,?,?)", (session, a["id"], dump(a)))

    def continue_paper(self, session, predecessor):
        if session == predecessor or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", session):
            raise ValueError("Invalid continuation session")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            prev = self.row(db, predecessor)
            if (prev["mode"], prev["source"], prev["status"]) != ("PAPER", "live", "COMPLETE"):
                raise ValueError("A continuation requires a completed live paper recording")
            existing = db.execute("SELECT predecessor FROM v3_handoffs WHERE session=?", (session,)).fetchone()
            if existing and existing[0] == predecessor:
                return self.row(db, session)["status"]
            if db.execute("SELECT 1 FROM v3_sessions WHERE id=?", (session,)).fetchone() or db.execute(
                "SELECT 1 FROM v3_handoffs WHERE predecessor=?", (predecessor,)
            ).fetchone():
                raise ValueError("This session or predecessor already belongs to another window")
            db.execute("INSERT INTO v3_handoffs VALUES(?,?)", (session, predecessor))
            db.execute(
                "INSERT INTO v3_sessions SELECT ?,mode,source,'RUNNING',version,settings FROM v3_sessions WHERE id=?",
                (session, predecessor),
            )
            for table, fields in (
                ("v3_accounts", "id,data"), ("v3_configs", "version,settings"),
                ("v3_learning", "asset,direction,n,total,squares"), ("v3_spent", "account,fingerprint"),
                ("v3_market", "asset,at_ms,frame"), ("v3_ladders", "asset,sizes"),
            ):
                db.execute(f"INSERT INTO {table} SELECT ?,{fields} FROM {table} WHERE session=?", (session, predecessor))
            open_ids = [json.loads(r[0])["open_plan"] for r in db.execute(
                "SELECT data FROM v3_accounts WHERE session=?", (session,)
            )]
            for plan_id in filter(None, open_ids):
                db.execute("INSERT INTO v3_plans SELECT ?,id,data FROM v3_plans WHERE session=? AND id=?",
                           (session, predecessor, plan_id))
                db.execute(
                    "INSERT INTO v3_events(session,asset,plan_id,kind,reason,at_ms,details) "
                    "SELECT ?,asset,plan_id,kind,reason,at_ms,details FROM v3_events "
                    "WHERE session=? AND plan_id=? ORDER BY id", (session, predecessor, plan_id)
                )
            self.close_observation_window(db, session)
            return "RUNNING"

    @staticmethod
    def close_observation_window(db, session):
        for row in db.execute(
            "SELECT a.data,p.data,m.at_ms FROM v3_accounts a JOIN v3_plans p ON p.session=a.session "
            "AND p.id=json_extract(a.data,'$.open_plan') JOIN v3_market m ON m.session=a.session "
            "AND m.asset=json_extract(a.data,'$.asset') WHERE a.session=?", (session,)
        ).fetchall():
            account, plan, cutoff = json.loads(row[0]), json.loads(row[1]), row[2]
            previous = plan["state"]
            if previous == "PAUSED_UNRESOLVED":
                continue
            if previous == "RECHECK":
                account["open_plan"] = None
                plan["state"] = "REJECTED"
            else:
                account["paused"] = True
                plan["state"] = "PAUSED_UNRESOLVED"
            plan["reason"] = "COLLECTION_ENDED"
            plan["cutoff_ms"] = cutoff
            write_plan(db, session, plan)
            event(db, session, {"asset":account["asset"], "recorded_ms":cutoff}, plan["state"], plan["reason"],
                  {"previous_state":previous, "residual":plan.get("residual"), "unknown_leg":plan.get("unknown_leg")}, plan["id"])
            db.execute("UPDATE v3_accounts SET data=? WHERE session=? AND id=?", (dump(account), session, account["id"]))

    @staticmethod
    def row(db, session):
        r = db.execute("SELECT * FROM v3_sessions WHERE id=?", (session,)).fetchone()
        if r is None:
            raise KeyError(session)
        return dict(r) | {"settings": json.loads(r["settings"])}

    def sessions(self):
        with self.connection() as db:
            return [
                dict(r) for r in db.execute("SELECT id,mode,source,status FROM v3_sessions ORDER BY rowid DESC")
            ]

    def configure(self, session, changes, expected_version):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            return self.configure_in(db, session, changes, expected_version)

    def configure_in(self, db, session, changes, expected_version):
        row = self.row(db, session)
        if row["version"] != expected_version:
            raise ValueError(t("settings.version"))
        s = valid_settings(row["settings"], changes)
        version = expected_version + 1
        db.execute(
            "UPDATE v3_sessions SET settings=?,version=? WHERE id=?",
            (dump(s), version, session),
        )
        db.execute("INSERT INTO v3_configs VALUES(?,?,?)", (session, version, dump(s)))
        return s

    def snapshot(self, session):
        with self.connection() as db:
            db.execute("BEGIN")
            row = self.row(db, session)
            row["accounts"] = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM v3_accounts WHERE session=? ORDER BY id",
                    (session,),
                )
            ]
            row["plans"] = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM v3_plans WHERE session=? ORDER BY rowid DESC LIMIT 120",
                    (session,),
                )
            ]
            row["events"] = [
                dict(r) | {"details": json.loads(r["details"])}
                for r in db.execute(
                    "SELECT id,asset,plan_id,kind,reason,at_ms,details FROM v3_events WHERE session=? ORDER BY id DESC LIMIT 120",
                    (session,),
                )
            ]
            row["market"] = {
                r[0]: json.loads(r[1])
                for r in db.execute("SELECT asset,frame FROM v3_market WHERE session=?", (session,))
            }
            plans = {p["id"]: p for p in row["plans"]}
            for account in row["accounts"]:
                plan_id = account["open_plan"]
                account["open_mark_pnl"] = "0"
                if plan_id:
                    if plan_id not in plans:
                        stored = db.execute("SELECT data FROM v3_plans WHERE session=? AND id=?", (session, plan_id)).fetchone()
                        plans[plan_id] = json.loads(stored[0])
                        row["plans"].append(plans[plan_id])
                    account["open_mark_pnl"] = open_mark(plans[plan_id], row["market"].get(account["asset"]))
            opened = [plans[a["open_plan"]] for a in row["accounts"] if a["open_plan"]]
            row["open_plan_count"] = len(opened)
            suspended = any(p["state"] == "PAUSED_UNRESOLVED" or
                            (row["status"] == "COMPLETE" and p["state"] != "RECHECK") for p in opened)
            row["exposure_status"] = "SUSPENDED" if suspended else "OPEN" if opened else "CLEAR"
            lineage = db.execute("SELECT predecessor FROM v3_handoffs WHERE session=?", (session,)).fetchone()
            row["continued_from"] = lineage[0] if lineage else None
            return row

    def finish(self, session):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.row(db, session)
            if row["status"] != "RUNNING":
                return
            if row["mode"] == "PAPER" and row["source"] == "live":
                self.close_observation_window(db, session)
            db.execute("UPDATE v3_sessions SET status='COMPLETE' WHERE id=?", (session,))

    @staticmethod
    def accounts(db, session, asset):
        return [
            json.loads(r[0])
            for r in db.execute(
                "SELECT data FROM v3_accounts WHERE session=? AND id LIKE ? ORDER BY id",
                (session, asset + "/%"),
            )
        ]

    @staticmethod
    def winding_down(db, session, at_ms):
        return db.execute("SELECT 1 FROM v3_entry_cutoffs WHERE session=? AND cutoff_ms<=?", (session, at_ms)).fetchone() is not None

    def model_decisions(self, session, frame, issue):
        if issue:
            return {}
        decisions = {}
        with self.connection() as db:
            db.execute("BEGIN")
            row = self.row(db, session)
            latest = db.execute(
                "SELECT at_ms FROM v3_market WHERE session=? AND asset=?",
                (session, frame["asset"]),
            ).fetchone()
            if row["status"] != "RUNNING" or (latest and latest[0] >= frame["recorded_ms"]) or self.winding_down(db, session, frame["recorded_ms"]):
                return decisions
            accounts = self.accounts(db, session, frame["asset"])
            training = {
                r["direction"]: dict(r)
                for r in db.execute(
                    "SELECT * FROM v3_learning WHERE session=? AND asset=?",
                    (session, frame["asset"]),
                )
            }
        for a in accounts:
            if a["policy"] != "ai_ladder" or a["open_plan"] or self.entry_gate(a, row["settings"], frame):
                continue
            initialize(a, frame)
            candidates, _ = opportunities(frame, a, row["settings"])
            key = (row["version"], dump(candidates))
            if key in decisions or not candidates:
                continue
            recorded = frame.get("recorded_selection")
            if row["mode"] == "REPLAY" and isinstance(recorded, dict):
                result = {
                    "id": recorded.get("id"),
                    "model": recorded.get("model"),
                    "reason": "RECORDED_MODEL_DECISION",
                    "latency_ms": recorded.get("latency_ms"),
                }
            else:
                if self.selector:
                    result = self.selector(candidates)
                elif row["mode"] == "PAPER" and (os.getenv("FLOWSHIELD_LLM_URL") or os.getenv("FLOWSHIELD_LLM_MODEL")):
                    result = select_candidate(candidates)
                else:
                    result = local_selection(candidates, training)
            valid_ids = {"WAIT"} | {c["id"] for c in candidates}
            if (
                not isinstance(result, dict)
                or not isinstance(result.get("id"), str)
                or result["id"] not in valid_ids
                or type(result.get("latency_ms")) is not int
                or not 0 <= result["latency_ms"] < 4000
            ):
                result = {
                    "id": "WAIT",
                    "model": None,
                    "reason": "INVALID_OR_LATE_MODEL_DECISION",
                    "latency_ms": 0,
                }
            decisions[key] = result
        return decisions

    @staticmethod
    def entry_gate(a, settings, f):
        if a["paused"] or D(a["loss"]) >= D(settings["max_loss"]):
            return "LOSS_LIMIT_OR_PAUSED"
        if a["asset"] not in settings["assets"]:
            return "ASSET_DISABLED"
        if (
            a["last_fill_ms"] is not None
            and f["recorded_ms"] - a["last_fill_ms"] < settings["cooldown_seconds"] * 1000
        ):
            return "COOLDOWN"
        return None

    def ingest(self, session, frame):
        asset = frame.get("asset")
        if (
            asset not in ("ETH", "BTC")
            or frame.get("schema") != "flowshield.market.v3"
            or type(frame.get("recorded_ms")) is not int
        ):
            raise ValueError("Invalid market observation")
        issue = quality(frame)
        decisions = self.model_decisions(session, frame, issue)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.row(db, session)
            if row["status"] != "RUNNING":
                raise ValueError("Session is complete")
            latest = db.execute(
                "SELECT at_ms FROM v3_market WHERE session=? AND asset=?",
                (session, asset),
            ).fetchone()
            if latest and latest[0] >= frame["recorded_ms"]:
                return False
            public = {
                k: v
                for k, v in frame.items()
                if k
                in (
                    "schema",
                    "asset",
                    "source",
                    "recorded_ms",
                    "block",
                    "block_ms",
                    "block_hash",
                    "book_ms",
                    "received_ms",
                    "sequence",
                    "bids",
                    "asks",
                    "book_gap",
                    "fingerprint",
                    "quotes",
                    "error",
                )
            }
            sizes = (frame.get("raw") or {}).get("base_quantities")
            if sizes and not issue:
                db.execute("INSERT OR REPLACE INTO v3_ladders VALUES(?,?,?)", (session, asset, dump(sizes)))
            public.update(
                best_bid=(frame.get("bids") or [[None]])[0][0],
                best_ask=(frame.get("asks") or [[None]])[0][0],
                error=issue,
            )
            db.execute(
                "INSERT OR REPLACE INTO v3_market VALUES(?,?,?,?)",
                (session, asset, frame["recorded_ms"], dump(public)),
            )
            if issue:
                event(db, session, frame, "MARKET_REJECTED", issue, evidence(frame))
            winding_down = self.winding_down(db, session, frame["recorded_ms"])
            for a in self.accounts(db, session, asset):
                if not issue:
                    initialize(a, frame)
                if a["open_plan"]:
                    p = json.loads(
                        db.execute(
                            "SELECT data FROM v3_plans WHERE session=? AND id=?",
                            (session, a["open_plan"]),
                        ).fetchone()[0]
                    )
                    self.advance(db, row, a, p, frame, issue)
                    write_plan(db, session, p)
                elif not issue and winding_down:
                    event(db, session, frame, "WAIT", "COLLECTION_ENDING", {"account": a["id"]})
                elif not issue:
                    self.propose(db, row, a, frame, decisions)
                db.execute(
                    "UPDATE v3_accounts SET data=? WHERE session=? AND id=?",
                    (dump(a), session, a["id"]),
                )
            return True

    def propose(self, db, row, a, f, decisions):
        gate = self.entry_gate(a, row["settings"], f)
        if gate:
            event(db, row["id"], f, "WAIT", gate, {"account": a["id"]})
            return
        candidates, reason = opportunities(f, a, row["settings"])
        if candidates and self.spent(db, row, a, f):
            candidates, reason = [], "POOL_STATE_ALREADY_USED"
        choice = None
        if a["policy"] == "ai_ladder":
            selection = decisions.get(
                (row["version"], dump(candidates)),
                {"id": "WAIT", "model": None, "latency_ms": 0, "reason": reason},
            )
            choice = next((c for c in candidates if c["id"] == selection["id"]), None)
        else:
            choice = max(candidates, key=lambda c: D(c["net_bps"]), default=None)
            selection = {
                "id": choice["id"] if choice else "WAIT",
                "model": None,
                "latency_ms": 0,
                "reason": reason if not choice else "HIGHEST_NET_EDGE",
            }
        if choice is None:
            event(
                db,
                row["id"],
                f,
                "WAIT",
                selection["reason"],
                {
                    "account": a["id"],
                    "selection": selection,
                    "eligible": [c["id"] for c in candidates],
                },
            )
            return
        pid = hashlib.sha256(
            dump([row["id"], a["id"], f["recorded_ms"], f["block_hash"], choice["id"]]).encode()
        ).hexdigest()[:32]
        p = {
            "id": pid,
            "account": a["id"],
            "asset": a["asset"],
            "policy": a["policy"],
            "delay_seconds": a["delay_seconds"],
            "state": "RECHECK",
            "reason": selection["reason"],
            "direction": choice["direction"],
            "quantity": choice["quantity"],
            "candidate_id": choice["id"],
            "selection": selection,
            "eligible": [c["id"] for c in candidates],
            "version": row["version"],
            "config_hash": audit_hash(row["settings"]),
            "expected_profit": choice["expected_profit"],
            "settled_pnl": None,
            "residual": "0",
            "observed": evidence(f),
            "selected_ms": f["recorded_ms"] + selection["latency_ms"],
            "cex_cash_delta": "0",
            "fee_quote": "0",
            "fee_base": "0",
            "dust": "0",
            "reserve": str(RESERVE),
            "gas": "0",
            "fills": [],
        }
        a["open_plan"] = pid
        write_plan(db, row["id"], p)
        event(
            db,
            row["id"],
            f,
            "CANDIDATE",
            selection["reason"],
            {
                "account": a["id"],
                "selection": selection,
                "eligible": p["eligible"],
                "candidate": choice,
                "evidence": p["observed"],
            },
            pid,
        )

    @staticmethod
    def spent(db, row, a, f):
        return (
            db.execute(
                "SELECT 1 FROM v3_spent WHERE session=? AND account=? AND fingerprint=?",
                (row["id"], a["id"], f["fingerprint"]),
            ).fetchone()
            is not None
        )

    def advance(self, db, row, a, p, f, issue):
        sid = row["id"]
        now = f["recorded_ms"]
        fault = f.get("fault") if row["source"] in ("fixture", "synthetic") else None
        resolution = f.get("resolution") if row["source"] in ("fixture", "synthetic") else None

        def transition(state, reason, details):
            p.update(state=state, reason=reason)
            event(db, sid, f, state, reason, details, p["id"])

        def reject(reason):
            a["open_plan"] = None
            transition("REJECTED", reason, evidence(f))

        def dex_revert():
            apply_delta(a, "dex_quote", -GAS)
            a["settled_pnl"] = str(D(a["settled_pnl"]) - GAS)
            a["loss"] = str(D(a["loss"]) + GAS)
            p.update(gas=str(GAS), settled_pnl=str(-GAS))
            reject("SIMULATED_DEX_REVERT")

        def confirm_dex():
            before = a["balances"].copy()
            q = D(p["quantity"])
            dx = D(p["dex_cash_delta"])
            apply_delta(a, "dex_quote", dx - GAS)
            apply_delta(a, "dex_base", q if p["direction"] == "DEX_BUY" else -q)
            p.update(dex_success_ms=now, gas=str(GAS), residual=str(q))
            a["peak_exposure"] = str(max(D(a["peak_exposure"]), q))
            p["dex_fill"] = {
                "base_delta": str(q if dx < 0 else -q),
                "cash_delta": str(dx),
                "gas": str(GAS),
                "book": p["recheck"],
                "config_version": row["version"],
                "config_hash": audit_hash(row["settings"]),
                "balances_before": before,
                "balances_after": a["balances"].copy(),
            }
            transition("DEX_CONFIRMED", "PAPER_DEX_FILL", p["dex_fill"])
            transition("CEX_HEDGE_PENDING", "AWAIT_POST_DEX_BOOK", {"residual": p["residual"]})

        if p["state"] == "RECHECK":
            prev = p["observed"]
            if issue or p["version"] != row["version"]:
                reject(issue or "SETTINGS_CHANGED")
                return
            if now - p["selected_ms"] > 15000:
                reject("RECHECK_EXPIRED")
                return
            if f["block"] <= prev["block"] or min(f["book_ms"], f["received_ms"]) <= p["selected_ms"]:
                return
            options, reason = opportunities(f, a, row["settings"])
            pick = next(
                (c for c in options if c["id"] == p["candidate_id"] and c["quantity"] == p["quantity"]),
                None,
            )
            if not pick or self.spent(db, row, a, f):
                reject(reason if not pick else "POOL_STATE_ALREADY_USED")
                return
            db.execute("INSERT INTO v3_spent VALUES(?,?,?)", (sid, a["id"], f["fingerprint"]))
            dx = D(pick["dex_total"])
            p.update(
                recheck=evidence(f),
                rechecked_profit=pick["expected_profit"],
                recheck_buy_cost=pick["buy_cost"],
                dex_cash_delta=str(-dx if p["direction"] == "DEX_BUY" else dx),
            )
            transition(
                "RECHECK",
                "FRESH_QUOTE_ACCEPTED",
                {"candidate": pick, "evidence": p["recheck"]},
            )
            transition("DEX_PENDING", "PAPER_SUBMISSION", {"fault": fault})
            if fault == "dex_revert":
                dex_revert()
            elif fault == "dex_unknown":
                p.update(unknown_leg="DEX", unknown_since_ms=now)
                transition("RECONCILING", "SIMULATED_UNKNOWN_DEX", {"exposure": "unknown"})
            else:
                confirm_dex()
            return

        if p.get("unknown_leg") == "DEX":
            if resolution in ("dex_confirmed", "dex_revert"):
                p.pop("unknown_leg")
                if resolution == "dex_confirmed":
                    confirm_dex()
                else:
                    dex_revert()
            elif now - p["unknown_since_ms"] >= 30000 and p["state"] != "PAUSED_UNRESOLVED":
                a["paused"] = True
                transition("PAUSED_UNRESOLVED", "DEX_RECEIPT_UNKNOWN", {})
            return

        if p.get("unknown_leg") == "CEX" and resolution == "hedge_unfilled":
            p.pop("unknown_leg")
            transition("CEX_HEDGE_PENDING", "SIMULATED_ORDER_RECONCILED", {})
        if f.get("book_gap") and p["state"] != "PAUSED_UNRESOLVED":
            a["paused"] = True
            transition("PAUSED_UNRESOLVED", "POST_FILL_BOOK_GAP", {"residual": p["residual"]})
        if p["state"] == "PAUSED_UNRESOLVED" and resolution != "hedge_unfilled":
            return
        if "book_updates" in f:
            books = f["book_updates"]
        else:
            books = [f] if not issue else []
        for book in books:
            received = book.get("received_ms")
            generated = book.get("book_ms")
            if (
                not isinstance(received, int)
                or not isinstance(generated, int)
                or received > now
                or not 0 <= received - generated <= 5000
            ):
                continue
            if received >= p["dex_success_ms"] + 30000 and resolution != "hedge_unfilled":
                break
            if p.get("unknown_leg") == "CEX":
                break
            if not book.get("bids") or not book.get("asks") or not book.get("sequence"):
                continue
            view = {**f, **book, "recorded_ms": received}
            self.hedge(db, row, a, p, view, fault)
            if p["state"] == "COMPLETED":
                return
        if now - p["dex_success_ms"] >= 30000 and p["state"] != "PAUSED_UNRESOLVED":
            a["paused"] = True
            transition("PAUSED_UNRESOLVED", "HEDGE_TIMEOUT", {"residual": p["residual"]})

    def hedge(self, db, row, a, p, f, fault):
        sid = row["id"]
        now = f["recorded_ms"]

        def transition(state, reason, details):
            p.update(state=state, reason=reason)
            event(db, sid, f, state, reason, details, p["id"])

        if min(f["book_ms"], f["received_ms"]) <= p["dex_success_ms"] or f["sequence"] == p.get("last_sequence"):
            return
        selling = p["direction"] == "DEX_BUY"
        side = f["bids"] if selling else f["asks"]
        residual = D(p["residual"])
        price = D(side[0][0])
        entry = abs(D(p["dex_cash_delta"])) / D(p["quantity"])
        adverse = (entry - price if selling else price - entry) * residual
        stop = adverse >= D(row["settings"]["max_loss"])
        if stop and not p.get("stop_loss"):
            p["stop_loss"] = True
            a["paused"] = True
            event(
                db,
                sid,
                f,
                "STOP_LOSS",
                "ADVERSE_RESIDUAL_MARK",
                {"mark_loss": str(adverse), "price": str(price)},
                p["id"],
            )
        if not stop and min(f["book_ms"], f["received_ms"]) < p["dex_success_ms"] + 1000 * p["delay_seconds"]:
            return
        if fault == "hedge_unknown":
            p["unknown_leg"] = "CEX"
            transition("RECONCILING", "SIMULATED_UNKNOWN_CEX", {"residual": p["residual"]})
            return
        available = D(a["balances"]["cex_base" if selling else "cex_quote"])
        quantity, quote = D(0), D(0)
        for level_price, level_qty in side:
            price = D(level_price) * (1 - SLIP if selling else 1 + SLIP)
            take = min(
                residual - quantity,
                D(level_qty),
                available if selling else available / (price * (1 + FEE)),
            )
            if take <= 0:
                break
            quantity += take
            quote += take * price
            available -= take if selling else take * price * (1 + FEE)
        if quantity <= 0:
            return
        fee = quote * FEE
        cash = quote - fee if selling else -quote - fee
        before = a["balances"].copy()
        apply_delta(a, "cex_quote", cash)
        apply_delta(a, "cex_base", -quantity if selling else quantity)
        p["cex_cash_delta"] = str(D(p["cex_cash_delta"]) + cash)
        p["fee_quote"] = str(D(p["fee_quote"]) + fee)
        p["residual"] = str(residual - quantity)
        p["last_sequence"] = f["sequence"]
        fill = {
            "id": p["id"] + "/" + str(f["sequence"]),
            "quantity": str(quantity),
            "quote": str(quote),
            "fee_quote": str(fee),
            "book": evidence(f),
            "config_version": row["version"],
            "config_hash": audit_hash(row["settings"]),
            "balances_before": before,
            "balances_after": a["balances"].copy(),
        }
        p["fills"].append(fill)
        event(db, sid, f, "HEDGE_FILL", "PAPER_CEX_FILL", fill, p["id"])
        if D(p["residual"]) > 0:
            transition("CEX_HEDGE_PENDING", "PARTIAL_HEDGE", {"residual": p["residual"]})
            return
        pnl = D(p["dex_cash_delta"]) + D(p["cex_cash_delta"]) - GAS
        p.update(settled_pnl=str(pnl), net_after_reserve=str(pnl - RESERVE))
        a["settled_pnl"] = str(D(a["settled_pnl"]) + pnl)
        a["loss"] = str(D(a["loss"]) + max(D(0), -pnl))
        a.update(last_fill_ms=now, open_plan=None, completed=a["completed"] + 1)
        if a["policy"] == "baseline_ladder" and a["delay_seconds"] == 0:
            # The target is the realized hedge shortfall in bps relative to the fresh recheck.
            diff = (pnl - RESERVE - D(p["rechecked_profit"])) * 10000 / D(p["recheck_buy_cost"])
            old = db.execute(
                "SELECT n,total,squares FROM v3_learning WHERE session=? AND asset=? AND direction=?",
                (sid, a["asset"], p["direction"]),
            ).fetchone()
            n, total, squares = old if old else (0, "0", "0")
            db.execute(
                "INSERT OR REPLACE INTO v3_learning VALUES(?,?,?,?,?,?)",
                (
                    sid,
                    a["asset"],
                    p["direction"],
                    n + 1,
                    str(D(total) + diff),
                    str(D(squares) + diff * diff),
                ),
            )
        transition(
            "COMPLETED",
            "RECONCILED_PAPER_PAIR",
            {"settled_pnl": str(pnl), "net_after_reserve": str(pnl - RESERVE)},
        )
