# FlowShield specification review

Reviewed on December 2, 2026 against the original [v0.2 handoff](https://manus.im/share/file/ddad3b27-272c-46d8-82c8-174185192715), the [v0.3 revision](https://manus.im/share/file/5ac8c081-8f64-4357-ab00-c754b5fae999), the [Track 1 brief](https://dorahacks.io/hackathon/hskchainseoul/detail), and the deployed run ledger. Market figures below are paper results from specific windows.

## Follow the chain of evidence

| Source | What it demonstrates | Reproduce it |
| --- | --- | --- |
| Raw capture | Mainnet HSKSwap quotes and public Global depth observed in one bounded window. The checksum and asset mapping travel with the data. | [Manifest](../config/v3-demo.jsonl.manifest.json) and [JSONL observations](../config/v3-demo.jsonl) |
| Recorded PAPER plan | A selector can choose, recheck, simulate the DEX leg and hedge. The example BTC AI account completed one pair for +0.425943321118300 USDT at 0 seconds of extra delay. | [Exact plan](https://flowshield-three.vercel.app/api/v3/sessions/market-replay/plans/ccf3267a8a2e89a2c358cff768c1b80a) and [four-minute walkthrough](v0.3-demo.md) |
| Public testnet transaction | The team signed a standalone HSKSwap sale of 0.0005 WHSK for 0.032926053821518213 test USDT. The receipt and treasury balance deltas agree. The paired ETH/BTC SIM hedge is pending. | [Block explorer](https://testnet-explorer.hskchain.net/tx/0xf97ba30c63fec22491ae6339a79a927dd41f490b5cca54499602faf07a87b28d) and [raw receipt](evidence/testnet-whsk-swap-receipt.json) |
| Two-pool testnet execution | Each transaction bought and sold the same amount of test BTC or ETH across two HSKSwap pools. Both legs settled together. The team set the exit price and provided the liquidity. Autonomous discovery of a profitable spread and a Global SIM fill require separate evidence. | [BTC receipt](https://testnet-explorer.hskchain.net/tx/0x96ccaf7f147662bc8bbe85de28f82655fe50b0cb58a1efc7e46109eaa53f3953) and [ETH receipt](https://testnet-explorer.hskchain.net/tx/0x6ce94343fcb7710f9201c3a95d6e31b657e068d482ba9f8a26b580ea37b47a4f) |
| Synthetic fault injection | Adverse residual marks, partial hedges, stops and unknown outcomes are inspectable in the ledger. At zero delay the ETH AI account lost 11.315333 USDT over five settled pairs. | [Hedge lab](https://flowshield-three.vercel.app/dashboard?run=hedge-lab&view=ledger) |
| Private runner tests | Canonical receipt checks, encrypted local signing and idempotent hedge reconciliation are exercised with Anvil and mocked exchange responses. | [Funded tests](../tests/test_v3_live.py) and [recovery diagram](v0.3-live.md#inspect-and-recover) |

The following chart uses the fixed-100 DEX-sell direction in the supplied recording. A point above the 30 bps floor still requires a later recheck, inventory and a hedge. Missing samples have no priceable edge. The [figure source](figures/recorded_edges.py) recomputes it from the verified capture.

![Recorded BTC and ETH fixed-100 net edge over time relative to the 30 bps entry floor](../frontend/public/docs-media/recorded-edges.png)

## Track 1 requirements

| Requirement | Implementation and evidence |
| --- | --- |
| Monitor markets and detect spreads | ETH and BTC on chain 177. HSKSwap exact-output buys and exact-input sells use a pinned block. HashKey Global depth prices the same base quantity. The live check shows both sides, book time and a block explorer link, or a reason for rejecting the data. [Market adapter](../flowshield/v3_market.py) |
| Select, recheck and execute autonomously | Eligible candidates must pass inventory, quality and 30 bps net-edge gates. The local model learns hedge shortfall from earlier baseline outcomes and can choose WAIT. The engine rechecks the choice and simulates DEX first, followed by a CEX hedge. The baseline ladder, fixed-100 account and 0/2/5 second delays are independent comparisons. [Engine](../flowshield/v3_engine.py) and [selector](../flowshield/v3_selector.py) |
| Control trading through conversation | The workspace reads venue balances and paper P&L and accepts confirmed changes to order size, cooldown, loss budget and target assets. Settings have version checks. A running dashboard refreshes about every five seconds. A saved chat reply gives the value at the time of the question. [Chat and results API](../flowshield/v3_web.py) |
| Report performance across trade opportunities | Compare the three policies and three hedge delays on the same asset and window. Watch realized P&L, fees, zero-fill accounts, remaining inventory and unresolved exposure. Sustainable profitability needs held-out tests over longer periods. [Recorded comparison](https://flowshield-three.vercel.app/dashboard?run=market-replay&view=strategies) |
| Demonstrate risk and recovery | The hedge lab exercises adverse-price stops, partial fills, unknown outcomes and restart recovery. Each example uses labeled synthetic inputs. Recorded sessions and bounded live-data paper runs also report losses and zero trades. [Demo guide](v0.3-demo.md) |
| Connect to funded venues | A separate operator CLI implements signing, receipt checks and IOC hedge reconciliation. Local Anvil and exchange-response tests cover the interfaces. Actual mainnet deployment and authenticated fills remain open acceptance gates. [Operator guide](v0.3-live.md) |

The original WHSK/Gate experiment remains available under the legacy session UI. Its four entry thresholds and two cost models apply to that experiment. The v0.3 revision moves the main workflow to ETH/BTC, HashKey Global, 30 bps after costs and DEX-first execution. The English UI follows the later product instruction.

## Open v0.3 acceptance gates

| Priority | Finding | Evidence that would close it |
| --- | --- | --- |
| Submission | No team-funded HSK mainnet executor deployment and product-linked swap receipt are documented. Global account eligibility, actual fees and a real hedge fill are also unverified. A quoted mainnet block establishes the origin of market data. | Team-authorized deployment, verified source, executor address, plan ID, swap receipt and treasury deltas. For a LIVE pair, reconcile the authenticated spot order, individual fills, fee currencies and residual. |
| Position recovery | The hosted 60-second run ended with six comparison accounts in CEX_HEDGE_PENDING. The session status is COMPLETE because collection ended. An open plan remains unsettled. Timeout advancement requires another observation, and invoking the runner again with the completed ID returns its snapshot. | At the end of collection, drain or explicitly suspend each open plan. Verify its remaining quantity and elapsed time across a restart, and show the outstanding exposure in the session status. [Hosted session](https://flowshield-three.vercel.app/dashboard?run=seoul-live-1202) and [runner](../flowshield/v3_runner.py) |
| Continuity | Restarting a running session ID restores its ledger. A new PAPER session starts new accounts, settings and consumed-pool records. Replays with changed settings intentionally start from fresh inventory. | An explicit successor session should inherit balances, policy version and consumed states. Test an actual handoff across different IDs while preserving independent replay accounts. |
| Reproduction | The original fixed-100, zero-delay window reported one pair each, ETH +0.32410667318080 and BTC +0.369449674323200 USDT. The original input archive and reference runner were unavailable for verification. Our bundled window produces ETH zero pairs and BTC one pair at +0.9667154575025 USDT in that control. | Obtain the original raw inputs, dependencies and runner, verify their checksums, then compare the individual decisions, fills and costs. [Deployed comparison](https://flowshield-three.vercel.app/dashboard?run=market-replay&view=strategies) |
| Ledger and UI | Trade details expose residual quantity, timestamps, fees and estimated versus settled paper results. The public UI lacks a direct elapsed-unhedged-time field and a read-only reconciled LIVE results view. The private journal reports native gas and a conservative USDT gas conversion. | Show duration from confirmed DEX fill to hedge completion or observation cutoff. For approved LIVE evidence, surface reconciled results and document the gas-to-USDT valuation basis. |
| Unknown funded outcomes | The private runner reserves a transaction hash or client order ID before submission and blocks new entries on unresolved outcomes. A missing receipt or order can require operator reconciliation. The complete restart procedure including independent balance corroboration after an unknown outcome has no funded end-to-end proof. | Demonstrate a controlled recovery, correlate orders, receipts and venue balances, and prove a retry cannot duplicate either leg. [Private runner](../flowshield/v3_live.py) |
| Returns | A short positive run and a deterministic replay demonstrate execution and accounting. Sustainable profitability and a model advantage remain unestablished. | Report the same fixed policies and costs on held-out windows, with losses, zero-fill periods, outstanding exposure and baseline comparisons. |

The [funded results page](https://flowshield-three.vercel.app/dashboard?view=live) reports published verified settlements. A private operator can run a bounded funded watch, recover its original intent IDs and revalidate the chain and authenticated spot evidence for publication. [Private operator guide](v0.3-live.md)

## Original requirements with remaining differences

- **First paired-fill notification.** The v3 Dashboard can deliver the first committed pair of a live PAPER series to each visitor, with an event ID, receipt and retry on unacknowledged delivery. Synthetic sessions and replays are excluded. The original WHSK/Gate ledger records its first event separately.
- **Historical replay quality.** The legacy replay accepts `--quality-profile historical-regression` to enforce the original extra 3-second cross-venue and 5-second block-to-source skew limits. The post-quote hash check is a separate RPC call. Missing timestamp evidence rejects the observation.
- **Audit exports.** Newly recorded v3 plans carry the settings hash and book hashes. New DEX and partial CEX fill events include balances before and after the fill. Previously sealed records retain their original fields.
- **Conversation coverage.** Ask `Compare ETH position sizes of 25 and 50 USDT` for separate, timestamped DEX-buy and DEX-sell estimates based on real recorded or fresh executable quotes. A cooldown or target-asset change can constrain future entries. Future opportunity counts depend on later observations. The legacy loss-experiment opt-in remains an operator setting.
- **Historical result provenance.** The original 300-observation runs and PM experiment artifacts have not been reproduced from their original inputs. The demo guide identifies the source of the new recording and synthetic fixture. Before submission, verify that the intended judging accounts can open the repository, raw capture and linked source files.

The public deployment opens a recorded run by default when a live collector is idle. "Check live market" requests current quotes. Railway supports a supervised rolling PAPER collector with durable handoff, fork prevention and a configurable storage budget. Inspect the active run and last market timestamps before claiming a live feed. These modes have different observation windows and execution evidence.


## Review the original design decisions

The [legacy experiment](development-plan.md) explains WHSK/Gate, its eight independent accounts and the initial historical constraints. The [current architecture](v0.3-hackathon-plan.md) describes the ETH/BTC replacement, learned selector and public/private deployment boundary. The [operator guide](operator-guide.md) gives the exact commands to create a new evidence window and reproduce a recorded one.
