import ipaddress
from urllib.parse import urlparse

import httpx

from flowshield.market import call_data, unpack
from eth_utils import keccak


SWAP_TOPIC = "0x" + keccak(text="SwapExecuted(bytes32,bool,uint256,uint256)").hex()
READ_METHODS = frozenset({
    "eth_chainId", "eth_getBlockByNumber", "eth_call", "eth_getCode", "eth_getLogs",
    "eth_getTransactionByHash", "eth_getTransactionReceipt", "eth_blockNumber", "web3_clientVersion",
})


class RpcError(RuntimeError):
    pass


class RpcTransport:
    """Read-only by default. The only submitter is an unlocked local Anvil node."""

    def __init__(self, url, chain_id, contract, operator, *, allow_local_submit=False):
        self.url = url
        self.chain_id = chain_id
        self.contract = contract.lower()
        self.operator = operator.lower()
        self.allow_local_submit = allow_local_submit
        self.client = httpx.Client(timeout=5, trust_env=False)
        if allow_local_submit:
            parsed = urlparse(url)
            try:
                loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
            except ValueError:
                loopback = False
            if (chain_id != 31337 or parsed.scheme != "http" or not loopback
                    or parsed.username is not None or parsed.password is not None):
                self.client.close()
                raise ValueError("Submission requires loopback HTTP and Anvil chain ID 31337")

    def close(self):
        self.client.close()

    def rpc(self, method, params):
        if method not in READ_METHODS:
            raise ValueError(f"Unsupported read method: {method}")
        return self._request(method, params)

    def _request(self, method, params):
        try:
            response = self.client.post(self.url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            response.raise_for_status()
            body = response.json()
            if "error" in body or "result" not in body:
                error = body.get("error")
                raise RpcError(str(error.get("message", method)) if isinstance(error, dict) else method)
            return body["result"]
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise RpcError(f"{method}: {type(exc).__name__}") from exc

    def checked_chain(self):
        current = int(self.rpc("eth_chainId", []), 16)
        if current != self.chain_id:
            raise RpcError("CHAIN_MISMATCH")

    def block(self, tag="latest"):
        block = self.rpc("eth_getBlockByNumber", [tag, False])
        if block is None:
            raise RpcError("BLOCK_UNAVAILABLE")
        return block

    def _call(self, target, block, signature, types=(), values=(), sender=None):
        fields = {"to": target, "data": call_data(signature, types, values)}
        if sender is not None:
            fields["from"] = sender
        return self.rpc("eth_call", [fields, block])

    def _getter(self, name, type_name, block):
        return unpack(self._call(self.contract, block, f"{name}()"), type_name)[0]

    def validate(self, policy, block):
        checks = {
            "chainId": ("uint256", self.chain_id),
            "router": ("address", policy.router.lower()),
            "base": ("address", policy.base.lower()),
            "quote": ("address", policy.quote.lower()),
            "fee": ("uint24", policy.fee),
            "treasury": ("address", policy.treasury.lower()),
            "operator": ("address", self.operator),
            "paused": ("bool", False),
        }
        if not self.rpc("eth_getCode", [self.contract, block]).removeprefix("0x"):
            raise RpcError("EXECUTOR_CODE_MISSING")
        for field, (type_name, expected) in checks.items():
            if self._getter(field, type_name, block) != expected:
                raise RpcError(f"EXECUTOR_MISMATCH:{field}")
        if (self._getter("maxBaseInput", "uint256", block) < policy.max_base_raw
                or self._getter("maxQuoteInput", "uint256", block) < policy.entry_quote_raw):
            raise RpcError("EXECUTOR_CAP_MISMATCH")

    def quote(self, policy, buy_base, amount, block):
        shape = "(address,address,uint256,uint24,uint160)"
        token_in, token_out = (policy.quote, policy.base) if buy_base else (policy.base, policy.quote)
        data = self._call(policy.quoter, block, f"quoteExactInputSingle({shape})",
                          (shape,), ((token_in, token_out, amount, policy.fee, 0),))
        return unpack(data, "uint256", "uint160", "uint32", "uint256")[0]

    def preflight(self, order):
        data = self.rpc("eth_call", [self.transaction(order), "latest"])
        actual_out = unpack(data, "uint256")[0]
        if actual_out < order["min_out"]:
            raise RpcError("SIMULATED_OUTPUT_BELOW_LIMIT")
        if order["buy_base"] and actual_out > order["max_base_raw"]:
            raise RpcError("SIMULATED_POSITION_ABOVE_CAP")
        return actual_out

    def transaction(self, order):
        return {"from": self.operator, "to": self.contract, "data": order["calldata"], "value": "0x0"}

    def submit(self, order):
        if not self.allow_local_submit:
            raise ValueError("Submission is disabled")
        self.checked_chain()
        if "anvil" not in str(self.rpc("web3_clientVersion", [])).lower():
            raise RpcError("ANVIL_REQUIRED")
        return self._request("eth_sendTransaction", [self.transaction(order)])

    def recover_hash(self, order, latest_tag):
        # Every successful executor call emits exactly one log for its indexed ID.
        logs = self.rpc("eth_getLogs", [{"address": self.contract, "fromBlock": hex(order["block"]),
                                      "toBlock": latest_tag, "topics": [SWAP_TOPIC, order["id"]]}])
        hashes = {item["transactionHash"].lower() for item in logs if not item.get("removed", False)}
        if len(hashes) > 1:
            raise RpcError("EXECUTION_ID_AMBIGUOUS")
        return next(iter(hashes), None)

    def matching_transaction(self, order, tx_hash):
        transaction = self.rpc("eth_getTransactionByHash", [tx_hash])
        if transaction is None:
            return False
        expected = self.transaction(order)
        if (str(transaction.get("from", "")).lower() != expected["from"]
                or str(transaction.get("to", "")).lower() != expected["to"]
                or str(transaction.get("input", "")).lower() != expected["data"]
                or int(transaction.get("value", "0x1"), 16) != 0):
            raise RpcError("TRANSACTION_MISMATCH")
        return True

    def settlement(self, order, tx_hash, confirmations):
        receipt = self.rpc("eth_getTransactionReceipt", [tx_hash])
        if receipt is None:
            return None
        if not self.matching_transaction(order, tx_hash):
            return None
        latest = int(self.rpc("eth_blockNumber", []), 16)
        number = int(receipt["blockNumber"], 16)
        if latest - number + 1 < confirmations:
            return None
        block = self.block(receipt["blockNumber"])
        if block["hash"].lower() != receipt["blockHash"].lower():
            return None
        result = {"timestamp": int(block["timestamp"], 16), "block": number,
                  "block_hash": block["hash"], "gas_used": int(receipt["gasUsed"], 16),
                  "effective_gas_price": int(receipt["effectiveGasPrice"], 16)}
        status = int(receipt["status"], 16)
        if status == 0:
            return "REVERTED", result
        if status != 1:
            raise RpcError("RECEIPT_STATUS_INVALID")
        logs = [log for log in receipt["logs"] if log["address"].lower() == self.contract
                and [topic.lower() for topic in log["topics"][:2]] == [SWAP_TOPIC, order["id"]]]
        if len(logs) != 1 or len(logs[0]["topics"]) != 3:
            raise RpcError("EXECUTION_EVENT_MISSING_OR_AMBIGUOUS")
        log = logs[0]
        is_buy, = unpack(log["topics"][2], "bool")
        amount_in, amount_out = unpack(log["data"], "uint256", "uint256")
        if is_buy != order["buy_base"] or amount_in != order["amount_in"] or amount_out < order["min_out"]:
            raise RpcError("EXECUTION_EVENT_MISMATCH")
        return "FILLED", result | {"amount_out": amount_out}
