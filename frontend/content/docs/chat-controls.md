## See the position behind a reply

Open the recorded Workspace and type `Show BTC positions and P&L`. The answer reads the zero-delay AI ladder account and reports settled USDT, completed pairs, base inventory and cash at each venue. The bundled recording has one completed BTC pair and approximately **+0.4259 USDT** settled. An open plan can also have a residual quantity and a mark at the latest usable book. [Open the BTC example](/runs/market-replay)

![FlowShield Workspace with an editable message field and suggested questions about positions and trading decisions](/docs-media/workspace.png)

| Ask the agent | What the reply reads |
| --- | --- |
| `Show ETH positions and P&L` | ETH inventory and balances at HSKSwap and HashKey Global. |
| `Why was a trade rejected?` | A matching wait or rejection in the recent ledger. Open the event link for its reason. |
| `Compare strategies` | Zero-delay settled paper P&L and completed pairs in the selected run. |
| `Show current trading settings` | The active version, size cap, cooldown, loss budget and targets. |

A reply records the values observed when you asked. On a running session, ask again for a new snapshot or use the dashboard, which refreshes about every five seconds.

## Change one setting

| Setting | Example message | Effect on subsequent paper decisions |
| --- | --- | --- |
| Position size | `Set position size to 25 USDT` | Caps eligible sizes at 25, 50 or 100 USDT. A cap of 25 removes larger candidates, including the fixed-100 control. |
| Trading frequency | `Set trade cooldown to 20 seconds` | Changes the minimum interval following a fill for an account. Range 0 to 3,600 seconds. |
| Risk appetite | `Set risk appetite to 0.5 USDT` | Changes the account loss budget and adverse residual-loss threshold. The budget must exceed zero and may reach 2 USDT. |
| Target assets | `Target ETH only` | Restricts new entries to ETH. Use `Target both assets` to include BTC again. |

1. Submit one change in the [synthetic hedge lab](/runs/hedge-lab). Read the proposed value and select **Confirm change**.
2. Ask for current trading settings. The confirmed version also appears under **Risk settings** in Dashboard Overview.
3. On this completed fixture, select **Replay with settings**. Review the comparison accounts on the new replay and compare their completed pairs and settled P&L with the source run.

The confirmation is tied to the settings version that produced the proposal. If another visitor has already changed that version, request a fresh proposal. Confirmed settings are shared by users of the run. Chat history and pending ETH/BTC proposals are scoped to the browser. Earlier plan events retain the versions used when the agent made those decisions.

## Use the legacy HSK workspace

The original WHSK/Gate experiment has distinct controls. In the legacy session, try `What about stress costs?` after asking about balances. `Set polling interval to 10 seconds` changes its market observation cadence. ETH/BTC trade cooldown governs entry frequency and the ETH/BTC collector interval is set when starting a run. [Open the HSK example](/sessions/demo)
