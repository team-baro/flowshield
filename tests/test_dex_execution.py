import shutil
import socket
import subprocess
import time
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from eth_abi import encode

from flowshield.config import Config, canonical
from flowshield.dex_execution import ExecutionPolicy, ExecutionStore, Executor, RpcTransport
from flowshield.dex_execution.__main__ import read_observations
from flowshield.dex_execution.rpc import RpcError
from flowshield.market import Observation, call_data, now_ms

REPO = Path(__file__).resolve().parents[1]
D = Decimal


def fixture_observation(block, recorded):
    return Observation(recorded, block=block, book_id=block, quantity=D(100), midpoint=D("0.1"),
                       dex_buy=D(10), dex_sell=D(9), cex_buy=D(12), cex_sell=D(11))


class TransportDouble:
    chain_id = 177
    contract = "0x" + "01" * 20
    operator = "0x" + "02" * 20
    allow_local_submit = False

    def __init__(self):
        self.fail_after_submit = False
        self.sent = []
        self.quoted = 5000
        self.receipt = None
        self.tx_hash = "0x" + "a1" * 32
        self.tx_found = False

    def checked_chain(self):
        pass

    def block(self, tag="latest"):
        return {"timestamp": hex(now_ms() // 1000), "number": "0xb", "hash": "test"}

    def validate(self, policy, block):
        pass

    def quote(self, policy, buy_base, amount, block):
        return self.quoted

    def preflight(self, order):
        return self.quoted

    def submit(self, order):
        self.sent.append(order)
        if self.fail_after_submit:
            raise RpcError("connection lost after send")
        return self.tx_hash

    def recover_hash(self, order, latest):
        return self.tx_hash if self.tx_found else None

    def matching_transaction(self, order, tx_hash):
        return self.tx_found and tx_hash == self.tx_hash

    def settlement(self, order, tx_hash, confirmations):
        return self.receipt


def policy_for(config, **options):
    return ExecutionPolicy.model_validate(dict(
        router=config.router, base=config.base_token, quote=config.quote_token, quoter=config.quoter,
        treasury="0x" + "03" * 20, fee=config.pool_fee, quote_decimals=config.quote_decimals,
        entry_quote_raw=1_000_000, max_base_raw=10_000, max_daily_loss_quote_raw=2_000_000,
    ) | options)


@pytest.fixture
def execution(tmp_path):
    config = Config.load(REPO / "config/paper-v0.2.yaml")
    return ExecutionStore(tmp_path / "state.sqlite3"), TransportDouble(), policy_for(config), config


def cycle(executor, observation_id="market/2"):
    stamp = now_ms()
    return executor.cycle(observation_id, fixture_observation(2, stamp),
                          previous=fixture_observation(1, stamp - 5000))


def test_default_only_simulates_and_requires_recheck(execution):
    store, transport, policy, config = execution
    runner = Executor(store, transport, policy, config)
    assert runner.cycle("market/1", fixture_observation(1, now_ms()))["state"] == "ENTRY_RECHECK_REQUIRED"
    preview = cycle(runner)
    assert preview["state"] == "SIMULATED"
    assert preview["order"]["min_out"] == 4985
    assert store.orders() == []
    assert transport.sent == []


def test_uncertain_submission_survives_restart_and_reconciles_without_resend(execution):
    store, transport, policy, config = execution
    transport.allow_local_submit = True
    transport.chain_id = 31337
    config = config.model_copy(update={"chain_id": 31337})
    transport.fail_after_submit = True
    assert cycle(Executor(store, transport, policy, config))["state"] == "UNKNOWN"
    restarted = Executor(ExecutionStore(store.path), transport, policy, config)
    assert cycle(restarted, "market/3")["state"] == "UNRESOLVED"
    transport.tx_found = True
    assert restarted.reconcile()["state"] == "PENDING"
    transport.receipt = "FILLED", {"amount_out": 4985, "timestamp": now_ms() // 1000}
    assert restarted.reconcile()["state"] == "FILLED"
    assert restarted.store.status()["position"]["base_raw"] == 4985
    assert cycle(restarted)["state"] == "OBSERVATION_ALREADY_USED"
    assert len(transport.sent) == 1


def test_missing_price_stale_observation_and_daily_limit(execution):
    store, transport, policy, config = execution
    constrained = policy.model_copy(update={"max_daily_loss_quote_raw": 999_999})
    runner = Executor(store, transport, constrained, config)
    assert cycle(runner)["state"] == "DAILY_LOSS_LIMIT"
    stamp = now_ms() - 6000
    assert runner.cycle("market/2", fixture_observation(2, stamp),
                        previous=fixture_observation(1, stamp - 5000))["state"] == "ENTRY_SIGNAL_MISSING"
    assert runner.cycle("market/2", Observation(now_ms(), block=2, book_id=2))["state"] == "ENTRY_SIGNAL_MISSING"


def test_cli_reads_observation_export_with_session_header(tmp_path):
    location = tmp_path / "observations.jsonl"
    stamp = now_ms()
    first = fixture_observation(1, stamp - 5000)
    last = fixture_observation(2, stamp)
    rows = [{"type": "session", "config": {}}, asdict(first), asdict(last)]
    location.write_text("\n".join(map(canonical, rows)))
    assert read_observations(location) == (last, first)


def test_local_submit_rejects_public_rpc_and_chain():
    address = "0x" + "01" * 20
    with pytest.raises(ValueError, match="loopback"):
        RpcTransport("https://mainnet.hsk.xyz", 177, address, address, allow_local_submit=True)
    with pytest.raises(ValueError, match="loopback"):
        RpcTransport("http://127.0.0.1:8545", 177, address, address, allow_local_submit=True)
    transport = RpcTransport("https://mainnet.hsk.xyz", 177, address, address)
    try:
        with pytest.raises(ValueError, match="Unsupported read method"):
            transport.rpc("eth_sendRawTransaction", ["0x"])
    finally:
        transport.close()


@pytest.fixture
def local_anvil():
    if not (shutil.which("anvil") and shutil.which("forge")):
        pytest.skip("Foundry is required for the local contract integration test")
    with socket.socket() as socket_pool:
        socket_pool.bind(("127.0.0.1", 0))
        port = socket_pool.getsockname()[1]
    process = subprocess.Popen(["anvil", "--host", "127.0.0.1", "--port", str(port), "--silent"],
                               stderr=subprocess.PIPE, stdout=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(30):
            try:
                response = httpx.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []},
                                      timeout=1, trust_env=False)
                if response.json().get("result") == "0x7a69":
                    yield url
                    return
            except httpx.ConnectError:
                time.sleep(0.1)
        pytest.fail("Local Anvil did not start")
    finally:
        process.terminate()
        process.communicate(timeout=5)


def test_contract_simulate_submit_and_close_on_local_anvil(local_anvil, tmp_path):
    with httpx.Client(timeout=5, trust_env=False) as setup_client:
        def rpc(method, params):
            response = setup_client.post(local_anvil, json={"jsonrpc": "2.0", "id": 1,
                                                             "method": method, "params": params})
            response.raise_for_status()
            body = response.json()
            assert "error" not in body, body
            return body["result"]

        owner, operator, treasury, quoter, *_ = rpc("eth_accounts", [])

        def wait_for_receipt(tx_hash):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                receipt = rpc("eth_getTransactionReceipt", [tx_hash])
                if receipt is not None:
                    assert receipt["status"] == "0x1", receipt
                    return receipt
                time.sleep(0.02)
            pytest.fail(f"Local Anvil did not mine transaction {tx_hash}")

        def send(sender, to=None, data="0x"):
            request = {"from": sender, "data": data}
            if to:
                request["to"] = to
            tx_hash = rpc("eth_sendTransaction", [request])
            return wait_for_receipt(tx_hash)

        def deploy(name, additional=""):
            bytecode = subprocess.check_output(["forge", "inspect", name, "bytecode"],
                                               cwd=REPO, text=True).strip()
            return send(owner, data=bytecode + additional)["contractAddress"]

        base = deploy("TestToken")
        quote = deploy("TestToken")
        router = deploy("TestRouter")
        params = ("uint256", "address", "address", "address", "uint24", "address", "address", "address",
                  "uint256", "uint256")
        values = (31337, router, base, quote, 3000, treasury, owner, operator, 10000, 1000000)
        contract = deploy("FlowShieldExecutor", encode(params, values).hex())
        send(owner, quote, call_data("mint(address,uint256)", ("address", "uint256"), (treasury, 2000000)))
        for token, max_input in ((quote, 1000000), (base, 10000)):
            send(treasury, token, call_data("approve(address,uint256)", ("address", "uint256"),
                                           (contract, max_input)))
        send(owner, contract, call_data("setPaused(bool)", ("bool",), (False,)))

        def quote_constant(value):
            code = "7f" + f"{value:064x}" + "60005260806000f3"
            rpc("anvil_setCode", [quoter, "0x" + code])

        quote_constant(5000)
        config = Config.load(REPO / "config/paper-v0.2.yaml").model_copy(update={
            "chain_id": 31337, "rpc": local_anvil, "base_token": base, "quote_token": quote,
            "router": router, "quoter": quoter,
        })
        policy = policy_for(config, treasury=treasury, confirmations=2)
        store = ExecutionStore(tmp_path / "live-local.sqlite3")
        client = RpcTransport(local_anvil, 31337, contract, operator)
        try:
            assert cycle(Executor(store, client, policy, config))["state"] == "SIMULATED"
            assert not store.orders()
        finally:
            client.close()

        client = RpcTransport(local_anvil, 31337, contract, operator, allow_local_submit=True)
        try:
            runner = Executor(store, client, policy, config)
            entry = cycle(runner)
            assert entry["state"] == "PENDING", entry
            wait_for_receipt(entry["tx_hash"])
            assert runner.reconcile()["state"] == "PENDING"
            rpc("evm_mine", [])
            fill = runner.reconcile()
            assert fill["state"] == "FILLED", fill
            assert fill["result"]["amount_out"] == 4985
            assert store.status()["position"]["base_raw"] == 4985

            quote_constant(950000)
            exiting = cycle(runner, "market/3")
            assert exiting["state"] == "PENDING", exiting
            assert exiting["order"]["reason"] == "STOP_LOSS"
            wait_for_receipt(exiting["tx_hash"])
            rpc("evm_mine", [])
            close = runner.reconcile()
            assert close["state"] == "FILLED", close
            assert close["result"]["gross_pnl_quote_raw"] == -52850
            assert store.status()["position"] is None
        finally:
            client.close()
