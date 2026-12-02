## Choose the evidence you want

The **Market session** picker lists ETH/BTC runs separately from earlier HSK sessions. Read the sidebar's **Market data** and **Execution** labels together. Data provenance and order execution answer different questions.

| Run or action | Source | What you can establish |
| --- | --- | --- |
| [market-replay](/runs/market-replay) | Recorded public HSKSwap and HashKey Global observations | Inspect the same block, book and simulated outcome again. |
| [hedge-lab](/runs/hedge-lab) | Synthetic market path with injected faults | Exercise learned choices, partial hedges, adverse moves and uncertain outcomes. |
| [seoul-live-1202](https://flowshield-three.vercel.app/dashboard?run=seoul-live-1202) | A 60-second public-feed session collected on Railway on December 2, 2026 | Examine decisions made during collection. Its saved results remain available after collection ends. |
| **Check live market** | A read-only request to both venues | See a current paired quote, or the timestamp and reason for an unavailable quote. The service caches each asset's result for 30 seconds. |

```mermaid
flowchart TD
    accTitle: Where each type of run gets its market observations
    accDescr: A public-feed run writes a ledger and recording. The recording or a synthetic scenario feeds a replay with its own comparison accounts.
    Capture["Live public book and HSKSwap quotes"] --> Paper["Bounded PAPER session"]
    Paper --> Archive["Sealed recording and manifest"]
    Archive --> Replay["REPLAY with independent paper accounts"]
    Fixture["Synthetic hedge scenarios"] --> Replay
    Paper --> Ledger["Settings, plans, fills and balances"]
    Replay --> Ledger
```

## Replay and compare

Start with a completed run. Confirm a new setting in Workspace and select **Replay with settings**. The new replay uses the stored input and starts fresh comparison accounts. Compare it with the source in the picker. A matched cached replay can be reopened. The original run's recorded decisions keep their original settings versions.

The bundled market JSONL has 14 observations and an accompanying SHA-256 manifest. With the checkout available, use the runner to verify the recording and create a named replay.

```sh
uv run --locked python -m flowshield.v3_runner replay --session recorded-review --file config/v3-demo.jsonl
```

## Collect a fresh window

Start the API and web server as described in Quickstart. From the same checkout and against the same database, run the collector in a third terminal.

```sh
uv run --locked python -m flowshield.v3_runner paper --session stage-live --seconds 60 --interval 5
```

Open the local Workspace at `/runs/stage-live` during collection. Reusing the same session ID resumes its original deadline or returns the completed run. A new session ID starts separate accounts. A short window can end with zero fills or a hedge still pending when market observations stop.

## Inspect the earlier WHSK experiment

The legacy [HSK dashboard](/dashboard?session=demo) uses WHSK/USDT on HSKSwap and HSK/USDT on Gate. It compares four entry thresholds under two cost models and assumes full paired fills. Its collector and observation export have separate commands.

```sh
uv run --locked flowshield paper --session hsk-paper --seconds 75
uv run --locked flowshield export hsk-paper --observations > data/hsk-paper.jsonl
uv run --locked flowshield replay --session hsk-replay --file data/hsk-paper.jsonl
```

Use `flowshield paper --session hsk-paper --resume` to resume an interrupted legacy session before its original deadline. [Quickstart](/docs/quickstart)

## Follow continuing windows

Dashboard selects a running live-data PAPER session when available. In continuous collection a successor inherits venue inventory, settings and consumed pool states. Open plans at the previous observation cutoff remain visible as suspended exposure. An unsubmitted candidate expires at the cutoff. The account P&L follows the series across windows. An independent replay starts with fresh paper inventory. For operator-verified real-money results, open [Funded results](/dashboard?view=live).
