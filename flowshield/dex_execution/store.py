import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flowshield.config import canonical


BLOCKING = ("SUBMITTING", "UNKNOWN", "PENDING")
SCHEMA = """
CREATE TABLE IF NOT EXISTS dex_orders (
    id TEXT PRIMARY KEY,
    seq INTEGER NOT NULL UNIQUE,
    observation TEXT NOT NULL UNIQUE,
    scope TEXT NOT NULL,
    state TEXT NOT NULL,
    order_json TEXT NOT NULL,
    tx_hash TEXT UNIQUE,
    result_json TEXT
);
"""


class ExecutionStore:
    """An execution database belongs to one contract and has its own position journal."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(SCHEMA)

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _read(row):
        result = dict(row)
        result["order"] = json.loads(result.pop("order_json"))
        result["result"] = json.loads(result.pop("result_json") or "null")
        return result

    def orders(self):
        with self._connection() as db:
            return [self._read(row) for row in db.execute("SELECT * FROM dex_orders ORDER BY seq")]

    def status(self):
        orders = self.orders()
        position = None
        for row in orders:
            if row["state"] != "FILLED":
                continue
            if row["order"]["buy_base"]:
                position = {
                    "execution_id": row["id"],
                    "base_raw": row["result"]["amount_out"],
                    "cost_quote_raw": row["order"]["amount_in"],
                    "opened_at": row["result"]["timestamp"],
                }
            else:
                position = None
        pending = next((row for row in orders if row["state"] in BLOCKING), None)
        return {"scope": orders[0]["scope"] if orders else None, "position": position,
                "pending": pending, "orders": orders, "revision": len(orders)}

    def reserve(self, order, revision):
        # Exclusive reservation precedes the only send attempt, even if its outcome is unknown.
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT scope,state,observation FROM dex_orders").fetchall()
            if (len(existing) != revision
                    or any(row["state"] in BLOCKING or row["scope"] != order["scope"]
                           or row["observation"] == order["observation"] for row in existing)):
                return False
            db.execute("INSERT INTO dex_orders VALUES(?,?,?,?,?,?,NULL,NULL)",
                       (order["id"], revision + 1, order["observation"], order["scope"],
                        "SUBMITTING", canonical(order)))
            return True

    def set_state(self, execution_id, state, *, tx_hash=None, result=None):
        with self._connection() as db:
            locked = db.execute(
                "UPDATE dex_orders SET state=?, tx_hash=coalesce(?,tx_hash), result_json=? "
                "WHERE id=? AND state IN ('SUBMITTING','UNKNOWN','PENDING') "
                "AND (tx_hash IS NULL OR ? IS NULL OR tx_hash=?)",
                (state, tx_hash, canonical(result) if result is not None else None,
                 execution_id, tx_hash, tx_hash),
            )
            return locked.rowcount == 1
