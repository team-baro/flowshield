## HSK chat commands

This guide describes the HSK / USDT workspace. For market-replay, hedge-lab and other ETH or BTC sessions, use the [ETH and BTC trading guide](/docs/dex-first-trading).

## Read positions and decisions

The assistant uses market observations and paper account records from the selected session. These questions read the ledger.

- `Show my positions and P&L` shows exchange balances and net paper P&L for an account.
- `Why was a trade rejected?` shows recorded rejection reasons and links to supporting evidence.
- `Compare strategies` compares paired fills and net P&L across thresholds.
- `Show current trading settings` reads the confirmed controls and polling interval.

Ask `What about stress costs?` or `What about +5 bps?` as a follow-up in the same conversation. The assistant preserves the relevant intent and reads the selected account. Open a saved conversation to return to earlier turns.

## Propose a change

Type a command or use the matching field in the workspace's market context. Either path creates a proposal.

| Control | Example | Effect |
| --- | --- | --- |
| Position size | `Set position size to 25 USDT` | Sets the target order notional above 0 and up to 250 USDT. |
| Trade cooldown | `Set trade cooldown to 20 seconds` | Sets the minimum time between confirmed paired paper fills per account. Zero removes the cooldown. |
| Loss budget | `Set loss budget to 1 USDT` | Caps cumulative simulated losses per account above 0 and up to 2 USDT. |
| Target asset | `Disable HSK` or `Enable HSK` | Pauses or resumes entries for the only supported market pair, HSK / USDT. |

`Set trade frequency to at most one trade every 20 seconds` is another way to set the cooldown. The market polling interval is a separate control. Use `Set polling interval to 10 seconds` to change how often a running collector reads the market.

## Confirm the proposal

1. Review the proposed values in the assistant reply.
2. Select **Confirm change** to apply the settings. FlowShield creates a new configuration version and records the change.
3. Use **Controls** or ask for current trading settings to verify the saved values.

A running session uses the saved controls from the next signal. If another change already advanced the configuration version, request a fresh proposal. A completed session can store a new configuration version for inspection; a running session is needed to observe new trading decisions.

See [DEX execution](/docs/execution-boundary) for the separate local executor and mainnet preflight.
