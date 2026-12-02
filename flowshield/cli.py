import argparse
import fcntl
import json
import sys
import time
from decimal import Decimal
from itertools import chain
from pathlib import Path
from uuid import uuid4

import httpx
import uvicorn

from .config import Config, canonical
from .demo import sample
from .ledger import Conflict, Ledger
from .market import Market, MarketError, Observation, historical_quality, now_ms

DEFAULT_DB = Path("data/flowshield.sqlite3")
DEFAULT_CONFIG = Path("config/paper-v0.2.yaml")


def collect(args, ledger):
    config = Config.load(args.config) if not args.resume else None
    if args.seconds is not None:
        if args.resume:
            raise ValueError("--seconds cannot replace a stored deadline when resuming")
        config = Config.model_validate(config.model_dump() | {"session_seconds": args.seconds})
    with ledger.path.with_suffix(".collector.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Conflict("같은 원장에서 이미 시장을 수집하고 있습니다.") from exc
        if args.resume:
            ledger.resume(args.session)
        else:
            ledger.create(args.session, config, "paper")
        row, config = ledger.snapshot(args.session)
        deadline = time.monotonic() + max(0, (row["deadline_ms"] - now_ms()) / 1000)
        print(f"Paper session {args.session}", flush=True)
        with httpx.Client(headers={"User-Agent": "FlowShield/0.2"}) as client:
            market = Market(config, client)
            try:
                ledger.setup_market(args.session, market.validate(deadline))
                while time.monotonic() < deadline:
                    started = time.monotonic()
                    row, config = ledger.snapshot(args.session)
                    if row["status"] != "RUNNING":
                        break
                    quantity = Decimal(row["quantity"]) if row["quantity"] is not None else None
                    obs = market.read(config, quantity, deadline)
                    if obs.error == "SESSION_DEADLINE":
                        break
                    event = ledger.append(args.session, obs, row["version"])
                    if event is not None:
                        print(f"observation {event} {obs.error or 'OK'}", flush=True)
                    time.sleep(max(0, min(started + config.poll_seconds, deadline) - time.monotonic()))
            except KeyboardInterrupt:
                ledger.finish(args.session, "INTERRUPTED", "INTERRUPTED")
                return
            except MarketError as exc:
                ledger.finish(args.session, "PAUSED", exc.code)
                raise
            except (ValueError, KeyError, TypeError) as exc:
                ledger.finish(args.session, "PAUSED", "SOURCE_MALFORMED")
                raise MarketError("SOURCE_MALFORMED") from exc
        row, _ = ledger.snapshot(args.session)
        if row["status"] == "RUNNING":
            ledger.finish(args.session)
        print(canonical(ledger.dashboard(args.session)["session"]))


def replay(args, ledger):
    source = None
    try:
        config = Config.load(args.config)
        market = {"quantity_precision": 0}
        if args.file:
            source = args.file.open()
            rows = (json.loads(line) for line in source if line.strip())
            head = next(rows, None)
            if head and head.get("type") == "session":
                config = Config.model_validate(head["config"])
                market = head["market"]
            elif head is not None:
                rows = chain([head], rows)
            mode = "replay"
        else:
            mode = "demo"
            rows = ({"payload": obs} for obs in sample())
        first = next(rows, None)
        if first is None:
            raise ValueError("Replay input is empty")
        first_payload = first.get("payload", first)
        stamp = first_payload["recorded_ms"] if mode == "replay" else first_payload.recorded_ms
        historical = getattr(args, "quality_profile", "as-recorded") == "historical-regression"
        if historical:
            market = market | {"quality_profile": "historical-regression"}
        ledger.create(args.session, config, mode, stamp)
        ledger.setup_market(args.session, market | {"source": mode})
        for item in chain([first], rows):
            payload = item.get("payload", item)
            obs = Observation.from_json(payload) if mode == "replay" else payload
            if "config" in item:
                ledger.set_replay_config(args.session, Config.model_validate(item["config"]), obs.recorded_ms)
            ledger.append(args.session, historical_quality(obs) if historical else obs)
            state, _ = ledger.snapshot(args.session)
            if state["status"] != "RUNNING":
                break
        if state["status"] == "RUNNING":
            ledger.finish(args.session)
    finally:
        if source:
            source.close()
    print(f"{mode} session {args.session}")


def export_observations(bundle):
    versions = {row["version"]: row["config"] for row in bundle["config_versions"]}
    version = bundle["config_versions"][0]["version"]
    yield {"type": "session", "config": versions[version], "market": bundle["session"]["market"]}
    for item in bundle["observations"]:
        result = {"payload": item["payload"]}
        if item["version"] != version:
            version = item["version"]
            result["config"] = versions[version]
        yield result


def main():
    parser = argparse.ArgumentParser(prog="flowshield")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    commands = parser.add_subparsers(dest="command", required=True)
    paper = commands.add_parser("paper", help="Collect HSKSwap and Gate public inputs")
    paper.add_argument("--session", default=f"paper-{uuid4().hex[:8]}")
    paper.add_argument("--seconds", type=int)
    paper.add_argument("--resume", action="store_true")
    replay_command = commands.add_parser("replay", help="Replay observation JSONL or the synthetic demo")
    replay_command.add_argument("--session", default=f"replay-{uuid4().hex[:8]}")
    replay_command.add_argument("--file", type=Path)
    replay_command.add_argument("--quality-profile", choices=("as-recorded", "historical-regression"),
                                default="as-recorded", help="Recheck original cross-venue and block/source skew on replay")
    export = commands.add_parser("export", help="Export a session and optionally its replay JSONL")
    export.add_argument("session")
    export.add_argument("--observations", action="store_true")
    serve = commands.add_parser("serve", help="Start the local dashboard")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    ledger = Ledger(args.db)
    try:
        if args.command == "paper":
            collect(args, ledger)
        elif args.command == "replay":
            replay(args, ledger)
        elif args.command == "export":
            bundle = ledger.export(args.session)
            if args.observations:
                for item in export_observations(bundle):
                    print(canonical(item))
            else:
                print(json.dumps(bundle, ensure_ascii=False, indent=2))
        else:
            from .web import create_app

            uvicorn.run(create_app(ledger), host="127.0.0.1", port=args.port)
    except (Conflict, MarketError, ValueError, KeyError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
