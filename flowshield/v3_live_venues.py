"""Private HashKey spot and signed EVM adapters used only by the operator CLI."""

import hashlib
import hmac
import os
import re
import subprocess
import time
from decimal import Decimal as D
from urllib.parse import urlencode

import httpx
from eth_utils import keccak

from .dex_execution.rpc import SWAP_TOPIC, RpcError, RpcTransport
from .market import call_data, unpack
from .v3_market import ASSETS, NETWORK, FEE, ROUTER, USDT


class VenueError(RuntimeError):
    pass


def decimal(value, *, positive=False):
    amount = D(str(value))
    if not amount.is_finite() or amount < 0 or (positive and not amount):
        raise VenueError("INVALID_VENUE_AMOUNT")
    return amount


class GlobalSpot:
    def __init__(self, client, key, secret, account_id, clock=lambda: time.time_ns() // 1_000_000):
        if not key or not secret or not re.fullmatch(r"\d+", account_id):
            raise ValueError("Global credentials and a spot account ID are required")
        self.client, self.key, self.secret, self.account_id, self.clock = (
            client,
            key,
            secret.encode(),
            account_id,
            clock,
        )

    def request(self, method, path, **params):
        payload = urlencode(params | {"recvWindow": 3000, "timestamp": self.clock()})
        signature = hmac.new(self.secret, payload.encode(), hashlib.sha256).hexdigest()
        body = payload + "&signature=" + signature
        url = NETWORK.rest_origin + path
        headers = {"X-APIKEY": self.key, "Content-Type": "application/x-www-form-urlencoded"}
        # A transport exception can contain the authenticated URL. Never propagate it into logs.
        try:
            if method == "GET":
                response = self.client.get(url + "?" + body, headers=headers)
            else:
                response = self.client.post(url, content=body, headers=headers)
            data = response.json()
            if response.is_error or (
                isinstance(data, dict) and str(data.get("code", 0)) not in ("0", "0000")
            ):
                raise VenueError(f"GLOBAL_REJECTED_HTTP_{response.status_code}")
            return data
        except (httpx.HTTPError, ValueError) as exc:
            raise VenueError("GLOBAL_REQUEST_UNKNOWN_" + type(exc).__name__) from None

    def inventory(self, asset, buying_dex):
        symbol = asset + "USDT"
        vip = self.request("GET", "/api/v1/account/vipInfo", symbols=symbol)
        (rule,) = [r for r in vip["data"] if r["symbol"] == symbol]
        side = "sell" if buying_dex else "buy"
        self.fee_asset = rule[side + "TakerFeeCurrency"]
        self.fee_rate = decimal(rule["actualTakerRate"])
        if self.fee_asset not in ("USDT", asset) or self.fee_rate > D("0.0012"):
            raise VenueError("ACCOUNT_FEE_OUTSIDE_POLICY")
        return self.available_balances(asset, require_trading=True)

    def available_balances(self, asset, *, require_trading=False):
        types = self.request("GET", "/api/v1/account/type")
        spots = [r for r in types if str(r["accountType"]) == "1"]
        if len(spots) != 1 or str(spots[0]["accountId"]) != self.account_id:
            raise VenueError("KEY_MUST_RESOLVE_TO_ONE_SPOT_ACCOUNT")
        account = self.request("GET", "/api/v1/account", accountId=self.account_id)
        if str(account["userId"]) != str(spots[0]["userId"]) or (require_trading and account.get("canTrade") is False):
            raise VenueError("ACCOUNT_ID_OR_PERMISSION_MISMATCH")
        balance = {r["asset"]: str(decimal(r["free"])) for r in account["balances"]}
        return balance.get(asset, "0"), balance.get("USDT", "0")

    def submit(self, attempt, *, test_only=False):
        fields = dict(
            symbol=attempt["symbol"],
            side=attempt["side"],
            type="LIMIT",
            timeInForce="IOC",
            quantity=attempt["quantity"],
            price=attempt["price"],
            newClientOrderId=attempt["client_id"],
        )
        # Trade-account key belongs to the specified account; master keys should not be used.
        endpoint = "/api/v1/spot/orderTest" if test_only else "/api/v1.1/spot/order"
        response = self.request("POST", endpoint, **fields)
        if test_only and response != {}:
            raise VenueError("UNRECOGNIZED_GLOBAL_ORDER_TEST_RESPONSE")
        return response

    def reconcile(self, attempt):
        order = self.request(
            "GET", "/api/v1/spot/order", origClientOrderId=attempt["client_id"], accountId=self.account_id
        )
        if (
            str(order["accountId"]) != self.account_id
            or order.get("symbol") != attempt["symbol"]
            or order.get("clientOrderId") != attempt["client_id"]
            or order.get("side") != attempt["side"]
            or order.get("type") != "LIMIT"
            or order.get("timeInForce") != "IOC"
            or decimal(order["origQty"]) != D(attempt["quantity"])
            or decimal(order["price"]) != D(attempt["price"])
        ):
            raise VenueError("GLOBAL_ORDER_MISMATCH")
        if order["status"] not in {"FILLED", "PARTIALLY_CANCELED", "CANCELED", "REJECTED", "EXPIRED"}:
            return None
        fills = self.request(
            "GET",
            "/api/v1/account/trades",
            symbol=attempt["symbol"],
            clientOrderId=attempt["client_id"],
            accountId=self.account_id,
            limit=1000,
        )
        if not isinstance(fills, list) or len(fills) >= 1000:
            raise VenueError("GLOBAL_FILL_HISTORY_INCOMPLETE")
        ids, quantity, notional, fee = set(), D(0), D(0), D(0)
        evidence = []
        base_fee = D(0)
        base = attempt["symbol"].removesuffix("USDT")
        for fill in fills:
            if (
                str(fill["orderId"]) != str(order["orderId"])
                or fill["clientOrderId"] != attempt["client_id"]
                or fill["symbol"] != attempt["symbol"]
                or str(fill["id"]) in ids
                or fill["isBuyer"] is not (attempt["side"] == "BUY")
            ):
                raise VenueError("GLOBAL_FILL_MISMATCH")
            if fill["commissionAsset"] not in ("USDT", base) or fill.get("hskDeduct") is True:
                raise VenueError("GLOBAL_FEE_REQUIRES_RECONCILIATION")
            price, qty = decimal(fill["price"], positive=True), decimal(fill["qty"], positive=True)
            if (attempt["side"] == "SELL" and price < D(attempt["price"])) or (
                attempt["side"] == "BUY" and price > D(attempt["price"])
            ):
                raise VenueError("GLOBAL_FILL_PRICE_MISMATCH")
            ids.add(str(fill["id"]))
            quantity += qty
            notional += price * qty
            if fill["commissionAsset"] == "USDT":
                fee += decimal(fill["commission"])
            else:
                base_fee += decimal(fill["commission"])
            evidence.append(
                {
                    key: fill[key]
                    for key in ("id", "orderId", "price", "qty", "commission", "commissionAsset", "time")
                }
            )
        total = decimal(order.get("cumulativeQuoteQty", order.get("cummulativeQuoteQty")))
        if (
            quantity != decimal(order["executedQty"])
            or quantity > D(attempt["quantity"])
            or abs(notional - total) > D("0.000001")
            or (order["status"] == "FILLED" and quantity != D(attempt["quantity"]))
        ):
            raise VenueError("GLOBAL_FILLS_NOT_RECONCILED")
        return dict(
            order_id=str(order["orderId"]),
            status=order["status"],
            fills=evidence,
            quantity=str(quantity),
            notional=str(total),
            fee=str(fee),
            base_fee=str(base_fee),
        )


class FundedDex(RpcTransport):
    def __init__(self, cfg):
        super().__init__(cfg.rpc_url, NETWORK.chain_id, cfg.contract, cfg.operator)
        self.cfg = cfg

    def verify(self, tag):
        self.checked_chain()
        deployment = self.rpc("eth_getTransactionReceipt", [self.cfg.deployment_tx])
        if (
            not deployment
            or int(deployment["status"], 16) != 1
            or str(deployment["contractAddress"]).lower() != self.contract
            or deployment["blockHash"] != self.block(deployment["blockNumber"])["hash"]
            or int(self.rpc("eth_blockNumber", []), 16) - int(deployment["blockNumber"], 16) + 1
            < self.cfg.confirmations
        ):
            raise VenueError("DEPLOYMENT_RECEIPT_MISMATCH")
        code = self.rpc("eth_getCode", [self.contract, tag])
        if not code[2:] or "0x" + keccak(hexstr=code).hex() != self.cfg.runtime_hash:
            raise VenueError("EXECUTOR_RUNTIME_HASH_MISMATCH")
        expected = {
            "chainId": ("uint256", self.chain_id),
            "router": ("address", ROUTER),
            "treasury": ("address", self.cfg.treasury),
            "owner": ("address", self.cfg.owner),
            "operator": ("address", self.operator),
            "fee": ("uint24", FEE),
            "paused": ("bool", False),
            "base": ("address", ASSETS[self.cfg.asset][0]),
            "quote": ("address", USDT),
        }
        for key, (type_, value) in expected.items():
            if self._getter(key, type_, tag) != value:
                raise VenueError("EXECUTOR_MISMATCH_" + key)
        if self._getter("maxQuoteInput", "uint256", tag) > self.cfg.cap_quote_raw:
            raise VenueError("DEPLOYED_QUOTE_CAP_EXCEEDS_OPERATOR_POLICY")

    def native_balance(self, tag):
        return int(self._request("eth_getBalance", [self.operator, tag]), 16)

    def inventory(self, tag):
        values = []
        for token, dp in ((ASSETS[self.cfg.asset][0], ASSETS[self.cfg.asset][2]), (USDT, 6)):
            balance = int(
                self._call(token, tag, "balanceOf(address)", ("address",), (self.cfg.treasury,)), 16
            )
            allowance = int(
                self._call(
                    token,
                    tag,
                    "allowance(address,address)",
                    ("address", "address"),
                    (self.cfg.treasury, self.contract),
                ),
                16,
            )
            values.append(str(D(min(balance, allowance)).scaleb(-dp)))
        return values

    def sign(self, p):
        self.checked_chain()
        tx = self.transaction(p)
        (value,) = unpack(self.rpc("eth_call", [tx, "latest"]), "uint256")
        if (
            not value
            or (p["buy_base"] and value > p["bound_raw"])
            or (not p["buy_base"] and value < p["bound_raw"])
        ):
            raise VenueError("DEX_PREFLIGHT_LIMIT")
        fee = int(self._request("eth_gasPrice", []), 16)
        units = int(self._request("eth_estimateGas", [tx]), 16) * 12 // 10
        if fee <= 0 or units <= 0 or fee * units > self.cfg.max_gas_wei:
            raise VenueError("NATIVE_GAS_BUDGET_EXCEEDED")
        nonce = int(self._request("eth_getTransactionCount", [self.operator, "pending"]), 16)
        args = [
            "cast",
            "mktx",
            self.contract,
            p["calldata"],
            "--legacy",
            "--rpc-url",
            self.url,
            "--chain",
            str(self.chain_id),
            "--from",
            self.operator,
            "--nonce",
            str(nonce),
            "--gas-limit",
            str(units),
            "--gas-price",
            str(fee),
            "--keystore",
            self.cfg.keystore,
            "--password-file",
            self.cfg.password_file,
        ]
        result = subprocess.run(
            args,
            env={k: os.environ[k] for k in ("PATH", "HOME")},
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        raw = result.stdout.strip()
        if result.returncode or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})+", raw):
            raise VenueError("OPERATOR_SIGNER_FAILED")
        return raw, "0x" + keccak(hexstr=raw).hex()

    def broadcast(self, raw):
        return self._request("eth_sendRawTransaction", [raw])

    def confirmed(self, p):
        self.checked_chain()
        tx_hash = p["tx_hash"]
        receipt = self.rpc("eth_getTransactionReceipt", [tx_hash])
        if not receipt or not self.matching_transaction(p, tx_hash):
            return None
        height = int(self.rpc("eth_blockNumber", []), 16)
        block = self.block(receipt["blockNumber"])
        if (
            height - int(block["number"], 16) + 1 < self.cfg.confirmations
            or receipt["blockHash"] != block["hash"]
        ):
            return None
        result = dict(
            block=int(block["number"], 16),
            block_hash=block["hash"],
            block_ms=int(block["timestamp"], 16) * 1000,
            gas_wei=str(int(receipt["effectiveGasPrice"], 16) * int(receipt["gasUsed"], 16)),
        )
        if int(receipt["status"], 16) == 0:
            return result | {"status": "REVERTED"}
        if int(receipt["status"], 16) != 1:
            raise RpcError("INVALID_RECEIPT_STATUS")
        logs = [
            log
            for log in receipt["logs"]
            if log["address"].lower() == self.contract
            and not log.get("removed")
            and [x.lower() for x in log["topics"][:2]] == [SWAP_TOPIC, p["id"]]
        ]
        if len(logs) != 1 or len(logs[0]["topics"]) != 3:
            raise RpcError("EXECUTION_EVENT_MISSING_OR_AMBIGUOUS")
        (buy,) = unpack(logs[0]["topics"][2], "bool")
        spent, received = unpack(logs[0]["data"], "uint256", "uint256")
        matches = (
            (0 < spent <= p["bound_raw"] and received == p["quantity_raw"])
            if buy
            else (spent == p["quantity_raw"] and received >= p["bound_raw"])
        )
        if buy != p["buy_base"] or not matches:
            raise RpcError("EXECUTION_EVENT_MISMATCH")
        return result | dict(status="FILLED", amount_in=str(spent), amount_out=str(received))


def calldata(execution_id, buying, quantity, bound, deadline):
    id_bytes = bytes.fromhex(execution_id[2:])
    if buying:
        return call_data(
            "buyExactBase(bytes32,uint256,uint256,uint256)",
            ("bytes32", "uint256", "uint256", "uint256"),
            (id_bytes, quantity, bound, deadline),
        )
    return call_data(
        "execute(bytes32,bool,uint256,uint256,uint256)",
        ("bytes32", "bool", "uint256", "uint256", "uint256"),
        (id_bytes, False, quantity, bound, deadline),
    )
