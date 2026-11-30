## Open a run

Open Workspace and select a saved ETH or BTC run from **Market session** in the sidebar. On small screens, open the navigation button first. Workspace, Dashboard and Docs keep the selected run as you move between them. The same picker can open an earlier HSK / USDT session.

For the judging walkthrough, use [market-replay](/runs/market-replay) to inspect captured observations, then select [hedge-lab](/runs/hedge-lab) to follow synthetic fills, partial hedges and injected faults.

Check **Market data** and **Execution** before interpreting a result. A synthetic fixture uses generated observations. A captured observation uses a public order book and HSKSwap quotes. All fills in this workspace use paper accounts.

## Inspect the market

Open **Dashboard → Overview**. Each asset shows the HashKey Chain block, the HashKey Global order book time and quotes for the same base quantity. Open **Market record** to inspect the captured fields. Prices shown in the overview are the total quote amount for the displayed quantity. An error in the source record explains why a market observation could not support a trade.

Select **Check live market** under ETH or BTC to request current public HSKSwap and HashKey Global quotes. The panel shows the check time, order book time and the executable buy and sell totals for one quantity. Results can be cached for 30 seconds. If a source is unavailable, the panel shows the reason. This check leaves the recorded run intact.

## Follow a decision

1. Open **Decision ledger → Trade plans**. Select a strategy and hedge delay, then open a plan.
2. Expand **Candidate selection** for the chosen size, model information and inference timing. Open the signal observation and fresh recheck to compare the inputs before the first leg.
3. Read the DEX and hedge events in order. A partial fill leaves a residual in ETH or BTC. An unresolved receipt or hedge can pause the account.
4. Compare expected net profit with settled paper P&L. The plan separates simulated gas, modeled reserve and hedge fees from the change in venue balances.
5. Use **Download results** to save a JSON report with the observation window and per-account opportunity counts, completed pairs, settled P&L and peak exposure.
6. If there are no trades, open **Recent events** and select a wait or rejection. Expand its evidence to read the reason and relevant input.

## Compare strategies

Open **Strategy comparison**. The AI ladder selects among eligible candidates, the baseline uses a deterministic policy and the fixed control tests the 100 USDT size. Compare one asset at a time and try 0, 2 and 5 seconds of added hedge delay. Settled P&L covers finalized outcomes. Open P&L estimates the remaining position at the latest usable book. A flat account shows zero, and an unpriceable position shows Unavailable. Each row uses its own paper inventory. Adding the rows together would count the starting capital multiple times.

## Change a paper setting

Workspace keeps the conversation for this browser using an anonymous cookie. Confirmed trading settings are shared by users of that run. Ask a question or enter a setting in Workspace. The assistant reads the selected run's saved ledger. Try these messages.

- `Show positions and P&L`
- `Explain the last decision`
- `Compare strategies`
- `Set position size to 50 USDT`
- `Set trade cooldown to 20 seconds`
- `Set loss budget to 1 USDT`
- `Target ETH only` or `Target both assets`

Select **Confirm change** after reviewing the proposed value. Overview shows the applied settings version. A running session uses the new version for subsequent decisions. For a completed run, select **Replay with settings** in the sidebar to open a replay using the saved inputs and current settings. Identical settings and inputs reopen the same replay. Reopen the original run from the picker to compare results and return to its conversation.

## Watch the walkthrough

The [48-second demo](/trading-demo.mp4) follows a BTC trading decision from the market recording, then opens the synthetic stop-loss example and confirms a change to the position cap.
