from argparse import Namespace
from dataclasses import replace

import httpx
import pytest
from eth_abi import encode

from flowshield import testnet_setup as setup
from test_dex_execution import local_anvil  # noqa: F401

SENDER = "0x" + "1" * 40
BLOCK = {"number": "0x5", "hash": "0x" + "1" * 64}


def args(tmp_path):
    return Namespace(
        asset="ETH",
        deployer=SENDER,
        owner=None,
        operator=None,
        treasury=None,
        max_base_raw=10**17,
        max_quote_raw=26000000,
        max_deploy_fee_wei=10**17,
        keystore=tmp_path / "signer",
        password_file=tmp_path / "pw",
        record=tmp_path / "deploy.json",
    )


def test_wrong_network_or_unsafe_caps_rejected(tmp_path):
    with pytest.raises(ValueError, match="chain 133"):
        setup.pinned_block(lambda *items: "0xb1")
    a = args(tmp_path)
    a.max_quote_raw = 101000001
    with pytest.raises(ValueError, match="quote cap"):
        setup.creation(a, "0x01")


def test_pool_validation_and_read_only_quotes(monkeypatch):
    n = setup.TESTNET
    token, pool, decimals = n.assets["ETH"]
    selector = lambda name: setup.call_data(name)[:10]
    zero = False

    def rpc(method, values):
        if method == "eth_getBlockByNumber":
            return BLOCK
        if method == "eth_getCode":
            assert values[1] == BLOCK["number"]
            return "0x0123"
        assert method == "eth_call" and values[1] == BLOCK["number"]
        req = values[0]
        name, target = req["data"][:10], req["to"]
        if name == selector("factory()"):
            result = encode(["address"], [n.factory])
        elif name == selector("token0()"):
            result = encode(["address"], [token])
        elif name == selector("token1()"):
            result = encode(["address"], [n.usdt])
        elif name == selector("getPool(address,address,uint24)"):
            result = encode(["address"], [pool])
        elif name == selector("decimals()"):
            result = encode(["uint8"], [decimals if target == token else 6])
        elif name in (selector("fee()"), selector("liquidity()")):
            result = encode(["uint256"], [0 if zero else 3000])
        else:
            assert target == n.quoter
            result = encode(["uint256", "uint160", "uint32", "uint256"], [123, 123, 1, 10000])
        return "0x" + result.hex()

    assert setup.probe(rpc, "ETH", BLOCK)["base_lot_raw"] == "123"
    zero = True
    with pytest.raises(ValueError, match="identity"):
        setup.probe(rpc, "ETH", BLOCK)


def test_reorg_or_mismatched_receipt_rejected(tmp_path):
    with pytest.raises(ValueError, match="changed"):
        setup.unchanged(lambda *x: {"hash": "different"}, BLOCK)
    with pytest.raises(ValueError, match="receipt"):
        setup.confirmed(
            lambda *x: pytest.fail("must reject receipt before reads"),
            args(tmp_path),
            {"transaction_hash": "0xaa"},
            {"transactionHash": "0xbb"},
        )


def test_testnet_deployment_on_local_chain_133(tmp_path, local_anvil, monkeypatch):
    # Isolate signing, tx delivery and confirmation from the public networks. Pool validation is exercised above.
    a = args(tmp_path)
    a.password_file.write_text("local-test-only")
    a.password_file.chmod(0o600)
    setup.command_output(
        [
            "cast",
            "wallet",
            "new",
            str(tmp_path),
            a.keystore.name,
            "--unsafe-password",
            "local-test-only",
        ]
    )
    a.keystore.chmod(0o600)
    a.deployer = setup.command_output(
        [
            "cast",
            "wallet",
            "address",
            "--keystore",
            str(a.keystore),
            "--password-file",
            str(a.password_file),
        ]
    ).lower()
    monkeypatch.setattr(setup, "TESTNET", replace(setup.TESTNET, rpc_url=local_anvil))
    with httpx.Client(timeout=5, trust_env=False) as client:
        request = setup.rpc_client(client)
        request("anvil_setBalance", [a.deployer, hex(10**18)])
        sender = request("eth_accounts", [])[0]

        def local_contract(name):
            code = setup.command_output(["forge", "inspect", name, "bytecode"])
            tx = request("eth_sendTransaction", [{"from": sender, "data": code}])
            return request("eth_getTransactionReceipt", [tx])["contractAddress"]

        base, usdt, router = (
            local_contract("TestToken"),
            local_contract("TestToken"),
            local_contract("TestRouter"),
        )
        request("anvil_setChainId", [133])
        monkeypatch.setattr(
            setup,
            "TESTNET",
            replace(setup.TESTNET, usdt=usdt, router=router, assets={"ETH": (base, router, 18)}),
        )
        monkeypatch.setattr(setup, "probe", lambda *x: {"chain_id": 133, "asset": "ETH"})
        block = setup.pinned_block(request)
        tx = setup.creation(
            a, setup.command_output(["forge", "inspect", "FlowShieldExecutor", "bytecode"])
        )
        read = setup.simulate(request, a, tx, block)
        assert (
            read["state"] == "SIMULATED"
            and request("eth_getTransactionCount", [a.deployer, "pending"]) == "0x0"
        )
        broadcasts = []

        def mine(method, params):
            if method == "eth_sendRawTransaction":
                result = request(method, params)
                broadcasts.append(result)
                request("anvil_mine", ["0x2"])
                return result
            return request(method, params)

        report = setup.deploy(mine, a, tx, block)
        assert report["state"] == "CONFIRMED" and report["runtime_hash"] == read["runtime_hash"]
        assert len(broadcasts) == 1 and report["deployment_tx"] == broadcasts[0]
        assert setup.deploy(mine, a, tx, block) == report and len(broadcasts) == 1
        with pytest.raises(ValueError, match="differs"):
            setup.deploy(mine, a, tx | {"data": "0x21"}, block)
