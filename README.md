# FlowShield

FlowShield is a conversational trading agent for the HashKey Chain Seoul hackathon. It prices ETH/USDT and BTC/USDT on HSKSwap against executable depth on HashKey Global, checks the edge after costs, and journals both legs of each paper trade. The workspace, dashboard and strategy comparison read the same ledger. [Public workspace](https://flowshield-three.vercel.app) and [judging walkthrough](docs/v0.3-demo.md)

## Run locally

From the repository root, install Python 3.12, uv and Node.js 20.9 or later. Seed the checksummed market recording and the synthetic hedge lab, then start FastAPI.

```sh
uv sync --locked
npm --prefix frontend ci
uv run python -m flowshield.v3_runner seed
uv run flowshield serve
```

Start Next.js in a second terminal.

```sh
npm --prefix frontend run dev
```

Open the [workspace](http://127.0.0.1:3000/runs/market-replay) or [dashboard](http://127.0.0.1:3000/dashboard?run=market-replay). Send `Show ETH positions and P&L`. In the sidebar choose `hedge-lab` to explore simulated fills, loss-triggered exits and recovery. The [Docs](http://127.0.0.1:3000/docs) are served from [Markdown source](frontend/content/docs). For a fresh 60-second run, keep both servers open and use a third terminal:

```sh
uv run python -m flowshield.v3_runner paper --session live-demo --seconds 60 --interval 5
```

Open [live-demo](http://127.0.0.1:3000/runs/live-demo) during collection. A repeated session ID resumes its original deadline or returns the completed run. Choose a new ID to collect another window. The original WHSK/Gate workflow is available at `/sessions/demo` after running `uv run flowshield replay --session demo`.

For a local production build use `npm --prefix frontend run build` and `FLOWSHIELD_LOCAL_MODE=1 npm --prefix frontend run start`. To select another API port, set `FLOWSHIELD_API_ORIGIN=http://127.0.0.1:8780` on Next.js and use `uv run flowshield serve --port 8780`.

Next.js on Vercel forwards allowlisted API requests to FastAPI on Railway. Server-side credentials stay on the servers. A single Railway volume holds the SQLite WAL ledger, settings, conversations, model training state and market recordings. Public replays run from sealed inputs and the local selector. Only operator-started paper sessions can use a configured external candidate selector. [Deployment and environment settings](docs/operator-guide.md)

## Legacy WHSK/Gate sessions

```sh
uv run flowshield paper --session hsk-demo
uv run flowshield export hsk-demo > data/hsk-demo.json
uv run flowshield export hsk-demo --observations > data/hsk-demo.jsonl
uv run flowshield replay --session hsk-replay --file data/hsk-demo.jsonl
```

A session collects data for 3,600 seconds by default. Add `--seconds 75` to a new session for a quick check. Keep the dashboard server running in another terminal to follow observations as they arrive. Use `paper --session hsk-demo --resume` before the original deadline to resume an interrupted session with its saved balances and ledger. Pending signals expire on resume.

The collector verifies pool and asset identity, pins both exact-size DEX quotes to the same block and walks the Gate order book for the same amount. The paper engine assumes both legs fill in full. Exports identify live market inputs, replayed observations and synthetic data. [HSK token contracts](https://docs.hskchain.net/docs/Build-on-HashKey-Chain/Token-Contracts) [Verified HSKSwap router](https://hsk.blockscout.com/address/0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3?tab=contract) [Gate API](https://www.gate.com/docs/developers/apiv4/)

## Verify DEX execution

```sh
forge test
uv run pytest -q
uv run python -m flowshield.dex_execution status
```

With Foundry and Anvil installed, `uv run pytest -q tests/test_dex_execution.py` deploys the FlowShield contract on a local test chain and exercises preflight, entry, receipt confirmation, stop-loss exit and position reconciliation. It uses mock tokens, a mock router and test quotes.

The DEX CLI's `cycle` and `reconcile` commands read observation files and a verified contract configuration. The default RPC path performs read-only checks and simulations. `--local-submit` is available on loopback Anvil chain ID 31337. The separate DEX journal updates positions from confirmed receipts. It records gas separately from quote P&L.

The [private operator CLI](docs/v0.3-live.md) accepts a verified per-asset mainnet deployment and a dedicated signer. Mainnet deployment and funded fill evidence are pending. [Hackathon requirements](https://dorahacks.io/hackathon/hskchainseoul/detail)
