# Rehearse a DEX-first pair on chain 133

Open the [Testnet dashboard](https://flowshield-three.vercel.app/dashboard?view=testnet). Each 25 tUSDT quote identifies the testnet block and pool. The testnet worker uses the pinned HSKSwap factory, router, Quoter, test tokens and the Global SIM REST and WebSocket origins. The HSKSwap and Global SIM settlement panel requires both a canonical DEX receipt and authenticated SIM fills. The separate [two-pool trades](#confirmed-two-pool-trades-without-global-sim) have public receipts for both DEX legs. [Chain settings](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/network-info) and [SIM access](https://hashkeyglobal-apidoc.readme.io/reference/test-our-sandbox).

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

## Confirmed testnet deployments

The ETH and BTC executors were deployed on chain 133 and their runtime hashes were checked against the simulated constructor output. Each started paused, with a 26 tUSDT quote cap.

| Market | Executor | Deployment block |
| --- | --- | --- |
| ETH | `0x09b991c2c8caa51d9eb9dd8752f7736c3b8eb9f3` | [36,513,236](https://testnet-explorer.hskchain.net/tx/0x9599131b8d4d97906f3144777d3f92340b2b8ee351e59b750d608eddadb09719) |
| BTC | `0x03624577d050cd6c6b2120ae49b6abc27704ff63` | [36,513,255](https://testnet-explorer.hskchain.net/tx/0xc6c89bf0fb56581612f0910a653dc8e5186d0b89e547ce7e2f327d7098d992d4) |

## Verified standalone HSKSwap execution

At block 36,513,988 on chain 133, a separate FlowShield executor sold 0.0005 WHSK for 0.032926053821518213 test USDT through the 0.3% pool at `0xc076fb478b77633736738579c7f48d2539604a50`. The output token in this pool uses 18 decimals. The transaction's executor event and pool swap agree with the treasury balance changes. The operator then paused the executor at `0xe0266261499a7f2601dabeebffc9c2fba5873dae`. Remaining treasury-to-executor and executor-to-router spending allowances were zero. [Swap receipt](https://testnet-explorer.hskchain.net/tx/0xf97ba30c63fec22491ae6339a79a927dd41f490b5cca54499602faf07a87b28d), [raw RPC receipt](evidence/testnet-whsk-swap-receipt.json) and [pause transaction](https://testnet-explorer.hskchain.net/tx/0xafe7056ec5fff079ebc6f5c0ae48c2caac53c6c6fbf7c0c3eb8a8f7f148233bf).

This rehearsal exercised the DEX leg with test assets. The ETH/BTC strategy uses separate pools with 6-decimal tUSDT. Its first paired testnet swap and authenticated Global SIM hedge are pending.

## Confirmed two-pool trades without Global SIM

FlowShield exchanged 0.055 test HSK for the test USDT used by a separate set of public BTC and ETH pools. Each transaction bought the test base asset in an existing 0.30% HSKSwap pool and sold the full amount in a 0.05% pool in the same router call. A minimum output applied to the complete route. The team priced and supplied the exit liquidity and withdrew it after settlement. This demonstrates atomic execution under a controlled spread. The swap amounts exclude gas and the cost to the team as liquidity provider.

| Asset | Test USDT in | Base bought and sold | Test USDT out | Gas (test HSK) | Receipt |
| --- | ---: | ---: | ---: | ---: | --- |
| BTC | 0.0016 | 0.00000002 | 0.001751 | 0.000255572317 | [Block 36,515,091](https://testnet-explorer.hskchain.net/tx/0x96ccaf7f147662bc8bbe85de28f82655fe50b0cb58a1efc7e46109eaa53f3953) |
| ETH | 0.00044 | 0.000000174579136611 | 0.000482 | 0.000238747509 | [Block 36,515,114](https://testnet-explorer.hskchain.net/tx/0x6ce94343fcb7710f9201c3a95d6e31b657e068d482ba9f8a26b580ea37b47a4f) |

### How to read the BTC receipt

1. Open the BTC block link above and select **Logs**. Find the two `Swap` events by matching their emitting addresses to `pool_in` and `pool_out` in the evidence file.
2. Read the amounts from each pool's perspective. The first pool received 1,600 raw tUSDT units and released 2 satoshis. The second received those 2 satoshis and released 1,751 raw tUSDT units. This tUSDT has six decimals.
3. Both events share one transaction hash. A failure on the return swap would revert the purchase too. The wallet's BTC balance was the same before and after this transaction.

The 151 raw units are the difference between the wallet's two swap amounts. The team also funded the pool that paid the higher price and paid gas in test HSK. Assessing a trading strategy's profit would require accounting for both positions and gas against independently available prices. The ETH receipt records the same sequence with test ETH. The evidence file includes each pool address and the transactions that added and withdrew the team's liquidity. [Evidence file](../frontend/public/evidence/testnet-dex-roundtrips.json)
