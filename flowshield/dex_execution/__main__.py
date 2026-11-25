import argparse
import json
from pathlib import Path

from flowshield.config import Config, canonical
from flowshield.market import Observation

from . import ExecutionPolicy, ExecutionStore, Executor, RpcTransport


def read_observations(path):
    text = path.read_text()
    try:
        rows = json.loads(text)
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(rows, dict):
        rows = rows.get("observations", [rows])
    values = [Observation.from_json(row.get("payload", row)) for row in rows if row.get("type") != "session"]
    if not values:
        raise ValueError("Observation file is empty")
    return values[-1], values[-2] if len(values) > 1 else None


def main():
    parser = argparse.ArgumentParser(description="Inspect or simulate bounded FlowShield DEX execution")
    parser.add_argument("--db", type=Path, default=Path("data/dex-execution.sqlite3"))
    parser.add_argument("--config", type=Path, default=Path("config/paper-v0.2.yaml"))
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--contract")
    parser.add_argument("--operator")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("status")
    cycle = actions.add_parser("cycle")
    cycle.add_argument("observations", type=Path)
    cycle.add_argument("--observation-id", required=True)
    cycle.add_argument("--local-submit", action="store_true", help="Explicitly submit on a loopback Anvil node")
    reconcile = actions.add_parser("reconcile")
    reconcile.add_argument("--tx-hash")
    args = parser.parse_args()

    store = ExecutionStore(args.db)
    if args.action == "status":
        print(canonical(store.status()))
        return
    if not (args.policy and args.contract and args.operator):
        parser.error("--policy, --contract and --operator are required")
    try:
        config = Config.load(args.config)
        policy = ExecutionPolicy.model_validate_json(args.policy.read_text())
        transport = RpcTransport(config.rpc, config.chain_id, args.contract, args.operator,
                                 allow_local_submit=getattr(args, "local_submit", False))
        try:
            executor = Executor(store, transport, policy, config)
            if args.action == "cycle":
                observation, previous = read_observations(args.observations)
                state = executor.cycle(args.observation_id, observation, previous=previous)
            else:
                state = executor.reconcile(args.tx_hash)
            print(canonical(state))
        finally:
            transport.close()
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
