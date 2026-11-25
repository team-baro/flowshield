## Track requirements

FlowShield targets the Seoul HSK Chain Horizon Hackathon Track 1 for AI Agent Trading. The track covers market monitoring, spread and arbitrage signals, an automated DEX execution flow, risk and stop-loss controls, and conversational access to positions and P&L. Use the official page for eligibility, deadlines, and submission instructions. [DoraHacks Track 1](https://dorahacks.io/hackathon/hskchainseoul/detail#tracks-and-prize-breakdown)

## What the demo can show

| Track capability | FlowShield evidence |
| --- | --- |
| Market and on-chain monitoring | Public Gate inputs, HSKSwap quotes tied to a block, and same-size comparisons in the dashboard. |
| Spread signals and decisions | Cost-adjusted edge, threshold comparison, and recorded reasons for rejected inputs or signals. |
| Conversational controls | Read paper positions and P&L, or confirm changes to position size, trade cooldown, loss budget, and the HSK target. |
| Risk controls and stop-loss | Paper gates act on the recorded decision. A separate Anvil test exercises a guarded swap, stop-loss exit, and confirmed receipts. |
| Automated HSK mainnet execution | The linked implementation has read-only preflight support. Deployment and signed execution evidence remain pending. |

Operating eligibility and submission details depend on the official event rules. [DoraHacks submission requirements](https://dorahacks.io/hackathon/hskchainseoul/detail#submission-requirements)

## Walkthrough for reviewers

1. Open the [workspace](/sessions/demo) and query positions, P&L, and the reason for a decision.
2. Inspect an event and its source observation. Call out the session badge and the recorded pair when presenting the results.
3. Propose one [paper control change](/docs/chat-controls) and confirm it. Show the new configuration version.
4. Open the [dashboard](/dashboard?session=demo), compare base and stress costs, and export the ledger.
5. Present the [local execution test](/docs/execution-boundary) independently of the paper results. Attach a mainnet contract address, source verification, and signed transaction receipt when available.

Report the observation window, fee assumptions, fills, and failures with any numerical result. A demo can verify behavior and traceability. Sustained profitability requires broader market runs and observed execution costs.
