"""Durable limits for a private, explicitly funded operator window."""

import json
import re
import time
from pathlib import Path

from .dex_execution.rpc import RpcError
from .market import MarketError, now_ms
from .v3_live_venues import VenueError

FINAL_STATES = ("SETTLED", "REVERTED", "ABORTED")


def open_window(db, cfg, args, now):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.watch_id):
        raise ValueError("Use a short alphanumeric watch ID")
    paper = Path(args.paper_db).resolve(strict=True)
    if paper.samefile(cfg.journal):
        raise ValueError("Separate PAPER and funded journals are required")
    policy = {
        k: getattr(cfg, k)
        for k in (
            "cap_quote_raw",
            "max_loss_usdt",
            "cooldown_seconds",
            "max_gas_wei",
            "confirmations",
            "hsk_usdt_upper_bound",
            "rpc_url",
        )
    }
    binding = json.dumps(
        dict(
            identity=cfg.identity(),
            policy=policy,
            paper_db=str(paper),
            session=args.session,
            duration=args.duration_seconds,
            attempts=args.max_new_plans,
        ),
        sort_keys=True,
    )
    db.executescript("""
        CREATE TABLE IF NOT EXISTS live_watch(
            id TEXT PRIMARY KEY, binding TEXT NOT NULL, expires_ms INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS live_admission(
            plan_id TEXT PRIMARY KEY, watch_id TEXT NOT NULL, request TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS live_admission_watch ON live_admission(watch_id);
    """)
    with db:
        db.execute(
            "INSERT OR IGNORE INTO live_watch VALUES(?,?,?)",
            (args.watch_id, binding, now + args.duration_seconds * 1000),
        )
    saved, expires = db.execute(
        "SELECT binding,expires_ms FROM live_watch WHERE id=?", (args.watch_id,)
    ).fetchone()
    if saved != binding:
        raise VenueError("WATCH_AUTHORIZATION_MISMATCH")
    return expires


def supervise(
    db,
    cfg,
    args,
    identify,
    read,
    dispatch,
    recover,
    abort,
    *,
    clock=now_ms,
    monotonic=time.monotonic,
    sleep=time.sleep,
    notify=None,
    eligible=None,
):
    """Caller holds the journal lock for the entire window, including venue calls."""
    if not args.confirm_funded:
        raise VenueError("EXPLICIT_FUNDED_CONFIRMATION_REQUIRED")
    expires = open_window(db, cfg, args, clock())
    end = monotonic() + max(0, min(args.duration_seconds, (expires - clock()) / 1000))

    def remaining():
        return min(end - monotonic(), (expires - clock()) / 1000)

    def check_deadline():
        if remaining() <= 0:
            raise VenueError("WATCH_DEADLINE")

    def result(state, reason, **extra):
        (used,) = db.execute(
            "SELECT COUNT(*) FROM live_admission WHERE watch_id=?", (args.watch_id,)
        ).fetchone()
        return dict(
            state=state,
            reason=reason,
            watch_id=args.watch_id,
            attempts_used=used,
            expires_ms=expires,
            **extra,
        )

    while True:
        rows = db.execute("""
            SELECT p.data,a.watch_id,a.request FROM live_plan p
            LEFT JOIN live_admission a ON p.id=a.plan_id
            WHERE p.state NOT IN ('SETTLED','REVERTED','ABORTED') LIMIT 2
        """).fetchall()
        if rows:
            raw, owner, request = rows[0]
            plan = json.loads(raw)
            src = plan.get("selected_candidate", {})
            if (
                len(rows) != 1
                or owner != args.watch_id
                or plan["identity"] != cfg.identity()
                or src.get("session") != args.session
                or request != "ai-" + str(src.get("paper_plan"))
                or identify(request) != plan["id"]
            ):
                return result("NEEDS_OPERATOR", "UNRELATED_UNRESOLVED_LIVE_PLAN", plan_id=plan["id"])
            detail = dict(operator_intent=request, plan_state=plan["state"])
            if plan["state"] == "PREPARED":
                abort(plan)
                continue
            if plan["state"] not in ("DEX_PENDING", "HEDGE_PENDING", "CEX_UNKNOWN"):
                return result("NEEDS_OPERATOR", plan["reason"], **detail)
            if remaining() <= 0:
                return result("NEEDS_OPERATOR", "WATCH_DEADLINE_WITH_OPEN_INTENT", **detail)
            try:
                recover(plan)
            except (MarketError, VenueError, RpcError, OSError) as exc:
                # Venue writes persist the ID before submission. No fresh order on uncertain delivery.
                return result(
                    "NEEDS_OPERATOR",
                    "RECOVERY_REQUIRES_RETRY",
                    operator_intent=request,
                    error=type(exc).__name__,
                    plan_state=plan["state"],
                )
            overdue = (plan["state"] == "DEX_PENDING" and plan.get("reconciliation_overdue")) or (
                plan["state"] == "CEX_UNKNOWN" and plan["attempts"][-1].get("reconciliation_overdue")
            )
            if overdue:
                return result(
                    "NEEDS_OPERATOR", plan["reason"], operator_intent=request, plan_state=plan["state"]
                )
            if plan.get("stop_loss") and plan["state"] in FINAL_STATES:
                return result("STOPPED", "STOP_LOSS_COOLDOWN", operator_intent=request)
            if plan["state"] not in FINAL_STATES:
                sleep(min(0.25, max(0, remaining())))
            continue
        if remaining() <= 0:
            return result("COMPLETE", "WATCH_DEADLINE")
        summary = result("COMPLETE", "MAX_NEW_PLANS")
        if summary["attempts_used"] >= args.max_new_plans:
            return summary
        signal = read()
        if signal and eligible:
            try:
                eligible(signal)
            except VenueError as exc:
                if str(exc) != "OPERATOR_COOLDOWN":
                    return result("STOPPED", str(exc))
                signal = None
        if signal:
            request = "ai-" + signal["paper_plan"]
            plan_id = identify(request)
            if remaining() <= 0:
                return result("COMPLETE", "WATCH_DEADLINE")
            # Charge an admission before preflight. A crash or rejected entry cannot replay it.
            with db:
                admitted = db.execute(
                    """
                    INSERT OR IGNORE INTO live_admission(plan_id,watch_id,request)
                    SELECT ?,?,? WHERE NOT EXISTS(SELECT 1 FROM live_plan WHERE id=?)
                """,
                    (plan_id, args.watch_id, request, plan_id),
                ).rowcount
            if admitted:
                if notify:
                    notify(dict(watch_id=args.watch_id, operator_intent=request, session=args.session))
                try:
                    dispatch(request, signal, check_deadline)
                except (MarketError, VenueError, RpcError, OSError) as exc:
                    row = db.execute("SELECT state FROM live_plan WHERE id=?", (plan_id,)).fetchone()
                    if row and row[0] not in FINAL_STATES:
                        # The signed hash was journaled before a broadcast timeout. Recover that intent.
                        continue
                    if str(exc) in ("DAILY_LOSS_LIMIT", "STOP_LOSS_COOLDOWN"):
                        return result("STOPPED", str(exc), operator_intent=request)
                    if notify:
                        notify(
                            dict(
                                watch_id=args.watch_id,
                                operator_intent=request,
                                state="REJECTED",
                                reason=str(exc) if isinstance(exc, VenueError) else type(exc).__name__,
                            )
                        )
                continue
        sleep(min(0.5, max(0, remaining())))
