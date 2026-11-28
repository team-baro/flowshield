## Start the API and demo

Use Python 3.12, uv, and Node.js 20.9 or later. Run the commands from the repository root. In the first terminal, install the Python dependencies, seed the ETH and BTC demos and the legacy HSK session, and start FastAPI on port 8000.

```sh
uv sync --locked
uv run --locked python -m flowshield.v3_runner seed
uv run --locked flowshield replay --session demo
uv run --locked flowshield serve
```

The ETH and BTC seed creates market-replay and hedge-lab. It is safe to rerun. The legacy replay command creates a completed session named `demo`. If that session already exists, start the server and reuse it. For a second demo, choose a distinct session name.

## Start the web app

In a second terminal, install frontend dependencies and start Next.js on port 3000.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open `http://127.0.0.1:3000` in a browser. Start with the [ETH and BTC walkthrough](/docs/dex-first-trading) for the recorded market and synthetic execution demos. For the HSK examples below, open the [HSK demo](/sessions/demo) and its [market dashboard](/dashboard?session=demo).

## Trace your first answer

1. Open the workspace and ask `Why was a trade rejected?`.
2. Open an **Event** link. Check the decision, reason, and configuration version.
3. Follow the linked **Observation** to inspect its block, Gate order book ID, quotes, and raw payload.

Try `Show my positions and P&L` and follow with `What about stress costs?`. The assistant reads the saved ledger under a different cost model in the same conversation.

## Save a paper setting

Ask `Set trade cooldown to 20 seconds`. Review the proposal and select **Confirm change**. The saved response shows the new configuration version. The demo is already complete, so use a running paper session to watch a confirmed change affect future decisions.

If the workspace cannot load a session, check that FastAPI is running and that the seed command and server use the same database path. See [Deployment and security](/docs/deployment-security) for a different API port or production preview.
