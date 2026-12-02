# Set up a funded HashKey executor

A funded run uses three team-controlled roles on HashKey Chain and a dedicated HashKey Global spot account. The treasury holds tokens and authorizes an allowance. The owner can pause the executor or change its operator. The operator signs bounded swaps and needs native HSK for gas. Global requires its own trading credentials and prefunded spot inventory. Keep signer files and exchange credentials on the private operator host.

## Build and simulate one executor

Run the commands from the repository root in Bash. Install Foundry and sync the locked Python environment with `uv sync --locked`. The repository pins Solidity 0.8.24, Paris EVM and 200 optimizer runs. Use one executor per base asset. ETH uses 18 decimal places, BTC uses 8 and USDT uses 6. The constructor's base and quote caps constrain individual trades. Choose these caps in raw units from the team's approved budget. [Executor source](../contracts/FlowShieldExecutor.sol) and [compiler configuration](../foundry.toml)

Set the following variables in your private shell. `DEPLOYER` pays deployment gas. `TREASURY`, `OWNER` and `OPERATOR` are the permanent treasury, initial administrator and initial signing address. `ASSET` is either `ETH` or `BTC`. `MAX_BASE_RAW` and `MAX_QUOTE_RAW` are positive integer limits. The private runner accepts a quote cap up to 101,000,000 raw USDT.

```bash
set -eu
: "${ASSET:?}" "${DEPLOYER:?}" "${TREASURY:?}" "${OWNER:?}" "${OPERATOR:?}"
: "${MAX_BASE_RAW:?}" "${MAX_QUOTE_RAW:?}"
RPC=https://mainnet.hsk.xyz
test "$(cast chain-id --rpc-url "$RPC")" = 177
read -r ROUTER BASE QUOTE TIER <<< "$(uv run --locked python -c \
  'import sys; from flowshield.v3_market import ASSETS, FEE, ROUTER, USDT; print(ROUTER, ASSETS[sys.argv[1]][0], USDT, FEE)' "$ASSET")"
forge build
forge test
deploy_executor() {
  forge create contracts/FlowShieldExecutor.sol:FlowShieldExecutor \
    --rpc-url "$RPC" --chain 177 "$@" --constructor-args \
    177 "$ROUTER" "$BASE" "$QUOTE" "$TIER" "$TREASURY" "$OWNER" "$OPERATOR" \
    "$MAX_BASE_RAW" "$MAX_QUOTE_RAW"
}
deploy_executor --from "$DEPLOYER" --unlocked
```

The last command prepares a deployment transaction using the public sender address. Foundry prints its dry-run warning and transaction data. Check the chain ID, ten constructor arguments, gas estimate and deployment account before signing. [Forge create reference](https://getfoundry.sh/forge/reference/create/)

## Deploy and verify

The command below spends native HSK and creates the executor on chain 177. Use the deployer's encrypted keystore and local password file. Record the `Deployed to` address and `Transaction hash` printed by Forge.

```bash
: "${DEPLOYER_KEYSTORE:?}" "${DEPLOYER_PASSWORD_FILE:?}"
deploy_executor --from "$DEPLOYER" --keystore "$DEPLOYER_KEYSTORE" \
  --password-file "$DEPLOYER_PASSWORD_FILE" --broadcast
```

Set `EXECUTOR` and `DEPLOYMENT_TX` from that receipt. The following checks read public chain data. Compare the runtime against the compiled source with the same compiler settings and immutable constructor values. Record the verified runtime hash and creation transaction in the private configuration. On a new deployment, `paused()` returns true.

```bash
: "${EXECUTOR:?}" "${DEPLOYMENT_TX:?}"
cast receipt "$DEPLOYMENT_TX" --rpc-url "$RPC"
cast call "$EXECUTOR" 'paused()(bool)' --rpc-url "$RPC"
cast call "$EXECUTOR" 'maxBaseInput()(uint256)' --rpc-url "$RPC"
cast call "$EXECUTOR" 'maxQuoteInput()(uint256)' --rpc-url "$RPC"
runtime_code=$(cast code "$EXECUTOR" --rpc-url "$RPC")
test -n "$runtime_code" && test "$runtime_code" != 0x
creation_code=$(forge inspect contracts/FlowShieldExecutor.sol:FlowShieldExecutor bytecode)
encoded_args=$(cast abi-encode 'f(uint256,address,address,address,uint24,address,address,address,uint256,uint256)' \
  177 "$ROUTER" "$BASE" "$QUOTE" "$TIER" "$TREASURY" "$OWNER" "$OPERATOR" "$MAX_BASE_RAW" "$MAX_QUOTE_RAW")
expected=$(cast call --rpc-url "$RPC" --from "$DEPLOYER" --create "$creation_code${encoded_args#0x}")
test "$(cast keccak "$runtime_code")" = "$(cast keccak "$expected")"
cast keccak "$runtime_code"
```

Publish the source and constructor arguments on the chain explorer. Use the source and compiler settings from the same checkout used to build the creation transaction. The explorer displays the verification status on the deployed contract address.

```bash
forge verify-contract "$EXECUTOR" contracts/FlowShieldExecutor.sol:FlowShieldExecutor \
  --chain 177 --verifier blockscout --verifier-url https://hsk.blockscout.com/api/ \
  --constructor-args "$encoded_args" --watch
```

## Authorize the treasury and operator

From the treasury, grant the executor a finite allowance for each input token you intend to use. Set each allowance to the approved aggregate spending budget for that asset. Each successful swap consumes allowance. From the owner, unpause the verified executor. Both actions are on-chain transactions that spend HSK. For a multisig treasury or owner, submit the matching recipient and calldata through its signing workflow.

```bash
: "${TREASURY_KEYSTORE:?}" "${TREASURY_PASSWORD_FILE:?}"
: "${BASE_ALLOWANCE_RAW:?}" "${QUOTE_ALLOWANCE_RAW:?}"
cast send "$BASE" 'approve(address,uint256)' "$EXECUTOR" "$BASE_ALLOWANCE_RAW" \
  --rpc-url "$RPC" --chain 177 --from "$TREASURY" \
  --keystore "$TREASURY_KEYSTORE" --password-file "$TREASURY_PASSWORD_FILE"
cast send "$QUOTE" 'approve(address,uint256)' "$EXECUTOR" "$QUOTE_ALLOWANCE_RAW" \
  --rpc-url "$RPC" --chain 177 --from "$TREASURY" \
  --keystore "$TREASURY_KEYSTORE" --password-file "$TREASURY_PASSWORD_FILE"
: "${OWNER_KEYSTORE:?}" "${OWNER_PASSWORD_FILE:?}"
cast send "$EXECUTOR" 'setPaused(bool)' false --rpc-url "$RPC" --chain 177 \
  --from "$OWNER" --keystore "$OWNER_KEYSTORE" --password-file "$OWNER_PASSWORD_FILE"
```

The owner can suspend new swaps by calling `setPaused(true)`. The treasury can revoke either token allowance by calling `approve(EXECUTOR, 0)` on that token. Existing DEX receipts and unresolved Global hedges still need reconciliation.

## Verify the funded account without placing an order

Prepare the [private JSON configuration](v0.3-live.md#configure-the-private-runner) and the dedicated Global account credentials. The default `check` reads the confirmed deployment, pool, account identity, fee tier, spendable token balances and operator gas. The optional flag also sends signed IOC probes to HashKey Global's non-matching `orderTest` endpoint for both sides. This step never signs a DEX transaction or sends an order to the matching engine. [HashKey Global spot API](https://docs.hashkey.com/glb/en/index.html)

```bash
uv run --locked python -m flowshield.v3_live --config /private/flowshield/eth.json \
  check --verify-order-access
```

`global_spot_identity: MATCHED` means the Global API key resolved to the configured spot account. `order_access: TEST_ACCEPTED` means the exchange accepted the signed validation probe for that side. The report includes observed balances, fee currency, rate, block hash and per-direction inventory for the 25 USDT probe. An empty gas budget or insufficient inventory in both directions produces `INSUFFICIENT_INVENTORY` and exit code 2. `CHECKED` describes that observation. A later trade independently checks fresh prices, risk limits and permissions. A funded demonstration requires a canonical swap receipt and reconciled Global fills for the same intent.

Continue with the [bounded funded watch and recovery commands](v0.3-live.md).

## Refresh funded evidence on Railway

The private operator exports a verified snapshot after a reconciliation or during a balance refresh. The uploader sends only this JSON artifact to the direct Railway HTTPS origin. The public Dashboard reads the latest accepted document. The Railway uploader accepts strict publication fields and at most 128 KiB per request.

1. On the Railway API service, set `FLOWSHIELD_FUNDED_RESULTS_FILE=/data/funded-results.json` and `FLOWSHIELD_FUNDED_PUBLISH_TOKEN` to a dedicated random URL-safe secret of 32 to 256 characters. Store the same publication secret in the private operator host's secret store. Use a different value from the frontend gateway's API token. The publication endpoint is disabled until both the token and the output file path are configured.
2. Set `RAILWAY_API_ORIGIN` on the operator host to the verified HTTPS origin of the Railway API service. Synchronize the operator clock. Railway rejects snapshots timestamped in the future or older than the current publication.
3. Run the following commands after every refresh. Include each asset's configuration in the export so the document represents every intended asset. The second command runs only after a successful export. A retry of the same artifact and timestamp returns `unchanged`.

```bash
uv run --locked python -m flowshield.v3_funded_evidence \
  --config /private/flowshield/eth.json --config /private/flowshield/btc.json \
  --output /private/flowshield/funded-results.json && \
uv run --locked python -m flowshield.v3_funded_sync \
  --file /private/flowshield/funded-results.json --origin "$RAILWAY_API_ORIGIN"
```

A successful upload prints `Publication published.` or `Publication unchanged.`. Retry the identical file after an interrupted network request. An older or conflicting timestamp returns HTTP 409. After an accepted refresh, open Dashboard and compare the funded snapshot time with the operator export.
