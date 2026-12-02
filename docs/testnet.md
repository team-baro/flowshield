# Rehearse a DEX-first pair on chain 133

Open the [Testnet dashboard](https://flowshield-three.vercel.app/dashboard?view=testnet). Each 25 tUSDT quote identifies the testnet block and pool. The testnet worker uses the pinned HSKSwap factory, router, Quoter, test tokens and the Global SIM REST and WebSocket origins. Confirmed pairs require both a canonical DEX receipt and authenticated SIM fills. [Chain settings](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/network-info) and [SIM access](https://hashkeyglobal-apidoc.readme.io/reference/test-our-sandbox).

## Verify and deploy

From the repository root, set the private directory and public sender for your encrypted test wallet. The commands below rehearse ETH. A BTC deployment requires its own base-unit cap and record. The 26 tUSDT cap bounds quote input for the 25-unit ladder. Each deployment has its own native gas ceiling.

```sh
private_dir="$HOME/.config/flowshield/testnet-133"
sender=$(cast wallet address --keystore "$private_dir/operator.json" --password-file "$private_dir/operator.pass")
uv run --locked python -m flowshield.testnet_setup probe --asset ETH
uv run --locked python -m flowshield.testnet_setup simulate --asset ETH --deployer "$sender" --max-base-raw 50000000000000000 --max-quote-raw 26000000
uv run --locked python -m flowshield.testnet_setup deploy --asset ETH --deployer "$sender" --max-base-raw 50000000000000000 --max-quote-raw 26000000 --max-deploy-fee-wei 50000000000000000 --record "$private_dir/deploy-eth.json" --keystore "$private_dir/operator.json" --password-file "$private_dir/operator.pass" --confirm-testnet
```

Use the same record after interruption. A confirmed response includes the address, deployment hash and runtime hash. Use these in the [operator JSON configuration](v0.3-live.md#configure-the-private-runner), set `rpc_url` to `https://testnet.hsk.xyz`, and use an absolute `testnet-` journal filename in the private directory. Use the SIM account ID and its dedicated `FLOWSHIELD_SIM_KEY` and `FLOWSHIELD_SIM_SECRET`. The executor starts paused. As treasury, approve the verified executor for the limited test token input, then as owner call `setPaused(false)`. Use the chain-133 RPC and explicit `--chain 133` for both transactions.

## Collect a private signal and hedge

Run the collector in a separate terminal and keep that session active during the watch. Before signing any swap run the non-matching SIM order-access check. Watch permits one candidate admission in this example. A new block, a new exchange book, sufficient inventory and an eligible edge are required. A watch can end with zero submissions.

```sh
uv run --locked python -m flowshield.testnet paper --db "$private_dir/testnet-paper.db" --session first-eth --seconds 900
uv run --locked python -m flowshield.testnet operator --config "$private_dir/eth.json" check --verify-order-access
uv run --locked python -m flowshield.testnet operator --config "$private_dir/eth.json" watch --paper-db "$private_dir/testnet-paper.db" --session first-eth --watch-id eth-first --duration-seconds 120 --max-new-plans 1 --confirm-testnet
```

Export the most recent fully settled pair and upload the verified result using the private publication token. The HTTP writer on Railway requires a separate `FLOWSHIELD_TESTNET_PUBLISH_TOKEN` and `FLOWSHIELD_TESTNET_RESULTS_FILE` target. A missing or pending settlement leaves the public receipt and SIM fill empty.

```sh
uv run --locked python -m flowshield.testnet export --config "$private_dir/eth.json" --output "$private_dir/pair.json"
uv run --locked python -m flowshield.v3_funded_sync --testnet --file "$private_dir/pair.json" --origin https://flowshield-api-production.up.railway.app
```
