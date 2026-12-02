"""Private testnet entry point. Each invocation binds both venues before loading the trading modules."""
import argparse
import os
import sys
from pathlib import Path

from . import v3_network


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("paper", "operator", "export"))
    args = parser.parse_args(sys.argv[1:2])
    rest = sys.argv[2:]
    if any(mod.startswith(("flowshield.v3_market", "flowshield.v3_live")) for mod in sys.modules):
        raise RuntimeError("Start the testnet CLI in a separate process")
    v3_network.ACTIVE = v3_network.TESTNET
    if args.command == "export":
        from .v3_testnet_evidence import main as export_evidence
        return export_evidence(rest)
    if args.command == "operator":
        from .v3_live import main as operator
        return operator(rest)
    from .v3_engine import V3Engine
    from .v3_runner import paper_run
    collect = argparse.ArgumentParser(description="Collect SIM quotes into a separate testnet paper ledger")
    collect.add_argument("--db", type=Path, required=True)
    collect.add_argument("--session", required=True)
    collect.add_argument("--seconds", type=int, default=120)
    collect.add_argument("--interval", type=int, default=5)
    settings = collect.parse_args(rest)
    if not settings.db.name.startswith("testnet-"):
        collect.error("Choose a separate testnet- database")
    os.umask(0o077)
    result = paper_run(V3Engine(settings.db), settings.session, settings.seconds, settings.interval)
    print(result["id"], result["status"])


if __name__ == "__main__":
    main()
