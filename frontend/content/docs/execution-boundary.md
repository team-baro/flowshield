## What chat controls

The workspace runs the paper engine. Its settings change simulated trade decisions for the selected session. The web UI reads paper positions and P&L from the ledger. Confirmation records a new paper configuration version.

## What the DEX CLI verifies

The separate DEX CLI can run read-only mainnet checks or perform a contract preflight. It verifies the chain and configured assets and router, quotes the intended swap, and simulates a call with amount and deadline bounds.

| Environment | Verified scope |
| --- | --- |
| HSK mainnet, chain ID 177 | Read-only contract checks, quotes, and preflight when configured |
| Loopback Anvil, chain ID 31337 | Opt-in transaction submission, confirmed receipts, and position reconciliation in a local integration test |

The contract guards the pair, route, amounts, deadline, execution ID, and allowed operator. The execution journal uses confirmed receipts to settle actual positions on the local chain. If submission returns an uncertain result, the journal blocks another order while it reconciles the existing request.

## Verify locally

Run the contract tests and local integration checks with Foundry and Anvil available.

```sh
forge test
uv run --locked pytest -q tests/test_dex_execution.py
uv run --locked python -m flowshield.dex_execution status
```

The integration test deploys the executor to local Anvil with mock tokens, a mock router, and test quotes. It exercises preflight, an entry, receipt confirmation, a stop-loss exit, and final position reconciliation.

Verified project evidence currently ends at local execution. HSK mainnet deployment and signed mainnet transaction evidence remain pending. Read [Hackathon Track 1](/docs/hackathon-track) for the demo evidence checklist.
