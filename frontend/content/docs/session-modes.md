## HSK session modes

This guide describes the HSK / USDT workspace. For market-replay, hedge-lab and other ETH or BTC sessions, use the [ETH and BTC trading guide](/docs/dex-first-trading).

## Choose your data source

The session badge tells you what produced the quotes. Fills, balances, and P&L in the workspace and dashboard come from the paper engine in every mode.

| Mode | Data source | What the ledger shows |
| --- | --- | --- |
| Synthetic demo | Built-in synthetic quotes | A repeatable example of signals, fills, and rejections |
| Replay | Historical observations from a JSONL export | A fresh run of the paper engine over the file |
| Paper trading | Public HSKSwap and Gate quotes collected as they arrive | New observations, signals, and simulated fills |

The collector compares WHSK / USDT on HSKSwap and HSK / USDT on Gate at the same trade size. The paper engine assumes that both legs of each paired trade fill in full. It keeps independent balances for every combination of threshold and cost model.

## Collect public market data

Keep FastAPI and Next.js running and start a collector in a separate terminal.

```sh
uv run --locked flowshield paper --session hsk-paper --seconds 75
```

Open the session from the workspace picker or visit `/sessions/hsk-paper` on the Next.js origin. Leave off `--seconds` to run for the configured duration, which defaults to 3,600 seconds. Use a new session name for each new run.

A session can finish with zero fills. Open the dashboard ledger or ask why a trade was rejected to see whether input quality, costs, or risk limits kept a signal from producing a fill.

### Resume an interrupted session

Resume before the original deadline to keep its saved balances, ledger, and configuration history. Pending signals expire on resume, so new fills still need current evidence.

```sh
uv run --locked flowshield paper --session hsk-paper --resume
```

## Replay a recorded session

Export observations as JSONL and replay them under a new session name. The file includes the starting configuration and any later configuration changes needed by the replay.

```sh
uv run --locked flowshield export hsk-paper --observations > data/hsk-paper.jsonl
uv run --locked flowshield replay --session hsk-replay --file data/hsk-paper.jsonl
```

Open `/sessions/hsk-replay` to inspect the new ledger. The replay's observation source stays visible in the session badge. See [Dashboard and evidence](/docs/dashboard-evidence) for the full JSON export.
