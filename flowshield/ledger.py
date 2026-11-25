import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .config import Changes, Config, canonical
from .market import Observation, now_ms
from .paper import edges, new_balance, next_balance

D = Decimal
FAILURES = {"RPC_UNAVAILABLE", "GATE_UNAVAILABLE", "RPC_CALL_FAILED", "SOURCE_MALFORMED", "BLOCK_UNAVAILABLE"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, mode TEXT NOT NULL, started_ms INTEGER NOT NULL,
    deadline_ms INTEGER NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL,
    quantity TEXT, failures INTEGER NOT NULL DEFAULT 0, market TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS configs (
    session TEXT NOT NULL REFERENCES sessions(id), version INTEGER NOT NULL,
    config TEXT NOT NULL, hash TEXT NOT NULL, changed_ms INTEGER NOT NULL,
    PRIMARY KEY (session, version)
);
CREATE TABLE IF NOT EXISTS accounts (
    session TEXT NOT NULL REFERENCES sessions(id), id TEXT NOT NULL, policy TEXT NOT NULL, cost TEXT NOT NULL,
    balances TEXT, initial TEXT, count INTEGER NOT NULL DEFAULT 0, signals INTEGER NOT NULL DEFAULT 0,
    net TEXT NOT NULL DEFAULT '0', loss TEXT NOT NULL DEFAULT '0', volume TEXT NOT NULL DEFAULT '0', pending TEXT,
    PRIMARY KEY (session, id)
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id), version INTEGER NOT NULL,
    digest TEXT NOT NULL, recorded_ms INTEGER NOT NULL, payload TEXT NOT NULL,
    UNIQUE (session, digest)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id), account TEXT,
    observation INTEGER REFERENCES observations(id), version INTEGER NOT NULL, kind TEXT NOT NULL,
    reason TEXT, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS event_session ON events (session, id);
CREATE INDEX IF NOT EXISTS obs_session ON observations (session, id);
CREATE INDEX IF NOT EXISTS paired_fill_account ON events (session, account, id) WHERE kind='PAIRED_FILL';
CREATE TABLE IF NOT EXISTS consumed (
    session TEXT NOT NULL, account TEXT NOT NULL, fingerprint TEXT NOT NULL, book_id INTEGER NOT NULL,
    PRIMARY KEY (session, account, fingerprint), UNIQUE (session, account, book_id)
);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id), version INTEGER NOT NULL,
    changes TEXT NOT NULL, created_ms INTEGER NOT NULL, applied_ms INTEGER
);
CREATE TABLE IF NOT EXISTS notifications (
    session TEXT PRIMARY KEY REFERENCES sessions(id), event INTEGER NOT NULL REFERENCES events(id)
);
"""


class Conflict(ValueError):
    pass


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def _session(self, db, session: str):
        row = db.execute("SELECT * FROM sessions WHERE id=?", (session,)).fetchone()
        if row is None:
            raise KeyError(session)
        return row

    def _config(self, db, row) -> Config:
        item = db.execute("SELECT config FROM configs WHERE session=? AND version=?",
                          (row["id"], row["version"])).fetchone()
        return Config.model_validate_json(item["config"])

    def _event(self, db, row, kind, reason=None, account=None, observation=None, **payload):
        values = (row["id"], account, observation, row["version"], kind, reason, canonical(payload))
        return db.execute(
            "INSERT INTO events(session,account,observation,version,kind,reason,payload) VALUES(?,?,?,?,?,?,?)",
            values,
        ).lastrowid

    def create(self, session: str, config: Config, mode: str, started: int | None = None):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", session) or mode not in {"paper", "replay", "demo"}:
            raise ValueError("Invalid session ID or mode")
        started = now_ms() if started is None else started
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sessions WHERE id=?", (session,)).fetchone():
                raise Conflict("이미 존재하는 세션입니다.")
            db.execute("INSERT INTO sessions(id,mode,started_ms,deadline_ms,status,version) VALUES(?,?,?,?,?,1)",
                       (session, mode, started, started + config.session_seconds * 1000, "RUNNING"))
            db.execute("INSERT INTO configs VALUES(?,?,?,?,?)",
                       (session, 1, config.model_dump_json(), config.digest, started))
            db.executemany("INSERT INTO accounts(session,id,policy,cost) VALUES(?,?,?,?)",
                           ((session, f"{cost}/{policy}", policy, cost)
                            for cost in config.costs for policy in config.policies))

    def resume(self, session):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._session(db, session)
            if row["mode"] != "paper" or row["status"] == "COMPLETE" or now_ms() >= row["deadline_ms"]:
                raise Conflict("재개할 수 없는 세션입니다.")
            db.execute("UPDATE sessions SET status='RUNNING', failures=0 WHERE id=?", (session,))
            db.execute("UPDATE accounts SET pending=NULL WHERE session=?", (session,))
            self._event(db, row, "SESSION_RESUMED", resumed_ms=now_ms())

    def setup_market(self, session, market):
        with self.connection() as db:
            db.execute("UPDATE sessions SET market=? WHERE id=?", (canonical(market), session))

    def finish(self, session, status="COMPLETE", reason=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._session(db, session)
            db.execute("UPDATE sessions SET status=? WHERE id=?", (status, session))
            db.execute("UPDATE accounts SET pending=NULL WHERE session=?", (session,))
            self._event(db, row, "SESSION_ENDED", reason, status=status, ended_ms=now_ms())

    def snapshot(self, session):
        with self.connection() as db:
            db.execute("BEGIN")
            row = self._session(db, session)
            return dict(row), self._config(db, row)

    def append(self, session, obs: Observation, version=None):
        with self.connection() as db, localcontext() as number_context:
            number_context.prec = 160
            db.execute("BEGIN IMMEDIATE")
            row = self._session(db, session)
            if row["status"] != "RUNNING":
                raise Conflict("실행 중인 세션만 관측을 추가할 수 있습니다.")
            if version is not None and row["version"] != version:
                return None
            payload = canonical(asdict(obs))
            digest = sha256(payload.encode()).hexdigest()
            if db.execute("SELECT id FROM observations WHERE session=? AND digest=?",
                          (session, digest)).fetchone():
                return None
            config = self._config(db, row)
            previous = db.execute("SELECT max(recorded_ms) FROM observations WHERE session=?",
                                  (session,)).fetchone()[0]
            error = "TIME_REVERSED" if previous is not None and obs.recorded_ms <= previous else obs.error
            if not error and not valid_observation(obs, config):
                error = "SOURCE_MALFORMED"
            if error != obs.error:
                obs = Observation(obs.recorded_ms, error=error, raw={"original": asdict(obs)})
                payload = canonical(asdict(obs))
            observation_id = db.execute("INSERT INTO observations(session,version,digest,recorded_ms,payload) "
                                        "VALUES(?,?,?,?,?)",
                                        (session, row["version"], digest, obs.recorded_ms, payload)).lastrowid
            if obs.error:
                self._record_error(db, row, obs, observation_id)
                return observation_id
            self._process_observation(db, row, config, obs, observation_id)
            return observation_id

    def _record_error(self, db, row, obs, observation_id):
        failures = row["failures"] + 1 if obs.error in FAILURES else 0
        db.execute("UPDATE sessions SET failures=?,status=? WHERE id=?",
                   (failures, "PAUSED" if failures >= 5 else "RUNNING", row["id"]))
        db.execute("UPDATE accounts SET pending=NULL WHERE session=?", (row["id"],))
        self._event(db, row, "MARKET_REJECTED", obs.error, observation=observation_id)

    def _process_observation(self, db, row, config, obs, obs_id):
        session = row["id"]
        if row["quantity"] is not None and D(row["quantity"]) != obs.quantity:
            db.execute("UPDATE accounts SET pending=NULL WHERE session=?", (session,))
            self._event(db, row, "MARKET_REJECTED", "QUANTITY_CHANGED", observation=obs_id)
            return
        db.execute("UPDATE sessions SET quantity=?,failures=0 WHERE id=?", (str(obs.quantity), session))
        market = json.loads(row["market"])
        precision = market.get("quantity_precision", config.base_decimals)
        self._event(db, row, "MARKET_OBSERVED", observation=obs_id, block=obs.block, book_id=obs.book_id,
                    quantity=obs.quantity, midpoint=obs.midpoint)
        accounts = db.execute("SELECT * FROM accounts WHERE session=?", (session,)).fetchall()
        for account in accounts:
            balance = ({key: D(value) for key, value in json.loads(account["balances"]).items()}
                       if account["balances"] else new_balance(config.capital, obs.midpoint, precision))
            if not account["balances"]:
                db.execute("UPDATE accounts SET balances=?,initial=? WHERE session=? AND id=?",
                           (canonical(balance), canonical(balance), session, account["id"]))
            self._decide(db, row, config, obs, obs_id, account, balance)

    def _decide(self, db, row, config, obs, obs_id, account, balance):
        session, account_id = row["id"], account["id"]
        edge = max(edges(obs, config.costs[account["cost"]]), key=lambda item: item.bps)
        threshold = config.policies[account["policy"]]
        pending = json.loads(account["pending"]) if account["pending"] else None
        next_values = next_balance(balance, obs.quantity, edge)
        new_loss = D(account["loss"]) + max(D(0), -edge.net)
        evidence = {"direction": edge.direction, "net": edge.net, "bps": edge.bps, "threshold": threshold,
                    "quantity": obs.quantity, "costs": asdict(edge)}
        consumed = db.execute("SELECT 1 FROM consumed WHERE session=? AND account=? AND "
                              "(fingerprint=? OR book_id=?)", (session, account_id, obs.fingerprint, obs.book_id)
                              ).fetchone()
        reason = None
        if not config.enabled:
            reason = "ASSET_DISABLED"
        elif not edge.eligible(threshold):
            reason = "BELOW_THRESHOLD"
        elif account["count"] >= config.max_pairs:
            reason = "PAIR_LIMIT"
        elif new_loss > config.max_loss:
            reason = "LOSS_BUDGET"
        elif min(next_values.values()) < 0:
            reason = "INSUFFICIENT_INVENTORY"
        elif consumed:
            reason = "STATE_CONSUMED"
        if reason:
            db.execute("UPDATE accounts SET pending=NULL WHERE session=? AND id=?", (session, account_id))
            self._event(db, row, "REJECTED", reason, account_id, obs_id, **evidence)
            return

        if (pending and pending["direction"] == edge.direction and obs.block > pending["block"]
                and obs.recorded_ms > pending["recorded_ms"] and obs.book_id > pending["book_id"]
                and obs.recorded_ms - pending["recorded_ms"] <= max(15, config.poll_seconds * 2) * 1000):
            if config.trade_cooldown_seconds and account["count"]:
                previous_fill_ms = db.execute(
                    "SELECT observations.recorded_ms FROM events JOIN observations ON observations.id=events.observation "
                    "WHERE events.session=? AND events.account=? AND events.kind='PAIRED_FILL' "
                    "ORDER BY events.id DESC LIMIT 1", (session, account_id),
                ).fetchone()[0]
                remaining_ms = config.trade_cooldown_seconds * 1000 - (obs.recorded_ms - previous_fill_ms)
                if remaining_ms > 0:
                    db.execute("UPDATE accounts SET pending=NULL WHERE session=? AND id=?", (session, account_id))
                    self._event(db, row, "REJECTED", "TRADE_COOLDOWN", account_id, obs_id,
                                previous_fill_ms=previous_fill_ms, remaining_ms=remaining_ms,
                                trade_cooldown_seconds=config.trade_cooldown_seconds, **evidence)
                    return
            db.execute("INSERT INTO consumed VALUES(?,?,?,?)", (session, account_id, obs.fingerprint, obs.book_id))
            db.execute("UPDATE accounts SET balances=?,count=count+1,net=?,loss=?,volume=?,pending=NULL "
                       "WHERE session=? AND id=?", (canonical(next_values), str(D(account["net"]) + edge.net),
                       str(new_loss), str(D(account["volume"]) + edge.volume), session, account_id))
            event = self._event(db, row, "PAIRED_FILL", None, account_id, obs_id,
                                signal_observation=pending["observation"], balances_before=balance,
                                balances_after=next_values, gross_volume=edge.volume, cumulative_loss=new_loss,
                                **evidence)
            if row["mode"] == "paper":
                db.execute("INSERT OR IGNORE INTO notifications(session,event) VALUES(?,?)", (session, event))
            return

        if pending and (obs.block <= pending["block"] or obs.book_id <= pending["book_id"]):
            db.execute("UPDATE accounts SET pending=NULL WHERE session=? AND id=?", (session, account_id))
            self._event(db, row, "REJECTED", "RECHECK_NOT_FRESH", account_id, obs_id, **evidence)
            return
        plan = {"block": obs.block, "recorded_ms": obs.recorded_ms, "book_id": obs.book_id,
                "direction": edge.direction, "observation": obs_id}
        db.execute("UPDATE accounts SET pending=?,signals=signals+1 WHERE session=? AND id=?",
                   (canonical(plan), session, account_id))
        self._event(db, row, "SIGNAL", None, account_id, obs_id, **evidence)

    def propose(self, session: str, changes: Changes):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            proposal = self.prepare_proposal(session, changes, db=db)
            self.save_proposal(session, proposal, db=db)
            return proposal

    def prepare_proposal(self, session: str, changes: Changes, *, db=None):
        if db is None:
            with self.connection() as reader:
                reader.execute("BEGIN")
                return self.prepare_proposal(session, changes, db=reader)
        row = self._session(db, session)
        current = self._config(db, row)
        updated = changes.apply(current)
        if updated.digest == current.digest:
            raise Conflict("이미 적용된 설정입니다.")
        return {"id": uuid4().hex, "version": row["version"],
                "changes": changes.model_dump(mode="json", exclude_none=True)}

    def save_proposal(self, session: str, proposal: dict, *, db):
        row = self._session(db, session)
        if row["version"] != proposal["version"]:
            raise Conflict("설정이 이미 변경되었습니다. 새 제안을 요청하세요.")
        db.execute("INSERT INTO proposals(id,session,version,changes,created_ms) VALUES(?,?,?,?,?)",
                   (proposal["id"], session, proposal["version"], canonical(proposal["changes"]), now_ms()))

    def confirm(self, session, proposal):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._session(db, session)
            source = db.execute("SELECT * FROM proposals WHERE id=? AND session=?",
                                (proposal, session)).fetchone()
            if source is None:
                raise KeyError(proposal)
            if source["applied_ms"] is not None or source["version"] != row["version"]:
                raise Conflict("설정이 이미 변경되었습니다. 새 제안을 요청하세요.")
            current = self._config(db, row)
            updated = Changes.model_validate_json(source["changes"]).apply(current)
            changed = now_ms()
            version = self._save_config(db, row, current, updated, changed)
            db.execute("UPDATE proposals SET applied_ms=? WHERE id=?", (changed, proposal))
            self._event(db, self._session(db, session), "CONFIG_APPLIED", config_hash=updated.digest,
                        proposal=proposal, changes=json.loads(source["changes"]))
            return {"version": version, "hash": updated.digest}

    def set_replay_config(self, session, updated: Config, recorded_ms: int):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._session(db, session)
            if row["mode"] != "replay" or row["status"] != "RUNNING":
                raise Conflict("재생 중인 세션에만 보관된 설정을 적용할 수 있습니다.")
            current = self._config(db, row)
            mutable = set(Changes.model_fields)
            if current.model_dump(exclude=mutable) != updated.model_dump(exclude=mutable):
                raise Conflict("실험군이나 시장이 바뀌면 새 세션이 필요합니다.")
            if current.digest != updated.digest:
                self._save_config(db, row, current, updated, recorded_ms)
                self._event(db, self._session(db, session), "REPLAY_CONFIG", config_hash=updated.digest)

    @staticmethod
    def _save_config(db, row, current, updated, changed):
        session, version = row["id"], row["version"] + 1
        db.execute("INSERT INTO configs VALUES(?,?,?,?,?)",
                   (session, version, updated.model_dump_json(), updated.digest, changed))
        quantity = row["quantity"] if current.notional == updated.notional else None
        db.execute("UPDATE sessions SET version=?,quantity=? WHERE id=?", (version, quantity, session))
        db.execute("UPDATE accounts SET pending=NULL WHERE session=?", (session,))
        return version

    def latest(self):
        with self.connection() as db:
            row = db.execute("SELECT id FROM sessions ORDER BY rowid DESC LIMIT 1").fetchone()
            return row["id"] if row else None

    def events(self, session, after=0, limit=50):
        with self.connection() as db:
            self._session(db, session)
            if after:
                rows = db.execute("SELECT * FROM events WHERE session=? AND id>? ORDER BY id LIMIT ?",
                                  (session, after, limit)).fetchall()
            else:
                rows = db.execute("SELECT * FROM events WHERE session=? ORDER BY id DESC LIMIT ?",
                                  (session, limit)).fetchall()
            return [self._unpack_event(row) for row in rows]

    @staticmethod
    def _unpack_event(row):
        event = dict(row)
        event["payload"] = json.loads(event["payload"])
        return event

    def observation(self, session, observation):
        with self.connection() as db:
            row = db.execute("SELECT * FROM observations WHERE id=? AND session=?", (observation, session)).fetchone()
            if row is None:
                raise KeyError(observation)
            return dict(row) | {"payload": json.loads(row["payload"])}

    def dashboard(self, session, db=None):
        if db is not None:
            return self._dashboard(db, session)
        with self.connection() as db:
            db.execute("BEGIN")
            return self._dashboard(db, session)

    def _dashboard(self, db, session):
        row = self._session(db, session)
        config = self._config(db, row)
        target_assets = ["HSK"] if config.enabled else []
        meta = dict(row) | {"market": json.loads(row["market"]), "config_hash": config.digest,
                            "notional": str(config.notional), "poll_seconds": config.poll_seconds,
                            "trade_cooldown_seconds": config.trade_cooldown_seconds,
                            "max_loss": str(config.max_loss), "enabled": config.enabled,
                            "supported_assets": ["HSK"], "target_assets": target_assets,
                            "target_asset_count": len(target_assets)}
        totals = dict(db.execute("SELECT kind, count(*) FROM events WHERE session=? AND account IS NULL "
                                 "GROUP BY kind", (session,)).fetchall())
        meta["observed"] = totals.get("MARKET_OBSERVED", 0)
        meta["rejected"] = totals.get("MARKET_REJECTED", 0)
        meta["market_reasons"] = dict(db.execute("SELECT reason,count(*) FROM events WHERE session=? AND "
                                                  "kind='MARKET_REJECTED' GROUP BY reason", (session,)).fetchall())
        recent_market = db.execute("SELECT id,observation,kind,reason FROM events WHERE session=? AND "
                                   "kind IN ('MARKET_REJECTED','MARKET_OBSERVED') ORDER BY id DESC LIMIT 1",
                                   (session,)).fetchone()
        meta["latest_market"] = dict(recent_market) if recent_market else None
        last = db.execute("SELECT recorded_ms FROM observations WHERE session=? ORDER BY id DESC LIMIT 1",
                          (session,)).fetchone()
        meta["last_ms"] = last[0] if last else None
        notice = db.execute("SELECT events.* FROM notifications JOIN events ON events.id=notifications.event "
                            "WHERE notifications.session=?", (session,)).fetchone()
        meta["first_fill"] = self._unpack_event(notice) if notice else None
        accounts = []
        for account in db.execute("SELECT * FROM accounts WHERE session=?", (session,)):
            detail = dict(account)
            detail["balances"] = json.loads(account["balances"]) if account["balances"] else None
            detail["initial"] = json.loads(account["initial"]) if account["initial"] else None
            detail["pending"] = bool(account["pending"])
            detail["threshold"] = config.policies[account["policy"]]
            detail["excess_pnl"] = account["net"] if detail["initial"] else None
            detail["reasons"] = dict(db.execute("SELECT reason,count(*) FROM events WHERE session=? AND "
                                                 "account=? AND kind='REJECTED' GROUP BY reason",
                                                 (session, account["id"])).fetchall())
            accounts.append(detail)
        series = db.execute("SELECT id,observation,payload FROM events WHERE session=? AND account=? "
                            "ORDER BY id DESC LIMIT 60", (session, "base/relaxed_0bps")).fetchall()
        history = [{"observation": item["observation"], "event": item["id"],
                    "bps": json.loads(item["payload"])["bps"]} for item in reversed(series)]
        return {"session": meta, "accounts": accounts, "series": history}

    def export(self, session):
        with self.connection() as db:
            db.execute("BEGIN")
            self._session(db, session)
            observations = [dict(row) | {"payload": json.loads(row["payload"])} for row in
                            db.execute("SELECT * FROM observations WHERE session=? ORDER BY id", (session,))]
            events = [self._unpack_event(row) for row in
                      db.execute("SELECT * FROM events WHERE session=? ORDER BY id", (session,))]
            versions = [dict(row) | {"config": json.loads(row["config"])} for row in
                        db.execute("SELECT * FROM configs WHERE session=? ORDER BY version", (session,))]
            return self.dashboard(session, db) | {"config_versions": versions, "observations": observations, "events": events}


def valid_observation(obs: Observation, config: Config) -> bool:
    amounts = (obs.quantity, obs.midpoint, obs.dex_buy, obs.dex_sell, obs.cex_buy, obs.cex_sell)
    return (
        all(isinstance(a, D) and a.is_finite() and a > 0 for a in amounts)
        and type(obs.block) is int and obs.block >= 0
        and isinstance(obs.block_hash, str) and bool(obs.block_hash)
        and isinstance(obs.fingerprint, str) and bool(obs.fingerprint)
        and type(obs.book_id) is int and 0 <= obs.book_id < 2**63
        and type(obs.quantity_raw) is int and 0 < obs.quantity_raw < 2**256
        and obs.quantity.scaleb(config.base_decimals) == obs.quantity_raw
    )
