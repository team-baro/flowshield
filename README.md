# FlowShield

FlowShield monitors WHSK/USDT on HSKSwap and HSK/USDT on Gate at the same trade size. The conversational workspace shows paper positions, P&L and ledger evidence. The dashboard compares four entry thresholds (+30, +5, 0 and -10 bps) under base and stress costs. [Development plan](docs/development-plan.md)

## Run locally

Use Python 3.12, uv and Node.js 20.9+. The web app uses the Next.js App Router, TypeScript and shadcn/ui. The Python API, collector and contracts live in the same repository and have their own build tools.

```sh
uv sync --locked
npm --prefix frontend ci
uv run flowshield replay --session demo
uv run flowshield serve
```

Start the web app in a second terminal.

```sh
npm --prefix frontend run dev
```

Open the [workspace](http://127.0.0.1:3000/sessions/demo), [dashboard](http://127.0.0.1:3000/dashboard?session=demo) or [Docs](http://127.0.0.1:3000/docs). Ask "Show my positions and P&L" and follow with "What about stress costs?". Enter "Set trade cooldown to 20 seconds", then select "Confirm change" to save a new settings version. Reopen the thread from conversation history to inspect the saved reply and settings status.

Use the dashboard sidebar to switch from the market overview to strategy accounts or the decision ledger. The Docs sidebar links to the quickstart, session modes, chat controls, dashboard evidence, DEX execution, deployment, and hackathon requirements. Each guide is maintained as a Markdown file in [frontend/content/docs](frontend/content/docs).

For a local production preview, run `npm --prefix frontend run build` and `FLOWSHIELD_LOCAL_MODE=1 npm --prefix frontend run start` with FastAPI running separately. If API port 8000 is occupied, use `uv run flowshield serve --port 8780` and start Next.js with `FLOWSHIELD_API_ORIGIN=http://127.0.0.1:8780`.

Both local servers bind to loopback by default. The Next.js gateway limits which API paths it forwards and checks the origin of settings and conversation writes. A hosted, single-operator preview requires `FLOWSHIELD_WEB_ORIGIN` (its exact HTTPS origin), `FLOWSHIELD_WEB_PASSWORD` (at least 16 characters), `FLOWSHIELD_API_ORIGIN` (the HTTPS backend origin or a loopback HTTP sidecar), and `FLOWSHIELD_API_TOKEN` (32–256 URL-safe characters). The default sign-in user is `flowshield`. Use the same token on FastAPI and configure its allowed hosts with `FLOWSHIELD_ALLOWED_API_HOSTS`. Keep the ledger on persistent storage. [Operator guide](docs/operator-guide.md)

Common assistant questions use built-in command parsing and ledger data. SQLite stores conversation turns under their market session. To classify other questions with a model, set `FLOWSHIELD_LLM_URL` to a Chat Completions endpoint, `FLOWSHIELD_LLM_MODEL` to the model name, and `FLOWSHIELD_LLM_API_KEY` if needed. FlowShield performs calculations and validates settings proposals.

## Paper trading with public market data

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

Mainnet deployment and signed execution evidence are pending. [Hackathon requirements](https://dorahacks.io/hackathon/hskchainseoul/detail)
