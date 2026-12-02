"""Probe HSKSwap and deploy one paused executor on HashKey testnet (chain 133)."""

import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from eth_abi import encode
from eth_utils import keccak

from .market import call_data, unpack
from .v3_network import TESTNET

FEE = 3000
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
ROOT = Path(__file__).resolve().parent.parent


def address(value):
    if not ADDRESS.fullmatch(value) or int(value[2:], 16) == 0:
        raise argparse.ArgumentTypeError("Specify a nonzero EVM address")
    return value.lower()


def rpc_client(client):
    def request(method, params):
        response = client.post(
            TESTNET.rpc_url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        )
        response.raise_for_status()
        reply = response.json()
        if reply.get("id") != 1 or "result" not in reply or reply.get("error"):
            error = reply.get("error") or {}
            raise ValueError(f"{method} failed: {str(error.get('message', 'unexpected reply'))[:160]}")
        return reply["result"]

    return request


def pinned_block(rpc):
    if TESTNET.chain_id != 133 or int(rpc("eth_chainId", []), 16) != 133:
        raise ValueError("Expected HashKey testnet chain 133")
    return rpc("eth_getBlockByNumber", ["latest", False])


def unchanged(rpc, block):
    reread = rpc("eth_getBlockByNumber", [block["number"], False])
    if not reread or reread["hash"] != block["hash"]:
        raise ValueError("The pinned block changed. Retry on a canonical block.")


def probe(rpc, asset, block):
    base, pool, decimals = TESTNET.assets[asset]
    quote = TESTNET.usdt

    def read(target, signature, returns, types=(), args=()):
        data = call_data(signature, types, args)
        return unpack(rpc("eth_call", [{"to": target, "data": data}, block["number"]]), *returns)

    for contract in (TESTNET.router, TESTNET.factory, TESTNET.quoter, pool, base, quote):
        if rpc("eth_getCode", [contract, block["number"]]) in ("0x", "0x0"):
            raise ValueError("Missing testnet contract code")
    contract_factory = [
        read(c, "factory()", ["address"])[0].lower() for c in (TESTNET.router, TESTNET.quoter, pool)
    ]
    (pool_from_factory,) = read(
        TESTNET.factory,
        "getPool(address,address,uint24)",
        ["address"],
        ["address", "address", "uint24"],
        [base, quote, FEE],
    )
    token_pair = {read(pool, sig, ["address"])[0].lower() for sig in ("token0()", "token1()")}
    precision = [read(token, "decimals()", ["uint8"])[0] for token in (base, quote)]
    if (
        any(value != TESTNET.factory.lower() for value in contract_factory)
        or pool_from_factory.lower() != pool.lower()
        or token_pair != {base.lower(), quote.lower()}
        or precision != [decimals, 6]
        or read(pool, "fee()", ["uint24"])[0] != FEE
    ):
        raise ValueError("Pinned testnet pool or token identity differs")
    (liquidity,) = read(pool, "liquidity()", ["uint128"])
    params = "(address,address,uint256,uint24,uint160)"

    def price(function, token_in, token_out, amount):
        values = read(
            TESTNET.quoter,
            function + "(" + params + ")",
            ["uint256", "uint160", "uint32", "uint256"],
            [params],
            [(token_in, token_out, amount, FEE, 0)],
        )
        return values[0]

    lot = price("quoteExactInputSingle", quote, base, 25_000_000)
    if liquidity <= 0 or lot <= 0:
        raise ValueError("Testnet pool has no executable liquidity")
    buy = price("quoteExactOutputSingle", quote, base, lot)
    sell = price("quoteExactInputSingle", base, quote, lot)
    if min(buy, sell) <= 0:
        raise ValueError("Testnet quotes are empty")
    unchanged(rpc, block)
    return dict(
        network="testnet",
        chain_id=133,
        block=int(block["number"], 16),
        block_hash=block["hash"],
        asset=asset,
        pool=pool,
        base=base,
        quote=quote,
        fee=FEE,
        liquidity=str(liquidity),
        base_decimals=decimals,
        quote_decimals=6,
        base_lot_raw=str(lot),
        buy_quote_raw=str(buy),
        sell_quote_raw=str(sell),
    )


def creation(args, bytecode):
    owner = args.owner or args.deployer
    operator = args.operator or args.deployer
    treasury = args.treasury or args.deployer
    if not 1 <= args.max_base_raw < 2**256 or not 1 <= args.max_quote_raw <= 101_000_000:
        raise ValueError("Set a positive base cap and a quote cap of at most 101000000 raw tUSDT")
    args_raw = encode(
        [
            "uint256",
            "address",
            "address",
            "address",
            "uint24",
            "address",
            "address",
            "address",
            "uint256",
            "uint256",
        ],
        [
            133,
            TESTNET.router,
            TESTNET.assets[args.asset][0],
            TESTNET.usdt,
            FEE,
            treasury,
            owner,
            operator,
            args.max_base_raw,
            args.max_quote_raw,
        ],
    )
    if not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})+", bytecode):
        raise ValueError("Invalid local creation bytecode")
    return {"from": args.deployer, "data": bytecode + args_raw.hex()}


def command_output(argv):
    result = subprocess.run(
        argv,
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=90,
        env={k: os.environ[k] for k in ("PATH", "HOME")},
    )
    if result.returncode:
        raise ValueError(
            f"{argv[0]} {argv[1]} failed. Check the local toolchain or keystore configuration."
        )
    return result.stdout.strip()


def digest(data):
    return "0x" + keccak(hexstr=data).hex()


def simulate(rpc, args, tx, block):
    market = probe(rpc, args.asset, block)
    runtime = rpc("eth_call", [tx, block["number"]])
    if not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})+", runtime):
        raise ValueError("Constructor simulation returned no runtime")
    gas = int(rpc("eth_estimateGas", [tx, block["number"]]), 16)
    if gas <= 0:
        raise ValueError("Invalid deployment gas estimate")
    unchanged(rpc, block)
    return market | {
        "state": "SIMULATED",
        "runtime_hash": digest(runtime),
        "estimated_gas": gas,
        "treasury": args.treasury or args.deployer,
        "owner": args.owner or args.deployer,
        "operator": args.operator or args.deployer,
        "cap_quote_raw": args.max_quote_raw,
        "rpc_url": TESTNET.rpc_url,
    }


def protected(path):
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("Use absolute owner-only files for the encrypted keystore and its password")
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Use absolute owner-only files for the encrypted keystore and its password")


def deploy(rpc, args, tx, block):
    path = args.record
    protected(args.keystore)
    protected(args.password_file)
    if not 1 <= args.max_deploy_fee_wei <= 10**18:
        raise ValueError("Set a positive test HSK fee budget of at most one HSK")
    if (
        not path.is_absolute()
        or path.resolve() in (args.keystore.resolve(), args.password_file.resolve())
        or path.parent.stat().st_mode & 0o022
    ):
        raise ValueError("Choose a distinct record in a private operator directory")
    lock = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock, "r+") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Use a private regular file for the deployment lock")
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.is_symlink():
            raise ValueError("A deployment record must be a regular private file")
        if path.exists():
            protected(path)
            entry = json.loads(path.read_text())
            if (
                entry["chain_id"] != 133
                or entry["sender"] != args.deployer
                or entry["init_hash"] != digest(tx["data"])
                or entry["transaction_hash"] != digest(entry["signed"])
                or entry["max_fee_wei"] > args.max_deploy_fee_wei
            ):
                raise ValueError("Existing deployment record differs from this request")
        else:
            simulation = simulate(rpc, args, tx, block)
            units = simulation["estimated_gas"] * 12 // 10
            price = int(rpc("eth_gasPrice", []), 16)
            cost = units * price
            if (
                not 0 < cost <= args.max_deploy_fee_wei
                or int(rpc("eth_getBalance", [args.deployer, "pending"]), 16) < cost
            ):
                raise ValueError("Insufficient test HSK or deployment exceeds the chosen fee budget")
            nonce = int(rpc("eth_getTransactionCount", [args.deployer, "pending"]), 16)
            signed = command_output(
                [
                    "cast",
                    "mktx",
                    "--from",
                    args.deployer,
                    "--chain",
                    "133",
                    "--rpc-url",
                    TESTNET.rpc_url,
                    "--legacy",
                    "--gas-limit",
                    str(units),
                    "--gas-price",
                    str(price),
                    "--nonce",
                    str(nonce),
                    "--keystore",
                    str(args.keystore),
                    "--password-file",
                    str(args.password_file),
                    "--create",
                    tx["data"],
                ]
            )
            if not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})+", signed):
                raise ValueError("Signing failed")
            entry = {
                "chain_id": 133,
                "sender": args.deployer,
                "init_hash": digest(tx["data"]),
                "signed": signed,
                "transaction_hash": digest(signed),
                "max_fee_wei": cost,
                "simulation": simulation,
            }
            # Only start the broadcast after the signed transaction is durably available for recovery.
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as record:
                try:
                    json.dump(entry, record)
                    record.flush()
                    os.fsync(record.fileno())
                    os.link(record.name, path)
                finally:
                    os.unlink(record.name)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        tx_hash = entry["transaction_hash"]
        if rpc("eth_getTransactionByHash", [tx_hash]) is None:
            pinned_block(rpc)
            if rpc("eth_sendRawTransaction", [entry["signed"]]) != tx_hash:
                raise ValueError("Node transaction hash differs from signed record")
        for _ in range(45):
            receipt = rpc("eth_getTransactionReceipt", [tx_hash])
            if receipt and int(rpc("eth_blockNumber", []), 16) >= int(receipt["blockNumber"], 16) + 2:
                return confirmed(rpc, args, entry, receipt)
            time.sleep(2)
        return {"state": "PENDING", "chain_id": 133, "deployment_tx": tx_hash, "record": str(path)}


def confirmed(rpc, args, entry, receipt):
    if (
        receipt.get("transactionHash") != entry["transaction_hash"]
        or int(receipt["status"], 16) != 1
        or receipt["from"].lower() != args.deployer
        or receipt.get("to") is not None
    ):
        raise ValueError("Deployment receipt does not confirm contract creation")
    contract = address(receipt["contractAddress"])
    number, block_hash = receipt["blockNumber"], receipt["blockHash"]
    code = rpc("eth_getCode", [contract, number])
    if digest(code) != entry["simulation"]["runtime_hash"]:
        raise ValueError("Deployed runtime differs from the simulated constructor")
    for signature, expected, type_ in (("chainId()", 133, "uint256"), ("paused()", True, "bool")):
        output = rpc("eth_call", [{"to": contract, "data": call_data(signature)}, number])
        if unpack(output, type_)[0] != expected:
            raise ValueError("Deployed executor has unexpected chain or pause state")
    unchanged(rpc, {"number": number, "hash": block_hash})
    fields = {
        k: entry["simulation"][k]
        for k in ("asset", "runtime_hash", "owner", "treasury", "operator", "cap_quote_raw", "rpc_url")
    }
    fields.update(contract=contract, deployment_tx=entry["transaction_hash"])
    return entry["simulation"] | {
        "state": "CONFIRMED",
        "contract": contract,
        "deployment_tx": entry["transaction_hash"],
        "deployment_block": int(number, 16),
        "deployment_block_hash": block_hash,
        "operator_config_fields": fields,
        "explorer": "https://testnet-explorer.hskchain.net/tx/" + entry["transaction_hash"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("probe", "simulate", "deploy"):
        p = sub.add_parser(name)
        p.add_argument("--asset", choices=("ETH", "BTC"), required=True)
        if name != "probe":
            p.add_argument("--deployer", required=True, type=address)
            for role in ("treasury", "owner", "operator"):
                p.add_argument("--" + role, type=address)
            p.add_argument("--max-base-raw", type=int, required=True)
            p.add_argument("--max-quote-raw", type=int, required=True)
        if name == "deploy":
            p.add_argument("--confirm-testnet", action="store_true", required=True)
            p.add_argument("--keystore", required=True, type=Path)
            p.add_argument("--password-file", required=True, type=Path)
            p.add_argument("--record", required=True, type=Path)
            p.add_argument("--max-deploy-fee-wei", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        with httpx.Client(
            timeout=12, trust_env=False, headers={"User-Agent": "FlowShield/testnet-setup"}
        ) as client:
            rpc = rpc_client(client)
            block = pinned_block(rpc)
            if args.command == "probe":
                result = probe(rpc, args.asset, block)
            else:
                bytecode = command_output(
                    [
                        "forge",
                        "inspect",
                        "contracts/FlowShieldExecutor.sol:FlowShieldExecutor",
                        "bytecode",
                    ]
                )
                tx = creation(args, bytecode)
                if args.command == "simulate":
                    result = simulate(rpc, args, tx, block)
                else:
                    result = deploy(rpc, args, tx, block)
        print(json.dumps(result, indent=2))
        return 0 if result.get("state") != "PENDING" else 2
    except (
        OSError,
        RuntimeError,
        ValueError,
        httpx.HTTPError,
        subprocess.TimeoutExpired,
        KeyError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
