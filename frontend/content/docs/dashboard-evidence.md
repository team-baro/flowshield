## HSK dashboard

This guide describes the HSK / USDT workspace. For market-replay, hedge-lab and other ETH or BTC sessions, use the [ETH and BTC trading guide](/docs/dex-first-trading).

## Read the market overview

Open the [dashboard](/dashboard) or name a session in the URL, for example [`/dashboard?session=demo`](/dashboard?session=demo). The summary shows valid and rejected observations, quote size, and last read time in KST. The chart shows the cost-adjusted edge from recorded observations. Select a chart point to open its evidence.

## Compare paper strategies

The strategies table combines four entry thresholds with two cost models. Switch between **Base costs** and **Stress costs** to see the corresponding accounts.

| Threshold | Interpretation |
| --- | --- |
| +30 bps | Baseline requires an expected edge of at least 0.30% after modeled costs. |
| +5 bps | A lower threshold requires at least 0.05% after modeled costs. |
| 0 bps | Break-even accepts a nonnegative expected net result. |
| -10 bps | The loss-tolerant experiment allows an expected loss of up to 0.10% to compare trade frequency. |

A signal is a candidate decision. A fill is a confirmed paper outcome after a fresh observation and risk checks. **Net P&L** shows simulated outcomes in USDT. **Loss used** tracks the running sum of losing fills per account. **Balances** opens the exchange-by-exchange paper holdings.

## Follow the evidence

Open an **Event** link from the dashboard ledger or a chat reply. It includes the decision, the rejection reason when available, and the configuration version. Use the related **Observation** link to inspect the source block, Gate order book ID, exact-size quotes, and stored source payload under **Raw data**.

Keep event and observation IDs together when recording evidence. An observation identifies the input; an event identifies an account's decision for that input.

## Export for review or replay

Choose **Export session** to save the session, paper accounts, configuration versions, observations, and events as JSON. Use the observation-only JSONL export for [replaying a session](/docs/session-modes). The dashboard keeps the source badge visible so exported results can be read in context.
