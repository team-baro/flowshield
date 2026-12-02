<h1><img src="frontend/public/brand/flowshield-logo.svg" alt="FlowShield" width="213" height="48"></h1>

FlowShield is a conversational, inventory-based trading agent for **HashKey Chain Seoul, Track 1 — AI Agent Trading**. It watches ETH and BTC on HSKSwap and HashKey Global, prices both legs at the same quantity, and decides whether the spread survives fees, slippage and gas. Ask about a position, inspect the decision behind it, or change a risk limit and replay the same market window.

**[Open the workspace](https://flowshield-three.vercel.app/)  |  [Watch the 1:36 demo](https://flowshield-three.vercel.app/trading-demo.mp4)  |  [Read the interactive guide](https://flowshield-three.vercel.app/docs/dex-first-trading)**

Start with the [judge walkthrough and submission links](docs/submission.md). The public app uses real market feeds and labels paper execution. On HashKey public testnet, FlowShield bought and sold test BTC in one transaction and test ETH in another. Both used two HSKSwap pools. The team set the exit price and supplied the tokens that paid for each sale. [BTC receipt](https://testnet-explorer.hskchain.net/tx/0x96ccaf7f147662bc8bbe85de28f82655fe50b0cb58a1efc7e46109eaa53f3953) and [ETH receipt](https://testnet-explorer.hskchain.net/tx/0x6ce94343fcb7710f9201c3a95d6e31b657e068d482ba9f8a26b580ea37b47a4f). The Solidity executor also completed a separate WHSK swap. [Confirmed HSKSwap transaction](https://testnet-explorer.hskchain.net/tx/0xf97ba30c63fec22491ae6339a79a927dd41f490b5cca54499602faf07a87b28d)

It opens without a login or wallet. The screen below shows a recorded BTC position and a proposed change to the order cap. The user can review the change before it takes effect.

[![FlowShield workspace answering a BTC inventory question and asking the user to confirm a 25 USDT position cap](frontend/public/docs-media/workspace.png)](https://flowshield-three.vercel.app/runs/market-replay)

## Three minutes with the agent

| Time | Action | What to look for |
| --- | --- | --- |
| 0:00–0:45 | Open **Overview** and select **Check live market** for BTC or ETH. [Market dashboard](https://flowshield-three.vercel.app/dashboard?run=market-replay) | The live panel shows buy and sell totals on both venues for one quantity, the book time and a HashKey Chain block link. If a feed is stale, the panel shows the reason. The recording stays available. |
| 0:45–1:45 | Open **Decision ledger** and select **BTC / ccf3267**. [Recorded ledger](https://flowshield-three.vercel.app/dashboard?run=market-replay&view=ledger) | Follow the AI-selected 50 USDT candidate from its initial quote through the block recheck, simulated DEX sale and CEX buy. Compare expected net with settled P&L. |
| 1:45–3:00 | Open the **hedge lab**. Ask `Set position size to 25 USDT`, select **Confirm change**, then **Replay with settings**. [Hedge lab workspace](https://flowshield-three.vercel.app/runs/hedge-lab) | The settings version advances. The replay applies the new cap to the same inputs. The lab uses synthetic shocks so reviewers can also inspect partial hedges, stops and unknown outcomes. |

Other supported requests include `Show BTC positions and P&L`, `Set trade cooldown to 20 seconds`, `Set risk appetite to 0.5 USDT` and `Target ETH only`. Chat history is private to the browser visitor within the run. Confirmed paper settings are shared by participants in that run. [Chat guide](https://flowshield-three.vercel.app/docs/chat-controls)

## One decision, down to the cash flows

In the bundled mainnet recording, the **BTC AI ladder, zero added hedge delay**, selected a DEX sale of **0.00083 BTC**. It checked the trade again at block **30,929,504**. In the paper ledger, the DEX leg received **50.151566 USDT** and the CEX hedge spent **49.715622 USDT**, including its fee. After **0.010000 USDT** of modeled gas, the pair settled at **+0.425943 USDT**. The 0.05 USDT planning reserve is reported separately. [Full plan and chronological events](https://flowshield-three.vercel.app/api/v3/sessions/market-replay/plans/ccf3267a8a2e89a2c358cff768c1b80a) and [recheck block on HashKey Chain](https://hsk.blockscout.com/block/0xee7aa894661198f59b86e0e4127a72343b67799424de65915643829e70327778)

The fixed-100 control illustrates why the two assets behaved differently. Across the recorded window, the BTC sell-on-DEX edge cleared the 30 bps floor at every valid observation. ETH stayed below it, and two ETH reads were rejected as stale. Seven qualifying BTC quotes still yielded only **one** completed pair in that control. Inventory, rechecks and the consumed pool state constrain entries.

![Net executable edge for selling on HSKSwap in the fixed-100 control. BTC observations range from about 92 to 95 bps. ETH ranges from about 23 to 28 bps, below the 30 bps floor, with two stale observations.](frontend/public/docs-media/recorded-edges.png)

At zero added delay the independent BTC accounts settled at +0.425943 USDT for the AI ladder, +0.525930 for the highest-edge ladder, and +0.966715 for fixed-100. Each started with its own inventory. This window provides a reproducible comparison. Establishing a sustained return or a model advantage requires additional out-of-sample runs. [Strategy comparison](https://flowshield-three.vercel.app/dashboard?run=market-replay&view=strategies) and [figure source](docs/figures/recorded_edges.py)

## How the agent trades

```mermaid
flowchart TD
    A["HSKSwap on chain 177<br/>Block-pinned quotes"] --> C["Price identical base quantities<br/>at the 25 / 50 / 100 USDT ladder"]
    B["HashKey Global spot<br/>Timestamped WebSocket depth"] --> C
    C --> D{"Fresh data, inventory<br/>and at least 30 bps after costs?"}
    D -->|No| W["Record WAIT and the reason"]
    D -->|Yes| E["Selector returns an eligible ID or WAIT"]
    E -->|Candidate| F{"Recheck quantity, risk settings,<br/>new book and new block"}
    E -->|WAIT| W
    F -->|Fails| W
    F -->|Passes| G["Paper DEX fill"]
    G --> H["Hedge the filled base quantity<br/>using a later CEX book"]
    H -->|Complete| I["Settle cash flows and P&L"]
    H -->|Partial or unknown| J["Track residual exposure<br/>and apply stop or pause rules"]
```

The built-in selector learns the historical difference between rechecked and settled outcomes from earlier baseline trades for each asset and direction. On a cold start it can wait. The deterministic risk engine owns quantities, inventory checks and execution limits. The ledger keeps the selected candidate and its later recheck together. [Engine](flowshield/v3_engine.py) and [selector](flowshield/v3_selector.py)

The public deployment runs a TypeScript Next.js frontend on Vercel and FastAPI on Railway. One persistent SQLite WAL volume supports a single application instance. Dashboard opens the active live-data PAPER window while the collector is running. Its independent [Funded results](https://flowshield-three.vercel.app/dashboard?view=live) view serves receipt-verified team executions when published. In Workspace ask `Show funded P&L` to read the same evidence. The private operator CLI uses a separate journal and signer. Mainnet executor deployment, a funded swap receipt and an authenticated Global hedge fill are pending. The signing path was exercised on local Anvil and on public testnet. The [testnet dashboard](https://flowshield-three.vercel.app/dashboard?view=testnet) links both two-pool trades, the standalone WHSK swap and the two strategy executor deployments. [Operator guide](docs/operator-guide.md), [step-by-step funded setup](https://flowshield-three.vercel.app/docs/funded-setup), [private execution guide](docs/v0.3-live.md) and [acceptance review](docs/spec-coverage.md)

## Run the demo locally

Install Python 3.12, uv and Node.js 20.9 or later. From the repository root, start the API in one terminal.

```sh
uv sync --locked
uv run python -m flowshield.v3_runner seed
uv run flowshield serve
```

Start the web app in a second terminal.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open the [local workspace](http://127.0.0.1:3000/). Seeding creates the recorded market run and the synthetic hedge lab. To collect fresh public quotes and observe the agent while it runs, start a 60-second paper session in another terminal and open its dashboard. [Local live-demo dashboard](http://127.0.0.1:3000/dashboard?run=live-demo)

```sh
uv run python -m flowshield.v3_runner paper --session live-demo --seconds 60 --interval 5
```

For another window using the same inventory, add `--continue-from live-demo` and a new session ID. Continuous collection, restart recovery and the disk budget are described in the [operator guide](docs/operator-guide.md). Reusing the ID of a completed run returns its existing ledger. A completed collection window can contain unsettled trades. Check the open position and residual before reading settled P&L. [Session modes](https://flowshield-three.vercel.app/docs/session-modes)

### Verify the build and replay

Install Foundry, including Forge and Anvil, for the contract and local signing checks.

```sh
uv run --locked pytest -q
forge test
npm --prefix frontend run build
npm --prefix frontend run typecheck
npm --prefix frontend run check:copy
```

The recording and its digest are checked in. Rebuild the chart with `uv run docs/figures/recorded_edges.py`. To run the legacy WHSK/Gate experiment, seed it with `uv run flowshield replay --session demo` and open [the legacy workspace](http://127.0.0.1:3000/sessions/demo). [Recording manifest](config/v3-demo.jsonl.manifest.json)

## Documentation

| For | Start here |
| --- | --- |
| Judges | [Demo walkthrough](docs/v0.3-demo.md), [Track 1 evidence](https://flowshield-three.vercel.app/docs/hackathon-track), [requirements and remaining gaps](docs/spec-coverage.md) |
| Developers | [Architecture and implementation plan](docs/v0.3-hackathon-plan.md), [original WHSK/Gate design](docs/development-plan.md), [English web guides](frontend/content/docs/en) |
| Operators | [Deployment, persistence and recovery](docs/operator-guide.md), [funded execution prerequisites](docs/v0.3-live.md) |

The app ships in English. UI text, accessibility labels and metadata use [typed message keys](frontend/src/i18n/en). Assistant reply templates and public API messages use a [server catalog](flowshield/locales/en.json). Each web guide has a stable slug and a [locale-specific Markdown file](frontend/content/docs/en). Screenshots and diagrams open at full size from the hosted guides.

For a rehearsal with test tokens, open the [Testnet dashboard](https://flowshield-three.vercel.app/dashboard?view=testnet) and follow the [chain 133 and Global SIM operator guide](docs/testnet.md).
