# Where FlowShield started

The December 2, 2026 design began with a simple question. If HSKSwap and a spot exchange show different prices, can an agent buy and sell the **same executable quantity**, cover costs, and explain its decision to a trader? The original experiment paired WHSK/USDT on HashKey Chain with Gate HSK/USDT. Its controls remain in the repository. For the ETH/BTC product shown to judges, see the [current architecture](v0.3-hackathon-plan.md) and the [demo walkthrough](v0.3-demo.md).

## The original experiment

| Decision | How to read the legacy results |
| --- | --- |
| Venue inventory | Each account starts with 1,000 USDT of marked inventory. Each venue receives roughly 250 USDT in base and 250 USDT in quote. Rounding the base quantity leaves the remainder in quote. |
| Matched quantity | The default target is 50 USDT. The first valid reference midpoint and the venues' quantity increments determine the fixed base size for the settings version. Both DEX directions and the Gate depth walk quote that size. |
| Independent controls | Four after-cost entry thresholds of +30, +5, 0 and -10 basis points each run against base and stress costs. The resulting eight accounts see the same observations. |
| Base costs | Gate fee 0.20%, additional slippage 0.05% per venue, gas 0.01 USDT and reserve 0.05 USDT. The DEX quote embeds its pool fee and price impact. |
| Stress costs | Gate fee 0.40%, additional slippage 0.20% per venue, gas 0.10 USDT and reserve 0.10 USDT. |
| Entry and stop conditions | A candidate needs a later successful recheck. Each account has a 20-pair ceiling and 2 USDT cumulative negative trade P&L budget. Positive trades do not replenish that budget. |
| Comparability | An unchanged pool state can only be consumed once per account. The same input can yield eight different pair counts. A 0-fill account remains part of the comparison. |

See the executable [legacy configuration](../config/paper-v0.2.yaml), [market reader](../flowshield/market.py) and [ledger](../flowshield/ledger.py).

## How the revision changes the experiment

| Topic | Original WHSK experiment | Current ETH/BTC experiment |
| --- | --- | --- |
| Market | HSKSwap WHSK and Gate HSK | HSKSwap ETH/BTC pools and HashKey Global spot depth |
| Selection | Four configured thresholds across two cost models | Learned size ladder, deterministic baseline ladder and a fixed-100 control across three hedge delays |
| Fill timing | Simultaneous modeled pair after the recheck | DEX first, followed by a separate hedge against later book evidence |
| Downside | Per-account loss budget and inventory constraints | Adds explicit open exposure, partial IOC fills, adverse-price stops and unresolved outcomes |
| User control | English conversation proposes size, cooldown, budget and HSK enablement | Run-scoped versioned settings restrict size, cooldown, budget and the ETH/BTC target set |
| Evidence | Legacy observations and account events | Reproducible market capture, plan timeline, recorded policy comparisons and a separate funded runner |

The original proposal prioritized market capture, independent accounts, risk checks, recoverable execution, conversational controls and transaction evidence. Those questions still guide the current implementation. The archived plan estimated 21 to 30 engineering hours from an empty checkout. The [current review](spec-coverage.md) tracks which acceptance conditions have evidence.

## Reproduce a legacy session

From the repository root, generate a synthetic reference session and serve it locally. Use a fresh session name for an independent experiment.

```sh
uv run --locked flowshield replay --session legacy-demo
uv run --locked flowshield serve
```

With the [local web server running](operator-guide.md), open the [legacy workspace](http://127.0.0.1:3000/sessions/legacy-demo) and [legacy dashboard](http://127.0.0.1:3000/dashboard?session=legacy-demo). Inspect one threshold/cost-model account, its event ID and the linked observation. For public ETH/BTC market evidence use the [recorded walkthrough](v0.3-demo.md).

## Original evidence still needed

The handoff reported separate 300-observation ETH/BTC experiments. The original sandbox runner and raw logs were unavailable when the repository was created. The bundled ETH/BTC capture documents its own bytes, window and outcomes. Per-fill balance snapshots, the legacy timing profile and first-fill notification delivery also have outstanding acceptance work. The [specification review](spec-coverage.md) lists the individual gaps and the evidence needed to close each one.

The decisions above preserve the two design inputs and the official competition context. [Original handoff](https://manus.im/share/file/ddad3b27-272c-46d8-82c8-174185192715) | [Revised handoff](https://manus.im/share/file/5ac8c081-8f64-4357-ab00-c754b5fae999) | [Track 1 brief](https://dorahacks.io/hackathon/hskchainseoul/detail)
