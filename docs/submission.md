# FlowShield

**Track 1. AI Agent Trading**  
**Tagline** — A conversational trading agent that checks whether a DEX spread survives the hedge.

[Watch the demo](https://flowshield-three.vercel.app/trading-demo.mp4) | [Git repository](https://github.com/team-baro/flowshield) | [Try the app](https://flowshield-three.vercel.app/) | [View the confirmed swap](https://testnet-explorer.hskchain.net/tx/0xf97ba30c63fec22491ae6339a79a927dd41f490b5cca54499602faf07a87b28d)

## Project description

A spread between two displayed prices can disappear once an order consumes liquidity, pays fees or waits for a hedge. FlowShield compares HSKSwap quotes with HashKey Global spot depth for the same quantity of ETH or BTC. A learned selector can choose a trade or wait. Before execution, the risk engine checks the price again on a later block and order book. The ledger ties the decision to both legs, fees, remaining exposure and settled profit or loss.

The conversational workspace lets a user inspect a position and adjust the position cap, trade frequency, loss budget or target assets. A proposed change takes effect after confirmation. Replaying the same inputs makes the effect of a new limit visible.

## Demo walkthrough

The 96-second English video includes captions and visible pointer interactions. The public dashboard and source are available without an account.

| Time | What to inspect |
| --- | --- |
| 0:00 | Follow a BTC decision across HSKSwap and HashKey Global. |
| 0:03 | Ask the workspace for BTC positions and P&L. |
| 0:15 | Compare the AI ladder with two other sizing strategies on the same recorded market. |
| 0:29 | Open the BTC plan and its hedge timeline. The recorded pair earned +0.425943 USDT in paper execution. |
| 0:43 | Inspect the loss when the synthetic hedge lab shocks the price. |
| 0:54 | Set a 25 USDT cap in chat, confirm it and replay the observations. |
| 1:04 | Inspect block-pinned ETH and BTC testnet quotes. |
| 1:18 | Follow the standalone swap to its public receipt on Blockscout. |

## Evidence behind the demo

- Each receipt shows a complete buy and sale in one HSKSwap transaction. In the BTC example, the first pool sold 2 satoshis for 0.001600 tUSDT. The second pool bought both satoshis for 0.001751 tUSDT. ETH followed the same sequence. The team funded the second pool and set its price in each rehearsal. The difference measures the swap proceeds before gas and excludes the team's liquidity position. An independently occurring spread and a Global SIM hedge still require separate evidence. [BTC receipt](https://testnet-explorer.hskchain.net/tx/0x96ccaf7f147662bc8bbe85de28f82655fe50b0cb58a1efc7e46109eaa53f3953) | [ETH receipt](https://testnet-explorer.hskchain.net/tx/0x6ce94343fcb7710f9201c3a95d6e31b657e068d482ba9f8a26b580ea37b47a4f)

- The recorded BTC plan sold 0.00083 BTC on the DEX and bought the corresponding quantity on Global in the paper ledger. The ledger records the later recheck, exchange fee and modeled gas. [Recorded plan](https://flowshield-three.vercel.app/api/v3/sessions/market-replay/plans/ccf3267a8a2e89a2c358cff768c1b80a)
- On HashKey public testnet, the team used its executor to sell 0.0005 WHSK for 0.032926053821518213 test USDT in block 36,513,988. The token transfers matched the treasury balance changes. The executor was paused after this standalone DEX rehearsal. [Raw receipt](evidence/testnet-whsk-swap-receipt.json) | [Testnet dashboard](https://flowshield-three.vercel.app/dashboard?view=testnet)
- The ETH and BTC executors have public testnet deployment receipts. Their first matched DEX and Global SIM settlement is pending. Mainnet provides market observations. A live mainnet execution and sustained profitability have yet to be demonstrated. [Execution guide](testnet.md)

## Build assets and resources

[Square logo PNG](submission-assets/flowshield-icon.png) | [Cover image](submission-assets/flowshield-cover.jpg) | [Workspace screenshot](../frontend/public/docs-media/workspace.png) | [Architecture diagram](../README.md#how-the-agent-trades) | [Reproduction guide](v0.3-demo.md)

## Registration and demo-day readiness

The organizer lists December 3, 2026 at 13:00 KST as the joint registration and submission deadline. The event form asks for a Build and a track. The organizer gives on-site presenters priority when selecting teams. The builder should answer attendance, teammate and agreement fields for their own team. [Official submission requirements](https://dorahacks.io/hackathon/hskchainseoul/detail#submission-requirements)

Selected demo teams must deploy a smart contract on HashKey Chain mainnet. Prize receipt also requires a mainnet deployment. The team simulated the executor constructor on chain 177 at block 30,933,842. The estimated fee at that block was approximately 0.779 HSK. The deployment transaction and address are pending. Repeat the estimate with the team's actual public roles and the current fee before signing. [Estimate record](evidence/mainnet-deployment-estimate.json) | [Deployment guide](funded-setup.md)
