## Track requirements

FlowShield targets the Seoul HSK Chain Horizon Hackathon Track 1 for AI Agent Trading. The track covers market monitoring, spread and arbitrage signals, an automated DEX execution flow, risk and stop-loss controls, and conversational access to positions and P&L. Use the official page for eligibility, deadlines, and submission instructions. [DoraHacks Track 1](https://dorahacks.io/hackathon/hskchainseoul/detail#tracks-and-prize-breakdown)

## What the demo can show

| Track capability | FlowShield evidence |
| --- | --- |
| Market and on-chain monitoring | HashKey Global spot depth, HSKSwap quotes at a recorded block and same-quantity comparisons for ETH and BTC. Earlier HSK runs use Gate. |
| Spread signals and decisions | Eligible size ladder, bounded model selection, fresh recheck and a decision ledger with costs and wait reasons. |
| Conversational controls | Read paper positions and P&L, or confirm changes to position size, trade cooldown, loss budget, and ETH or BTC targets. |
| Risk controls and stop-loss | Paper accounts show incomplete hedges, exposure, stop-loss decisions and reconciliation. A separate Anvil test exercises a guarded swap, stop-loss exit, and confirmed receipts. |
| Automated HSK mainnet execution | The linked implementation has read-only preflight support. Deployment and signed execution evidence remain pending. |

Operating eligibility and submission details depend on the official event rules. [DoraHacks submission requirements](https://dorahacks.io/hackathon/hskchainseoul/detail#submission-requirements)

## Walkthrough for reviewers

1. Open the [recorded workspace](/runs/market-replay), inspect the market source and ask why the agent waited.
2. Switch to the [synthetic hedge lab](/runs/hedge-lab) for fills and injected faults. Open Decision ledger and follow a trade through its recheck, DEX fill and hedge.
3. Propose one [paper control change](/docs/dex-first-trading) and confirm it. Show the new configuration version.
4. Choose **Replay with settings**, compare strategies at different hedge delays and download the results.
5. Present the [local execution test](/docs/execution-boundary) independently of the paper results. Attach a mainnet contract address, source verification, and signed transaction receipt when available.

Report the observation window, fee assumptions, fills, and failures with any numerical result. A demo can verify behavior and traceability. Sustained profitability requires broader market runs and observed execution costs.
