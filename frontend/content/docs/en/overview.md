## Follow one trade

FlowShield watches HSKSwap and HashKey Global for a price difference large enough to cover both legs of a trade. A paper account holds cash and the base asset at each venue. When the agent finds an eligible entry, it rechecks both prices, executes the DEX leg in the simulator and hedges the resulting inventory against a later exchange book.

In the bundled market recording the zero-delay AI account sold **0.00083 BTC on HSKSwap** and hedged it on Global. Its expected net was **+0.475930 USDT**. After the hedge the account settled **+0.425943 USDT**, with zero residual BTC. The ETH AI account completed zero pairs in the same recording. Both results are inspectable. [Open the recorded ledger](/dashboard?run=market-replay&view=ledger)

![FlowShield dashboard showing the recorded ETH and BTC markets, source timestamps and HSKSwap quotes](/docs-media/market-overview.png)

1. Open **Decision ledger**, choose **AI ladder** and **0 s**, and select the BTC plan starting with `ccf3267`.
2. Expand **Candidate selection** and **Fresh quote recheck**. The recheck used HashKey block 30,929,504.
3. Read the plan timeline to see when the paper DEX fill occurred and which exchange book supported the hedge. [1:46 narrated and captioned walkthrough](/trading-demo.mp4)

## Try the agent

| Question | Where to look |
| --- | --- |
| What would the two venues quote now? | Choose **Check live market** under either asset in [Overview](/dashboard?run=market-replay). |
| How much inventory and P&L does the agent have? | Type `Show BTC positions and P&L` in [Workspace](/runs/market-replay). |
| What happens after only part of a hedge fills? | Open a plan in the [synthetic hedge lab](/dashboard?run=hedge-lab&view=ledger). |
| How would a smaller position affect the outcome? | Confirm a 25 USDT size cap, then replay the same input. [Chat and risk controls](/docs/chat-controls) |

## Start locally

Seed the recording and the synthetic lab to review both without venue credentials. To observe a new market window, run a bounded public-data collector alongside the API. [Quickstart](/docs/quickstart)

## Hackathon track

The public workspace uses paper orders. The private operator runner can sign a bounded swap and reconcile a Global hedge. The available evidence includes mainnet market reads, local chain tests and exchange-response tests. A funded mainnet swap and authenticated hedge are pending submission evidence. [Track 1 review](/docs/hackathon-track)
