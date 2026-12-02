from copy import deepcopy
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient
from test_v3_funded_evidence import settlement  # noqa: F401 - offline reconciled pair fixture

from flowshield import v3_funded_evidence as funded, v3_funded_sync as sync
from flowshield import v3_testnet_evidence as sandbox, v3_testnet_status as status
from flowshield.ledger import Ledger
from flowshield.v3_live import locked_journal
from flowshield.v3_network import TESTNET
from flowshield.web import create_app


@pytest.fixture
def exported(settlement, monkeypatch):
    s = settlement
    cfg = replace(s.cfg, rpc_url=TESTNET.rpc_url)
    with pytest.raises(ValueError, match="testnet exporter"):
        sandbox.publish([cfg], s.path)
    monkeypatch.setattr(sandbox, "NETWORK", TESTNET)
    monkeypatch.setattr(funded, "NETWORK", TESTNET)
    monkeypatch.setenv("FLOWSHIELD_SIM_KEY", "sim-key")
    monkeypatch.setenv("FLOWSHIELD_SIM_SECRET", "sim-secret")
    monkeypatch.setenv("FLOWSHIELD_GLOBAL_KEY", "different-key")
    monkeypatch.setenv("FLOWSHIELD_GLOBAL_SECRET", "different-secret")

    class Dex(funded.FundedDex):
        def __init__(self, active):
            assert active.rpc_url == TESTNET.rpc_url

    class Spot(funded.GlobalSpot):
        def __init__(self, client, key, secret, account):
            assert (key, secret) == ("sim-key", "sim-secret")
            super().__init__(client, key, secret, account)
    monkeypatch.setattr(sandbox, "FundedDex", Dex)
    monkeypatch.setattr(sandbox, "GlobalSpot", Spot)
    sandbox.publish([cfg], s.path)
    assert s.calls == [("receipt", s.plan["tx_hash"]), ("deployment", hex(s.receipt["block"])),
                       ("authenticated_order_and_trades", s.plan["attempts"][0]["client_id"])]
    with pytest.raises(ValueError, match="mainnet"):
        funded.publish([cfg], s.path)
    return s, cfg


def test_export_requires_actual_matching_venues_and_preserves_prior_result(exported):
    s, cfg = exported
    original = s.path.read_bytes()
    assert b"private-" not in original and b"sim-secret" not in original
    doc = sandbox.SandboxPublication.model_validate_json(original)
    assert doc.trade.chain_id == doc.chain_id == 133 and doc.trade.cex_fills == 1
    assert doc.trade.transaction_hash == s.plan["tx_hash"]
    with pytest.raises(ValueError):
        funded.Publication.model_validate_json(original)
    s.hedge["fills"][0]["qty"] = "0.5"
    with pytest.raises(ValueError):
        sandbox.publish([cfg], s.path)
    assert s.path.read_bytes() == original
    with locked_journal(cfg.journal) as db:
        with db:
            db.execute("DELETE FROM live_plan WHERE state='SETTLED'")
    with pytest.raises(ValueError, match="No reconciled"):
        sandbox.publish([cfg], s.path)
    assert s.path.read_bytes() == original


def test_separate_upload_endpoint_tokens_files_and_public_pair(exported, monkeypatch):
    s, _ = exported
    main_file = s.path.parent / "mainnet.json"
    test_file = s.path.parent / "testnet.json"
    monkeypatch.setenv("FLOWSHIELD_FUNDED_RESULTS_FILE", str(main_file))
    monkeypatch.setenv(sandbox.RESULTS_ENV, str(test_file))
    monkeypatch.setenv(sync.TOKEN_ENV, "a" * 40)
    monkeypatch.setenv(sync.TESTNET_TOKEN_ENV, "b" * 40)
    gateway = {"Authorization": "Bearer " + "c" * 40}
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", "c" * 40)
    client = TestClient(create_app(Ledger(s.path.parent / "api.sqlite"), hosted=True), base_url="https://testserver")
    pub = sandbox.SandboxPublication.model_validate_json(s.path.read_bytes()).model_dump()
    main_token = {"Authorization": "Bearer " + "a" * 40}
    test_token = {"Authorization": "Bearer " + "b" * 40}
    assert client.put(sync.TESTNET_ENDPOINT, headers=main_token, json=pub).status_code == 401
    assert client.put(sync.ENDPOINT, headers=test_token, json=pub).status_code == 401
    assert client.put(sync.ENDPOINT, headers=main_token, json=pub).status_code == 422
    assert client.put(sync.TESTNET_ENDPOINT, headers=test_token, json={"status":"published", "as_of_ms":1, "trades":[]}).status_code == 422
    for field, wrong in (("chain_id", 177), ("venue", "HashKey Global")):
        assert client.put(sync.TESTNET_ENDPOINT, headers=test_token, json=pub | {field: wrong}).status_code == 422
    bad_trade = deepcopy(pub)
    bad_trade["trade"]["chain_id"] = 177
    assert client.put(sync.TESTNET_ENDPOINT, headers=test_token, json=bad_trade).status_code == 422
    assert not main_file.exists() and not test_file.exists()

    def forward(request):
        assert request.url == "https://worker.test" + sync.TESTNET_ENDPOINT
        assert request.headers["authorization"] == test_token["Authorization"]
        response = client.put(request.url.path, content=request.content, headers=test_token | {"Content-Type":"application/json"})
        return httpx.Response(response.status_code, json=response.json())
    with httpx.Client(transport=httpx.MockTransport(forward)) as transport:
        assert sync.upload(s.path, "https://worker.test", transport, testnet=True) == "published"
        assert sync.upload(s.path, "https://worker.test", transport, testnet=True) == "unchanged"
        with pytest.raises(ValueError):
            sync.upload(s.path, "https://worker.test", transport)
    monkeypatch.setattr(status, "status_probe", status.StatusProbe(lambda: {"mode":"TESTNET","chain_id":133}))
    result = client.get("/api/v3/testnet/status", headers=gateway).json()
    assert result["dex_tx"]["execution_id"] == result["cex_fill"]["execution_id"] == pub["trade"]["execution_id"]
    assert result["cex_fill"]["fill_count"] == 1 and result["cex_fill"]["venue"] == "HashKey Global SIM"
    assert client.get("/api/v3/funded/results", headers=gateway).status_code == 503 and not main_file.exists()
    test_file.write_text("malformed")
    assert client.get("/api/v3/testnet/status", headers=gateway).status_code == 503
    monkeypatch.setenv(sandbox.RESULTS_ENV, str(main_file))
    assert client.put(sync.TESTNET_ENDPOINT, headers=test_token, json=pub).status_code == 503
    monkeypatch.setenv(sandbox.RESULTS_ENV, str(test_file))
    monkeypatch.setenv(sync.TESTNET_TOKEN_ENV, "a" * 40)
    assert client.put(sync.TESTNET_ENDPOINT, headers=main_token, json=pub).status_code == 404
