"""Seed the paper demo, replay immutable observations and supervise bounded live capture."""

import argparse
import fcntl
import hashlib
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from .v3_engine import V3Engine
from .v3_market import SCHEMA, capture, read_recording

DEMO_PATH = Path("config/v3-demo.jsonl")
FIXTURE = "hedge-lab-v1"
MAX_REPLAYS = 32
MAX_LIVE_SECONDS = 3600
LOG = logging.getLogger(__name__)
RUNNER_DDL = """
CREATE TABLE IF NOT EXISTS v3_run_inputs(
    session TEXT PRIMARY KEY, kind TEXT NOT NULL, inputs TEXT NOT NULL,
    digest TEXT NOT NULL, replay INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS v3_workers(
    session TEXT PRIMARY KEY, deadline REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
);
"""


def synthetic_frames():
    """Eight deterministic episodes, with independent prefunded accounts on each asset."""
    phases = (
        "warmup",
        "reverse",
        "partial",
        "dex_unknown",
        "hedge_unknown",
        "dex_revert",
        "replenish",
        "terminal",
    )
    for episode, scenario in enumerate(phases):
        buying = episode % 2 == 0
        for step in range(9):
            tick = episode * 9 + step
            for asset, price in (("ETH", Decimal(2000)), ("BTC", Decimal(50000))):
                at = 1760000000000 + tick * 6000
                # Two favorable observations, then neutral quotes so each new episode
                # has a clean proposal/recheck/hedge sequence for all delay policies.
                spread = (Decimal("-0.016") if buying else Decimal("0.016")) if step < 2 else Decimal(0)
                mark = price
                if scenario == "terminal" and asset == "ETH" and step >= 2:
                    mark = price * Decimal("1.18")
                bid, ask = mark * Decimal("0.99995"), mark * Decimal("1.00005")
                depth = Decimal(100)
                if scenario == "partial" and step == 2:
                    depth = Decimal(10) / price
                book = {
                    "bids": [[str(bid), str(depth)]],
                    "asks": [[str(ask), str(depth)]],
                    "book_ms": at - 30,
                    "received_ms": at - 10,
                    "sequence": f"lab-{tick}",
                }
                quotes = []
                for n in (25, 50, 100):
                    q = Decimal(n) / price
                    if q <= depth:
                        quotes.append(
                            {
                                "notional": str(n),
                                "quantity": str(q),
                                "cex_buy": str(q * ask),
                                "cex_sell": str(q * bid),
                                "dex_buy": str(n * (1 + spread) * Decimal("1.0002")),
                                "dex_sell": str(n * (1 + spread) * Decimal("0.9998")),
                            }
                        )
                frame = dict(
                    schema=SCHEMA,
                    source="synthetic",
                    asset=asset,
                    recorded_ms=at,
                    block=1000 + tick,
                    block_ms=at - 400,
                    block_hash=f"fixture-block-{tick}",
                    fingerprint=f"fixture-{asset}-{tick}",
                    **book,
                    book_updates=[book],
                    error=None if quotes else "INSUFFICIENT_CEX_DEPTH",
                    quotes=quotes,
                )
                if scenario in ("dex_unknown", "dex_revert") and step == 1:
                    frame["fault"] = "dex_unknown"
                if scenario in ("dex_unknown", "dex_revert") and step == 2:
                    frame["resolution"] = "dex_confirmed" if scenario == "dex_unknown" else "dex_revert"
                if (scenario == "hedge_unknown" or (scenario == "terminal" and asset == "BTC")) and step == 2:
                    frame["fault"] = "hedge_unknown"
                if (scenario == "hedge_unknown" and step == 3) or (
                    scenario == "terminal" and asset == "BTC" and step == 8
                ):
                    frame["resolution"] = "hedge_unfilled"
                yield frame


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def file_digest(parts):
    # The capture reader verifies the actual byte prefix before yielding observations.
    return signature([json.loads(Path(str(p) + ".manifest.json").read_text())["sha256"] for p in parts])


def signature(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def stream(kind, parts):
    if kind == FIXTURE:
        yield from synthetic_frames()
        return
    observed = set()
    for path in parts:
        previous = observed.copy()
        for frame in read_recording(path):
            asset = frame["asset"]
            if asset in previous:
                frame = frame | {"book_gap": True}
                previous.remove(asset)
            observed.add(asset)
            yield frame


@contextmanager
def lock(engine, name, wait=True):
    path = engine.path.with_name(engine.path.name + "." + name + ".lock")
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise ValueError("Another run is starting. Try again shortly.") from exc
        with engine.connection() as db:
            db.executescript(RUNNER_DDL)
        yield


def ensure_session(engine, session, mode, source, settings=None):
    with engine.connection() as db:
        row = db.execute("SELECT mode,source,status FROM v3_sessions WHERE id=?", (session,)).fetchone()
    if row:
        if row["source"] != source or row["mode"] != mode:
            raise ValueError("Session already belongs to a different source.")
        return row["status"]
    engine.create(session, mode=mode, source=source, settings=settings)
    return "RUNNING"


def stored_paths(engine, parts):
    home = engine.path.resolve().parent
    result = []
    for item in parts:
        path = Path(item).resolve()
        if path == DEMO_PATH.resolve():
            result.append("bundle:v3-demo")
        elif path.is_relative_to(home):
            result.append("volume:" + str(path.relative_to(home)))
        else:
            raise ValueError("Store the recording on the ledger volume before replay.")
    return result


def restore_paths(engine, inputs):
    home = engine.path.resolve().parent
    result = []
    for item in json.loads(inputs):
        if item == "bundle:v3-demo":
            path = DEMO_PATH.resolve()
        elif item.startswith("volume:"):
            path = (home / item.removeprefix("volume:")).resolve()
            if not path.is_relative_to(home):
                raise ValueError("Invalid recording location.")
        else:
            # Earlier ledgers stored host paths. Relocate known recording and bundle layouts.
            old = Path(item)
            if old.name == DEMO_PATH.name and old.parent.name == "config":
                path = DEMO_PATH.resolve()
            elif "recordings" in old.parts:
                index = old.parts.index("recordings")
                path = (home / Path(*old.parts[index:])).resolve()
                if not path.is_relative_to(home):
                    raise ValueError("Invalid recording location.")
            else:
                path = old
        result.append(str(path))
    return result


def import_file(engine, path):
    # An imported replay should survive moving the ledger to another volume.
    archive = engine.path.resolve().parent / "imported-recordings"
    archive.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive) as tmp:
        copy = Path(tmp) / "capture.jsonl"
        manifest = Path(str(copy) + ".manifest.json")
        shutil.copyfile(str(path) + ".manifest.json", manifest)
        shutil.copyfile(path, copy)
        for _ in read_recording(copy):
            pass
        final = archive / (file_digest([copy]) + ".jsonl")
        os.replace(copy, final)
        os.replace(manifest, str(final) + ".manifest.json")
    return str(final)


def register(engine, session, kind, parts, digest, replay=False):
    with engine.connection() as db:
        db.execute(
            "INSERT OR IGNORE INTO v3_run_inputs VALUES(?,?,?,?,?)",
            (session, kind, canonical(stored_paths(engine, parts)), digest, int(replay)),
        )
        row = db.execute("SELECT digest,kind FROM v3_run_inputs WHERE session=?", (session,)).fetchone()
        if row["digest"] != digest or row["kind"] != kind:
            raise ValueError("The session already has different recorded inputs.")


def generate(engine, session, kind, parts, digest, settings=None, replay=False):
    source = "synthetic" if kind == FIXTURE else "recorded"
    register(engine, session, kind, parts, digest, replay)
    if ensure_session(engine, session, "REPLAY", source, settings) == "COMPLETE":
        return
    for frame in stream(kind, parts):
        engine.ingest(session, frame)
    engine.finish(session)


def seed_runs(engine):
    with lock(engine, "replay"):
        parts = [str(DEMO_PATH.resolve())]
        generate(engine, "market-replay", "depth-v3", parts, file_digest(parts))
        generate(engine, "hedge-lab", FIXTURE, [], signature(list(synthetic_frames())))


def replay_run(engine, session):
    with lock(engine, "replay", wait=False):
        with engine.connection() as db:
            stored = db.execute("SELECT * FROM v3_run_inputs WHERE session=?", (session,)).fetchone()
            if not stored:
                raise ValueError("This session has no sealed recording available.")
            row = engine.row(db, session)
            if row["status"] != "COMPLETE":
                raise ValueError("The source session is still running.")
            parts = restore_paths(engine, stored["inputs"])
            kind, digest = stored["kind"], stored["digest"]
            actual = signature(list(synthetic_frames())) if kind == FIXTURE else file_digest(parts)
            if actual != digest:
                raise ValueError("The source manifest changed.")
            settings = row["settings"]
            # Identical evidence and settings share the same replay, including concurrent retries.
            key = [session, row["version"], digest, settings]
            count = db.execute("SELECT COUNT(*) FROM v3_run_inputs WHERE replay=1").fetchone()[0]
            for revision in range(MAX_REPLAYS + 1):
                target = "replay-" + signature(key + [revision])[:20]
                cached = db.execute("SELECT version FROM v3_sessions WHERE id=?", (target,)).fetchone()
                if cached is None:
                    if count >= MAX_REPLAYS:
                        raise ValueError("The demo replay limit has been reached.")
                    break
                if cached["version"] == 1:
                    break
            else:
                raise ValueError("The demo replay limit has been reached.")
        generate(engine, target, kind, parts, digest, settings, replay=True)
        return engine.snapshot(target)


def paper_run(engine, session, seconds, interval):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", session):
        raise ValueError("Invalid session name")
    if not 1 <= seconds <= MAX_LIVE_SECONDS or not 1 <= interval <= 300:
        raise ValueError("Choose 1 to 3600 seconds and an interval of 1 to 300 seconds.")
    with lock(engine, "paper", wait=False):
        status = ensure_session(engine, session, "PAPER", "live")
        if status == "COMPLETE":
            return engine.snapshot(session)
        if status == "FAILED":
            raise ValueError("This capture failed. Start a new session to retry.")
        directory = engine.path.resolve().parent / "recordings" / session
        directory.mkdir(parents=True, exist_ok=True)
        parts = sorted(str(p)[: -len(".manifest.json")] for p in directory.glob("*.jsonl.manifest.json"))
        # Recovery only ingests checksummed data and the engine ignores previously committed timestamps.
        observed = set()
        quantities = {}
        for row in stream("depth-v3", parts):
            engine.ingest(session, row)
            observed.add(row["asset"])
            if sizes := row["raw"].get("base_quantities"):
                quantities[row["asset"]] = sizes
        with engine.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO v3_workers(session,deadline) VALUES(?,?)",
                (session, time.time() + seconds),
            )
            deadline, attempts = db.execute(
                "SELECT deadline,attempts FROM v3_workers WHERE session=?", (session,)
            ).fetchone()
        while time.time() < deadline and attempts < 5:
            attempts += 1
            with engine.connection() as db:
                db.execute("UPDATE v3_workers SET attempts=? WHERE session=?", (attempts, session))
            path = directory / f"{attempts:02}-{uuid4().hex}.jsonl"
            previous = observed.copy()

            def ingest(frame, previous=previous):
                if frame["asset"] in previous:
                    frame = frame | {"book_gap": True}
                    previous.remove(frame["asset"])
                observed.add(frame["asset"])
                if sizes := frame["raw"].get("base_quantities"):
                    quantities[frame["asset"]] = sizes
                engine.ingest(session, frame)

            try:
                capture(
                    path,
                    seconds=max(1, math.ceil(deadline - time.time())),
                    interval=interval,
                    on_frame=ingest,
                    initial_quantities=quantities,
                )
                break
            except sqlite3.Error:
                raise
            except Exception:
                LOG.exception("Capture attempt %s failed for %s", attempts, session)
                time.sleep(max(0, min(2**attempts, deadline - time.time())))
        parts = sorted(str(p)[: -len(".manifest.json")] for p in directory.glob("*.jsonl.manifest.json"))
        for row in stream("depth-v3", parts):
            engine.ingest(session, row)
            observed.add(row["asset"])
        if not observed:
            with engine.connection() as db:
                db.execute("UPDATE v3_sessions SET status='FAILED' WHERE id=?", (session,))
            raise RuntimeError("Paper capture ended without any verified observations.")
        register(engine, session, "depth-v3", parts, file_digest(parts))
        engine.finish(session)
        return engine.snapshot(session)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db", type=Path, default=Path(os.getenv("FLOWSHIELD_DB", "data/flowshield.sqlite3"))
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed")
    paper = sub.add_parser("paper")
    paper.add_argument("--session", required=True)
    paper.add_argument("--seconds", type=int, default=60)
    paper.add_argument("--interval", type=int, default=5)
    replay = sub.add_parser("replay")
    replay.add_argument("--session", required=True)
    replay.add_argument("--file", type=Path, help="Replay a checksummed v3 JSONL capture")
    args = parser.parse_args()
    engine = V3Engine(args.db)
    if args.command == "seed":
        seed_runs(engine)
        print("market-replay, hedge-lab")
        return
    if args.command == "paper":
        result = paper_run(engine, args.session, args.seconds, args.interval)
    elif args.file:
        with lock(engine, "replay"):
            parts = [import_file(engine, args.file)]
            generate(engine, args.session, "depth-v3", parts, file_digest(parts))
        result = engine.snapshot(args.session)
    else:
        result = replay_run(engine, args.session)
    print(json.dumps({k: result[k] for k in ("id", "source", "mode", "status")}))


if __name__ == "__main__":
    main()
