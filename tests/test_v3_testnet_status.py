import threading
import time

import pytest
from eth_abi import encode
from fastapi.testclient import TestClient

from flowshield import v3_testnet_status as status
from flowshield.ledger import Ledger
from flowshield.market import MarketError, call_data, unpack
from flowshield.v3_network import TESTNET
from flowshield.web import create_app


class TestnetRpc:
    __test__ = False

    def __init__(self, chain_id=133, reorg=False, wrong_pool=False, empty_quote=False):
        self.chain_id, self.reorg, self.wrong_pool, self.empty_quote = chain_id, reorg, wrong_pool, empty_quote
        self.quoted, self.verified_code = [], set()
        self.tag = "0x12345"

    def batch(self, calls, deadline):
        assert len(calls) <= 20 and deadline > time.monotonic()
        return [self.request(method, params) for method, params in calls]

    def request(self, method, params):
        n = TESTNET
        if method == "eth_chainId":
            return hex(self.chain_id)
        if method == "eth_getBlockByNumber":
            tag, full = params
            assert tag in ("latest", self.tag) and full is False
            if tag != "latest":
                assert self.quoted == ["ETH", "BTC"]
            return {"number": self.tag, "hash": "0x" + ("b" if tag != "latest" and self.reorg else "a") * 64}
        if method == "eth_getCode":
            addr, tag = params
            assert tag == self.tag
            self.verified_code.add(addr)
            return "0x1234"
        assert method == "eth_call"
        call, tag = params
        target, payload = call["to"], call["data"]
        assert tag == self.tag
        selector = payload[:10]
        asset = next((asset for asset, (base, pool, _) in n.assets.items() if target in (base, pool)), None)

        def abi(type_, value):
            return "0x" + encode((type_,), (value,)).hex()

        if target == n.factory:
            assert selector == call_data("getPool(address,address,uint24)")[:10]
            base, usdt, fee = unpack("0x" + payload[10:], "address", "address", "uint24")
            assert usdt == n.usdt and fee == n.fee
            pool = next(pool for token, pool, _ in n.assets.values() if token == base)
            return abi("address", n.factory if self.wrong_pool else pool)
        if selector == call_data("factory()")[:10]:
            assert target in (n.quoter, n.router)
            return abi("address", n.factory)
        if selector == call_data("decimals()")[:10]:
            return abi("uint8", n.assets[asset][2] if asset else 6)
        if asset:
            base, pool, _ = n.assets[asset]
            assert target == pool
            return {
                call_data("token0()")[:10]: abi("address", base),
                call_data("token1()")[:10]: abi("address", n.usdt),
                call_data("fee()")[:10]: abi("uint24", n.fee),
                call_data("liquidity()")[:10]: abi("uint128", 100_000),
            }[selector]
        assert target == n.quoter and selector == call_data("quoteExactInputSingle((address,address,uint256,uint24,uint160))")[:10]
        quote = unpack("0x" + payload[10:], "(address,address,uint256,uint24,uint160)")[0]
        usdt, base, raw, fee, limit = quote
        assert (usdt, raw, fee, limit) == (n.usdt, 25_000_000, n.fee, 0)
        name, (_, _, decimals) = next((a, p) for a, p in n.assets.items() if p[0] == base)
        self.quoted.append(name)
        out = 0 if self.empty_quote else 10**decimals + 1
        return "0x" + encode(("uint256", "uint160", "uint32", "uint256"), (out, 1, 2, 3)).hex()


def test_read_only_canonical_snapshot_and_fixed_exact_input():
    rpc = TestnetRpc()
    result = status.read_status(rpc, time.monotonic() + 10)
    assert (result["mode"], result["chain_id"], result["block_number"], result["block_hash"]) == (
        "TESTNET", 133, 0x12345, "0x" + "a" * 64)
    assert result["observed_ms"] > 0 and result["dex_tx"] is None and result["cex_fill"] is None
    assert [q["asset"] for q in result["quotes"]] == ["ETH", "BTC"]
    for q in result["quotes"]:
        base, pool, decimals = TESTNET.assets[q["asset"]]
        assert q == {"asset": q["asset"], "pool": pool, "quote_input": "25",
                     "base_output": "1." + "0" * (decimals - 1) + "1"}
        assert {base, pool, TESTNET.factory, TESTNET.quoter, TESTNET.router, TESTNET.usdt} <= rpc.verified_code


@pytest.mark.parametrize("change", [{"chain_id": 177}, {"reorg": True}, {"wrong_pool": True}, {"empty_quote": True}])
def test_no_status_on_wrong_network_unverified_pool_reorg_or_invalid_quote(change):
    with pytest.raises(MarketError):
        status.read_status(TestnetRpc(**change), time.monotonic() + 10)


def test_public_route_caches_and_fails_closed(tmp_path, monkeypatch):
    calls = []

    def collect():
        calls.append(True)
        return status.read_status(TestnetRpc(), time.monotonic() + 10)

    probe = status.StatusProbe(collect)
    monkeypatch.setattr(status, "status_probe", probe)
    client = TestClient(create_app(Ledger(tmp_path / "api.sqlite")))
    url = "/api/v3/testnet/status"
    assert client.get(url).status_code == 200
    assert client.get(url + "?rpc=http://unused.test").json()["chain_id"] == 133
    assert client.post(url).status_code == 405 and len(calls) == 1
    probe.expires = 0
    def failed():
        calls.append(False)
        raise MarketError("blocked")
    probe.collect = failed
    for _ in range(2):
        response = client.get(url)
        assert response.status_code == 503 and response.headers["retry-after"] == str(status.ERROR_SECONDS)
        assert not {"dex_tx", "cex_fill", "quotes"} & response.json().keys()
    assert calls == [True, False]


def test_busy_probe_does_not_fan_out_requests():
    started, finish = threading.Event(), threading.Event()
    def collect():
        started.set()
        assert finish.wait(3)
        return {"chain_id": 133}
    probe = status.StatusProbe(collect)
    worker = threading.Thread(target=probe.get)
    worker.start()
    try:
        assert started.wait(1)
        with pytest.raises(status.StatusUnavailable):
            probe.get()
    finally:
        finish.set()
        worker.join(3)
    assert probe.get() == {"chain_id": 133}
