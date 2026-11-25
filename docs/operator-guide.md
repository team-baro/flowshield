# FlowShield operator guide

FlowShield tracks the same trade size on HSKSwap and Gate. The workspace shows paper positions, trade decisions, and their source observations. The Next.js frontend and Python FastAPI backend live in the same repository.

## Run locally

Use Python 3.12, uv, and Node.js 20.9 or later. Run the commands from the repository root.

In the first terminal, seed the demo and start the API on port 8000.

```sh
uv run --locked flowshield replay --session demo
uv run --locked flowshield serve
```

If the `demo` session already exists, reuse it or choose a new session name. In the second terminal, install the frontend dependencies and start Next.js on port 3000.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

- [Demo workspace](http://127.0.0.1:3000/sessions/demo)
- [Demo dashboard](http://127.0.0.1:3000/dashboard?session=demo)
- [In-app docs](http://127.0.0.1:3000/docs)
- [FastAPI reference](http://127.0.0.1:8000/docs)

Start both processes from the same checkout. When passing a custom `--db` to the Python CLI, use the same path to seed or collect data and serve it. Next.js forwards `/api/*` to `http://127.0.0.1:8000` by default. Set `FLOWSHIELD_API_ORIGIN` before starting Next.js if the API uses a different origin.

To run a production build on your machine, run `npm --prefix frontend run build` followed by `FLOWSHIELD_LOCAL_MODE=1 npm --prefix frontend run start`. Use this flag only on loopback. Hosted preview credentials and required server environment variables are listed in the [README](../README.md#run-locally).

## Deploy the backend on Railway

Deploy the root Dockerfile to one API replica and mount a Railway volume at `/data`. The app stores SQLite at `/data/flowshield.sqlite3` and uses the same volume for the WAL. It requires the volume at startup. Set `PORT` to the service port, configure `/healthz` as the health check, and allow `healthcheck.railway.app` alongside the service's exact hostname in `FLOWSHIELD_ALLOWED_API_HOSTS`.

Set a dedicated `FLOWSHIELD_API_TOKEN` with at least 32 URL-safe characters. Application requests require the token. Keep it in server-side variables and configure the Next.js gateway with the same token and the backend's HTTPS origin. Health checks report whether the API can read the ledger. FastAPI's interactive docs are disabled in this deployment.

Set `FLOWSHIELD_SEED_DEMO=1` to initialize a new ledger with synthetic data. When a ledger already exists, the API opens it as-is. Upload only the Docker build inputs and exclude local databases, environment files, and frontend build artifacts.

## Read the session badge

| Mode | Data source | Trading results |
| --- | --- | --- |
| Synthetic demo | Built-in synthetic quotes | Simulated fills and balances |
| Replay | Recorded observations loaded from an export | New paper decisions evaluated against recorded inputs |
| Paper trading | Live public HSKSwap and Gate quotes | Simulated fills and balances |

Paper trading models both legs of a paired trade as filling in full. Each threshold and cost-model combination has its own paper account. Balances and P&L are simulation outputs. Zero fills are a valid result.

To collect a short window of public market data, leave the web app and API running and use another terminal.

```sh
uv run --locked flowshield paper --session hsk-paper --seconds 75
```

Open [the session workspace](http://127.0.0.1:3000/sessions/hsk-paper) or [the matching dashboard](http://127.0.0.1:3000/dashboard?session=hsk-paper). Leave out `--seconds` for the configured session length. A session can be resumed before its original deadline with `uv run --locked flowshield paper --session hsk-paper --resume`.

## Ask questions and confirm changes

`Show my positions and P&L`, `Why was a trade rejected?`, and `Compare strategies` read the selected session's ledger and paper accounts. Follow-ups such as `What about stress costs?` and `What about +5 bps?` use the earlier question in the same conversation.

| Control | Tested English prompt | Effect after confirmation |
| --- | --- | --- |
| Position size | `Set position size to 25 USDT` | Sets target order notional above 0 and up to 250 USDT. |
| Trade cooldown | `Set trade cooldown to 20 seconds` | Sets the minimum time between confirmed paper fills for each account. Zero removes the cooldown. Polling has its own interval. |
| Loss budget | `Set loss budget to 1 USDT` | Caps cumulative simulated losses per account above 0 and up to 2 USDT. |
| Target asset | `Disable HSK` or `Enable HSK` | Pauses or resumes paper entries for HSK / USDT, the only supported market pair. |

The assistant shows the proposed values before applying them. Select **Confirm change** to save a new configuration version. In a running paper session, the new settings apply from the next signal. In a completed demo, the saved version shows that confirmation worked. Use a running paper session to observe its effect on new decisions.

## Inspect and export the evidence

1. Open an **Event** link from the assistant's answer or the dashboard ledger. Check the decision, reason, and configuration version.
2. Follow the linked **Observation** to inspect the timestamp, source block, Gate order book ID, and exact-size quotes. Expand **Raw data** to see the stored payload.
3. Select **Export session** on the dashboard to download the paper accounts, configuration versions, observations, and events as JSON.

To export observations for replay, write a JSONL file and import it under a new session name.

```sh
uv run --locked flowshield export hsk-paper --observations > data/hsk-paper.jsonl
uv run --locked flowshield replay --session hsk-replay --file data/hsk-paper.jsonl
```

## DEX execution boundary

The workspace controls the paper engine. The separate DEX CLI performs read-only mainnet checks and preflight simulations. Submission is available on local loopback Anvil chain ID 31337. Its execution journal settles positions from confirmed receipts. Mainnet deployment and signed execution have no verified evidence.

The [AI Agent Trading track](https://dorahacks.io/hackathon/hskchainseoul/detail#tracks-and-prize-breakdown) covers market monitoring, on-chain signal analysis, autonomous execution, risk controls, and conversational access. Use the dashboard and chat to demonstrate observation, decision evidence, and paper controls. Anvil tests cover local execution and stop-loss. Sustained profitability, autonomous mainnet orders, and mainnet deployment require separate evidence.

With Foundry and Anvil installed, run the local integration tests from the repository root.

```sh
forge test
uv run --locked pytest -q tests/test_dex_execution.py
```
