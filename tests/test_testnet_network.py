import json
import subprocess
import sys

import pytest
from flowshield.v3_live import Config
from flowshield.v3_market import NETWORK
from flowshield.v3_network import MAINNET, TESTNET


def test_default_and_testnet_operator_do_not_mix_endpoints_or_credentials():
    assert NETWORK is MAINNET
    assert TESTNET.chain_id == 133 and MAINNET.chain_id == 177
    assert {x for a in MAINNET.assets.values() for x in a[:2]}.isdisjoint(
        {x for a in TESTNET.assets.values() for x in a[:2]}
    )
    script = """
from flowshield import v3_network
v3_network.ACTIVE = v3_network.TESTNET
from flowshield import v3_live, v3_market, v3_live_venues, v3_live_signal
assert all(m.NETWORK is v3_network.TESTNET for m in (v3_live, v3_market, v3_live_venues))
assert v3_live_signal.SOURCE == v3_network.TESTNET.source
assert v3_live.NETWORK.credential_prefix == 'FLOWSHIELD_SIM'
assert '.sim.' in v3_market.WS_URL and '.sim.' in v3_market.REST_URL
"""
    subprocess.run([sys.executable, "-c", script], check=True)
    result = subprocess.run(
        [sys.executable, "-m", "flowshield.testnet", "operator", "--config", "unused", "watch", "--help"],
        capture_output=True, text=True, check=True,
    )
    assert "--confirm-testnet" in result.stdout and "--confirm-funded" not in result.stdout


def test_mainnet_rejects_explicit_testnet_configuration(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(dict(
        rpc_url=TESTNET.rpc_url, asset="ETH", contract="", deployment_tx="", runtime_hash="", operator="",
        treasury="", owner="", account_id="", journal=str(tmp_path / "testnet-journal.db"),
        cap_quote_raw=1, max_gas_wei=1, hsk_usdt_upper_bound="1",
    )))
    with pytest.raises(ValueError, match="selected HashKey RPC"):
        Config.load(path, require_signer=False)
