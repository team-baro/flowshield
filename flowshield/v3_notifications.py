"""Acknowledge the first committed live-data PAPER settlement once per visitor."""

from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from .i18n import t
from .market import now_ms

SESSION = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")]
VISITOR = Annotated[str, Header(alias="X-FlowShield-Visitor", pattern=r"^[a-f0-9]{32}$")]
LEASE_MS = 45_000

SCHEMA = """
CREATE INDEX IF NOT EXISTS v3_settlement_events ON v3_events(session,id)
WHERE kind='COMPLETED' AND reason='RECONCILED_PAPER_PAIR';
CREATE TABLE IF NOT EXISTS v3_notification_delivery (
    visitor TEXT NOT NULL, event_id INTEGER NOT NULL, delivery TEXT NOT NULL,
    claimed_ms INTEGER NOT NULL, received_ms INTEGER, attempts INTEGER NOT NULL,
    last_missed_ms INTEGER, PRIMARY KEY(visitor,event_id)
);
"""


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    delivery: str = Field(pattern=r"^[a-f0-9]{32}$")


class Receipt(Claim):
    event_id: int = Field(gt=0, lt=2**53)


def first_settlement(db, session):
    # An inherited account can carry positions into another window. Its first
    # notification follows the handoff chain, independent of the recent-events limit.
    return db.execute("""
        WITH RECURSIVE series(id) AS (
            SELECT id FROM v3_sessions WHERE id=? AND mode='PAPER' AND source='live'
            UNION ALL
            SELECT h.predecessor FROM v3_handoffs h JOIN series ON series.id=h.session
        )
        SELECT e.id AS event_id, e.session, e.asset, e.at_ms, e.plan_id,
            json_extract(p.data,'$.policy') AS policy,
            json_extract(p.data,'$.delay_seconds') AS delay_seconds,
            json_extract(p.data,'$.quantity') AS quantity,
            json_extract(e.details,'$.settled_pnl') AS settled_pnl,
            json_extract(e.details,'$.net_after_reserve') AS net_after_reserve
        FROM series JOIN v3_events e ON e.session=series.id
        JOIN v3_sessions s ON s.id=e.session AND s.mode='PAPER' AND s.source='live'
        JOIN v3_plans p ON p.session=e.session AND p.id=e.plan_id
        WHERE e.kind='COMPLETED' AND e.reason='RECONCILED_PAPER_PAIR'
        ORDER BY e.id LIMIT 1
    """, (session,)).fetchone()


def notification_routes(engine):
    router = APIRouter()
    with engine.connection() as db:
        db.executescript(SCHEMA)

    @router.post("/{session}/notifications/claim")
    def claim(session: SESSION, body: Claim, visitor: VISITOR):
        now = now_ms()
        with engine.connection() as db:
            run = engine.row(db, session)
            eligible = run["source"] == "live" and run["mode"] == "PAPER"
            event = first_settlement(db, session) if eligible else None
            if event is None:
                return {"notification": None, "done": not eligible or run["status"] != "RUNNING"}
            # Writes are separate from the financial transaction. A lost response
            # can be retried with the same delivery ID; other tabs must wait.
            db.execute("BEGIN IMMEDIATE")
            key = (visitor, event["event_id"])
            record = db.execute(
                "SELECT * FROM v3_notification_delivery WHERE visitor=? AND event_id=?", key
            ).fetchone()
            if record is None:
                db.execute(
                    "INSERT INTO v3_notification_delivery(visitor,event_id,delivery,claimed_ms,attempts) VALUES(?,?,?,?,1)",
                    (*key, body.delivery, now),
                )
            elif record["received_ms"] is not None:
                return {"notification": None, "done": True}
            elif now - record["claimed_ms"] >= LEASE_MS:
                db.execute("""
                    UPDATE v3_notification_delivery SET delivery=?, claimed_ms=?, attempts=attempts+1, last_missed_ms=?
                    WHERE visitor=? AND event_id=?
                """, (body.delivery, now, record["claimed_ms"] + LEASE_MS, *key))
            elif record["delivery"] != body.delivery:
                return {"notification": None, "done": False}
            display_key = sha256(f"{visitor}/{event['session']}/{event['event_id']}".encode()).hexdigest()
            return {"notification": dict(event) | {"display_key": display_key}, "done": False}

    @router.post("/{session}/notifications/ack")
    def acknowledge(session: SESSION, body: Receipt, visitor: VISITOR):
        with engine.connection() as db:
            engine.row(db, session)
            event = first_settlement(db, session)
            if event is None or event["event_id"] != body.event_id:
                raise HTTPException(404, t("run.notification.missing"))
            changed = db.execute("""
                UPDATE v3_notification_delivery SET received_ms=COALESCE(received_ms,?)
                WHERE visitor=? AND event_id=? AND delivery=?
            """, (now_ms(), visitor, body.event_id, body.delivery)).rowcount
            if not changed:
                raise HTTPException(409, t("run.notification.leaseExpired"))
        return {"received": True}

    return router
