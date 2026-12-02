## Start with the market record

Open **Overview** on the market replay. ETH and BTC each have a chain block, book timestamp and quotes for a specified base quantity. The buy and sell figures are totals in USDT for that quantity. Expand **Market record** to inspect the recorded input. **View block on HashKey Chain** opens the recorded block for a live-data or recorded observation. [Market overview](/dashboard?run=market-replay)

Choose **Check live market** to read both venues now. Its separate panel gives the check time, the book's own timestamp, base quantity, both venues' buy and sell totals and an explorer link when available. Reads may reuse the most recent result for 30 seconds. An old book or insufficient depth can make a quote unavailable while the rest of the replay remains usable.

## Compare independent accounts

Choose **Strategy comparison**, then select an asset, a strategy and one hedge delay. Every account begins with 1,000 USDT equivalent for that asset, split across the DEX and CEX in cash and base inventory. There are 18 alternative accounts across two assets, three policies and three delays. Summing their balances or results would count parallel experiments as one portfolio.

![Strategy comparison showing alternative paper accounts, realized results, open marks and hedge delay selection](/docs-media/strategy-comparison.png)

| Field | How to interpret it |
| --- | --- |
| Settled P&L | USDT cash result booked through the ledger. A fully hedged pair can settle a loss. A confirmed DEX revert can incur modeled gas. |
| Open P&L | Estimated net result if the residual were hedged using the last usable depth. A flat account shows zero. An unknown fill, stale book or inadequate depth can make the estimate unavailable. |
| Peak exposure | Largest temporary unhedged base quantity for that comparison account. Units are ETH or BTC. |
| Status and inventory | Identify paused accounts and in-progress plans. Check each venue's base inventory and quote cash below the table. |

## Read a plan from signal to settlement

In the recorded [Decision ledger](/dashboard?run=market-replay&view=ledger), filter to the zero-delay AI ladder and open BTC plan `ccf3267`. Look at the selection, initial observation, recheck and fills in order. Expand individual records when you need exact quantities, timestamps, sequence, block hash or candidate ID.

![Trade plan showing the chosen BTC candidate, fill quantity, recheck and paper execution evidence](/docs-media/plan-evidence.png)

The example has an expected net of +0.475930 USDT, an actual **paper** settlement of +0.425943 USDT and zero residual BTC. The modeled reserve is 0.05 USDT. The plan reports simulated gas and hedge fees separately. A plan's expected edge is a point-in-time estimate, so compare the actual prices and quantities on both legs when explaining the final result.

Use **Recent events** to investigate waits, stale input and rejections. An event linked from chat opens its recorded reason. A trade plan's timeline reads the full plan history even when an early event has fallen outside the recent-event list. **Download results** exports the run window and per-account candidate observations, selected plans, completed pairs, peak exposure, balances and settled results as JSON.

## Check exposure at the end of collection

On the hosted December 2 session, **Complete** describes the end of the 60-second collection window. The final ledger still contains six BTC baseline and fixed-100 comparison accounts awaiting a CEX hedge. Filter the strategy table by BTC and change the hedge delay to see each in-progress account. Open the matching plan in Decision ledger for its outstanding quantity. They remain separate from completed pairs and settled P&L. [End-of-window example](https://flowshield-three.vercel.app/dashboard?run=seoul-live-1202&view=strategies)

## Read legacy results

The WHSK/Gate dashboard compares four thresholds under base and stress costs. **Balances** shows each account's venue holdings. **Event** and **Observation** links lead to the decision and raw market evidence. **Export session** provides the legacy JSON bundle. [Legacy dashboard](/dashboard?session=demo)
