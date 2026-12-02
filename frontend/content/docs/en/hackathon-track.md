## Review the trading loop in three minutes

FlowShield addresses the AI Agent Trading track with two markets on HashKey Chain. It compares exact-size ETH and BTC quotes on HSKSwap with executable spot depth on HashKey Global. The public demo runs the decisions, risk checks, fills and account ledger in paper mode. [Official track description](https://dorahacks.io/hackathon/hskchainseoul/detail)

| Time | What to do | What to look for |
| --- | --- | --- |
| 0:00 | Open the [market recording](/dashboard?run=market-replay), expand **Market record** for BTC, then choose **Check live market**. | Compare the recorded block and book timestamps with the on-demand quote's timestamps. |
| 0:40 | Open the [Decision ledger](/dashboard?run=market-replay&view=ledger), filter to **AI ladder** and **0 s**, and open the BTC plan starting with `ccf3267`. | The selected 0.00083 BTC opportunity passed a later price recheck. Its paper DEX sale and CEX hedge settled +0.425943 USDT with zero residual BTC. |
| 1:20 | Open the [synthetic hedge lab](/dashboard?run=hedge-lab&view=ledger) and inspect the ETH plan starting with `91aa127`. | An adverse move after entry triggered the stop-loss path. Hedge completion closed the 0.05 ETH exposure at a loss of 16.687691 USDT. |
| 2:00 | In the [lab Workspace](/runs/hedge-lab), ask `Show ETH positions and P&L`, then `Set position size to 25 USDT`. Confirm the proposal and select **Replay with settings**. | The new replay applies the cap to candidate selection. Compare the two runs' chosen sizes, completed pairs and settled P&L. |

For a presentation without network access to the venues, the local seed includes the recording and synthetic lab. The live probe requires both venue connections. [Quickstart](/docs/quickstart)

## Trace the track requirements

| Track requirement | Inspect in FlowShield |
| --- | --- |
| Monitor markets and analyze on-chain data | Exact-input sales, exact-output buys, block numbers and Global depth for the same rounded quantity. [Market record](/dashboard?run=market-replay) |
| Detect spread opportunities and generate signals | The 25, 50 and 100 USDT ladder evaluates both directions with depth, fees, gas, slippage and a reserve. The selector chooses an eligible candidate or waits. [Trading rules](/docs/dex-first-trading) |
| Execute autonomously and manage positions | Each paper plan links the recheck, DEX fill, CEX hedge and venue balances. The separate private runner journals signed transaction intent and reconciles the spot order. [Execution boundary](/docs/execution-boundary) |
| Enforce risk controls and stop-loss rules | The lab exposes partial fills, residual exposure, stops and uncertain confirmations. Inspect an outstanding hedge after a bounded session ends. [Outstanding hedges](https://flowshield-three.vercel.app/dashboard?run=seoul-live-1202&view=strategies) |
| Show P&L and adjust activity in conversation | Ask about positions, realized results and waits. Change the position cap, trade cooldown, loss budget or target assets and confirm the new settings. [Chat controls](/docs/chat-controls) |

## Read the spread before drawing conclusions

![Fixed-100 DEX sell edges from the bundled recording, with seven BTC observations above the 30-basis-point threshold, five usable ETH observations below it and two stale ETH books](/docs-media/recorded-edges.png)

The chart prices a single direction at a fixed size in the 35-second recording. Each point represents an observation. A completed pair also needs an eligible account, a fresh recheck and a filled hedge. Compare the AI ladder, deterministic baseline and fixed-100 control at the same delay to see how their actual decisions differ. [Strategy comparison](/dashboard?run=market-replay&view=strategies)

## Read the two HSKSwap receipts

Open **Confirmed two-pool trades** on the Testnet dashboard. Choose BTC to follow one purchase and sale from start to finish. Both swaps share one transaction hash. [Testnet dashboard](/dashboard?view=testnet)

| Step | BTC example |
| --- | --- |
| Buy in pool A | The wallet spent 0.001600 tUSDT to buy 2 satoshis of test BTC. |
| Sell in pool B | The router sold both satoshis for 0.001751 tUSDT. If this sale had failed, the purchase would have reverted too. |

The second receipt follows the same route structure for test ETH. For each trade the team set pool B's price, supplied its liquidity and withdrew it after the trade. The wallet's swap proceeds exclude gas and the team's liquidity position. These receipts establish on-chain execution under those conditions. A naturally occurring profitable spread and a HashKey Global hedge require separate evidence. [BTC receipt](https://testnet-explorer.hskchain.net/tx/0x96ccaf7f147662bc8bbe85de28f82655fe50b0cb58a1efc7e46109eaa53f3953) and [ETH receipt](https://testnet-explorer.hskchain.net/tx/0x6ce94343fcb7710f9201c3a95d6e31b657e068d482ba9f8a26b580ea37b47a4f)

## Scope of the evidence

The market recording demonstrates decision traceability. The synthetic stop demonstrates how a loss reaches the ledger. Sustained profitability would require longer out-of-sample market windows, fees, gas, delayed and partial hedges, and every open exposure. Each run starts fresh comparison accounts.

The team used its Solidity executor on HashKey public testnet to swap 0.0005 WHSK for 0.032926053821518213 test USDT at block 36,513,988. This standalone DEX rehearsal records a confirmed swap and reconciled token amounts. The ETH/BTC paired SIM hedge remains pending. [Testnet swap receipt](https://testnet-explorer.hskchain.net/tx/0xf97ba30c63fec22491ae6339a79a927dd41f490b5cca54499602faf07a87b28d). Verification of a funded mainnet pair still needs a deployed executor address, a canonical swap receipt, the authenticated exchange order and fills, and a reconciliation of both venue balances. [DEX execution boundary](/docs/execution-boundary)
