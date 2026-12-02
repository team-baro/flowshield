# Operate a FlowShield demo

Use the bundled capture for a repeatable ETH/BTC session, or start a short collector for current HashKey Global and HSKSwap market data. Both modes execute against paper balances. The [judging walkthrough](v0.3-demo.md) includes an exact BTC plan ID and expected results.

## Start from a clean checkout

Use Python 3.12, uv, Node.js 20.9 or later, and npm. From the repository root, start the API in one terminal. The seed installs `market-replay` from the bundled capture and `hedge-lab` from synthetic fault scenarios.

```sh
uv sync --locked
uv run --locked python -m flowshield.v3_runner seed
uv run --locked flowshield serve
```

Start Next.js in a second terminal.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open the [local Workspace](http://127.0.0.1:3000/runs/market-replay), [Dashboard](http://127.0.0.1:3000/dashboard?run=market-replay) or [Docs](http://127.0.0.1:3000/docs). The default API listens on loopback port 8000 and uses `data/flowshield.sqlite3`. A local production build uses `npm --prefix frontend run build` followed by `FLOWSHIELD_LOCAL_MODE=1 npm --prefix frontend run start` on loopback.

```sh
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:3000/api/v3/sessions
curl -fsS http://127.0.0.1:3000/api/v3/sessions/market-replay/results
```

The health check verifies ledger access. Inspect the result payload for the source, paper mode and each independent account's outcome. For one recorded lifecycle, open the [local plan detail](http://127.0.0.1:3000/api/v3/sessions/market-replay/plans/ccf3267a8a2e89a2c358cff768c1b80a).

## Collect, replay and compare

With the API running, use a third terminal. Give each **new collection window** a fresh session ID. A running session with the same ID resumes to its original deadline. Reusing a completed ID returns the stored snapshot. Checking the live market in the UI performs a one-off read. It never starts this collector.

```sh
uv run --locked python -m flowshield.v3_runner paper --session stage-live --seconds 60 --interval 5
uv run --locked python -m flowshield.v3_runner replay --session stage-live
uv run --locked python -m flowshield.v3_runner replay --session rehearsal --file config/v3-demo.jsonl
```

Open the [stage dashboard](http://127.0.0.1:3000/dashboard?run=stage-live) while `paper` is running. Read the replay command output for the new session ID and open that ID in Dashboard. The file import validates the capture and its adjacent manifest. To place the journal elsewhere, pass `--db PATH` **before** the subcommand to both `python -m flowshield.v3_runner` and `flowshield`. Serve the same file that received the observations.

| Symptom | What to inspect |
| --- | --- |
| No fills | Inspect the latest observation gap or rejection, then compare the matched quantity, both books' age/depth, net edge after costs, available inventory and selector decision. |
| `COMPLETE` with an open plan | Inspect that plan's residual, last book sequence and last observation time. The window may close before a fresh hedge arrives. Settled P&L excludes the open exposure. |
| Replay with settings differs from the frozen numbers | Confirm the source capture, account, delay and settings version. An intentionally resized replay gets independent accounts. A comparison at different delays measures different hedge timing. |
| Public live check unavailable | Read the precise gap/staleness reason and observation timestamp. The frozen source capture and synthetic lab can be shown independently while upstream data recovers. |
| A chat setting looks unchanged | Confirm the proposal and check the selected run and version. For a completed run, choose **Replay with settings** to apply the new controls to new decisions. |

## Deployment settings

Run one Railway API replica from the [root Dockerfile](../Dockerfile) and mount a persistent volume at `/data`. The entry point checks the Railway mount path, grants the service user access and then runs unprivileged. It seeds the v3 reference runs on startup and can launch an optional collector in the same service. Deploy the [Next.js frontend](../frontend) to Vercel with project root `frontend`.

| Configure on | Variable or setting | Purpose |
| --- | --- | --- |
| Railway | `RAILWAY_VOLUME_MOUNT_PATH=/data` | Railway provides this when the volume is mounted. The journal at `/data/flowshield.sqlite3` and capture files survive app restarts. |
| Railway | `PORT`, health check `/healthz` | The hosting platform supplies the port. Health checks verify that SQLite is readable. |
| Railway | `FLOWSHIELD_ALLOWED_API_HOSTS` | Comma-separated exact service hostname and `healthcheck.railway.app`, without ports. |
| Railway and Vercel servers | `FLOWSHIELD_API_TOKEN` | Matching private token, 32 to 256 URL-safe characters using letters, digits, underscore or hyphen. Store it in the server environment. |
| Vercel | `FLOWSHIELD_API_ORIGIN` and `FLOWSHIELD_WEB_ORIGIN` | Exact HTTPS Railway origin and public frontend origin. Visitors use the frontend gateway. Hosted interactive FastAPI reference pages are disabled. |
| Railway, optional | `FLOWSHIELD_PAPER_SECONDS`, `FLOWSHIELD_PAPER_INTERVAL`, `FLOWSHIELD_PAPER_SESSION` | Duration defaults to 0, which leaves the collector idle. Enable with 1 to 3,600 seconds, an interval of 1 to 300 seconds (default 5), and a new stable session ID. |
| Railway, legacy | `FLOWSHIELD_SEED_DEMO=1` | Also seeds the WHSK/Gate synthetic session when creating a new database. v3 reference runs have a separate startup seed. |

Keep funded credentials and private journals on the [operator's private host](v0.3-live.md). The public demonstration requires only public market access and a server-to-server API token. Its browser cookie scopes chat history and pending proposals. Confirmed v3 trading settings are shared by visitors to the selected run. [Railway startup](../flowshield/railway_api.py) | [Gateway configuration](../frontend/src/server/security.ts)

## Continuous market collection

Set `FLOWSHIELD_PAPER_CONTINUOUS=1`, `FLOWSHIELD_PAPER_SESSION=market-watch`, `FLOWSHIELD_PAPER_SECONDS=900` and `FLOWSHIELD_PAPER_INTERVAL=5` on the existing Railway API. The persistent worker rolls through 15-minute ETH/BTC windows. Set `FLOWSHIELD_PAPER_STORAGE_MIB` to the total local data-directory budget (default 256 MiB). The collector checks disk use every 30 seconds, pauses on reaching the budget or falling below 32 MiB free, and checks again every five minutes. Existing recordings remain available. Archive the volume before changing the budget or reclaiming space.

A restart resumes the original deadline and verified capture prefix. Each subsequent window inherits the last committed settings, base-quantity ladders, venue balances, learned history, consumed pool states and unresolved positions. Opening a second successor for one window fails. The last market observation closes unsubmitted candidates and suspends unresolved hedges. A suspended position and its cash deltas remain in the account until reconciliation. Account totals are cumulative for the series. A recording replay uses its own independent starting accounts and the selected settings.

Run the worker directly with the following command. A run ID selected in the dashboard stays on its own historical window. Open [Dashboard](https://flowshield-three.vercel.app/dashboard) to select the newest running window.

```sh
uv run --locked python -m flowshield.v3_runner rolling --series market-watch --seconds 900 --interval 5 --storage-mib 256
```

## Back up and rehearse recovery

Preserve the SQLite journal together with `recordings/` and `imported-recordings/` under its parent directory. Use SQLite's online backup facility so committed WAL changes are included. Capture files may still grow during collection. Finish the bounded window before taking a complete archival copy. For a local rehearsal, choose a new output directory and run the following from the repository root with the `sqlite3` command installed.

```sh
backup_dir=$(mktemp -d)
sqlite3 data/flowshield.sqlite3 ".backup '$backup_dir/flowshield.sqlite3'"
for dirname in recordings imported-recordings; do
  if [ -d "data/$dirname" ]; then cp -R "data/$dirname" "$backup_dir/"; fi
done
sqlite3 "$backup_dir/flowshield.sqlite3" 'PRAGMA integrity_check;'
```

Expect `ok`. On a separate loopback port, start `uv run --locked flowshield --db "$backup_dir/flowshield.sqlite3" serve --port 8001` and open its results endpoint. Compare a plan ID, its fills and final residual with the source. For a recording, check the archived byte count and SHA-256 against its manifest. A copy of a SQLite file alone may omit its active WAL or the recording required to reproduce results. [Capture archive code](../flowshield/v3_runner.py)

For the earlier WHSK/Gate experiment, including its eight independent threshold/cost combinations and the legacy session URL, see the [original development decisions](development-plan.md).
