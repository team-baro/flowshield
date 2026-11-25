## Run a local production build

The TypeScript Next.js app and Python FastAPI backend live in the same repository. FastAPI provides the API. Next.js serves the workspace, dashboard, and docs and forwards its permitted API requests to FastAPI. Both local commands bind to loopback.

Start FastAPI in one terminal. Build and start Next.js in another.

```sh
uv run --locked flowshield serve
```

```sh
npm --prefix frontend ci
npm --prefix frontend run build
FLOWSHIELD_LOCAL_MODE=1 npm --prefix frontend run start
```

Use `FLOWSHIELD_LOCAL_MODE=1` for a loopback production preview. If you changed the FastAPI port, set `FLOWSHIELD_API_ORIGIN` to its actual origin before starting Next.js. The local default is `http://127.0.0.1:8000`.

## Configure hosted access

A hosted preview uses HTTPS and single-operator authentication. Keep these settings in server environment variables.

| Variable | Where and why |
| --- | --- |
| `FLOWSHIELD_WEB_ORIGIN` | Next.js. Set the exact public HTTPS origin. |
| `FLOWSHIELD_WEB_PASSWORD` | Next.js. Use a dedicated password at least 16 characters long. The default username is `flowshield`. |
| `FLOWSHIELD_API_ORIGIN` | Next.js. Set the HTTPS API origin or a loopback HTTP sidecar. |
| `FLOWSHIELD_API_TOKEN` | Both services. Use the same bearer token with 32 to 256 URL-safe characters. |
| `FLOWSHIELD_ALLOWED_API_HOSTS` | FastAPI. List the exact allowed hostnames or IP addresses without ports. |

The gateway checks the origin of chat and settings writes and forwards only its permitted API routes. It forwards the API bearer token from the server. Keep credentials outside client code and repository files.

## Keep session state available

Use a persistent volume for the SQLite ledger. Give the collector, demo seed, and API the same `--db` path when overriding the default. Run the Python API and collector as services backed by that same storage. Keep server configuration and API keys separate from exported paper records.

For a smoke check, open [Docs](/docs), the [workspace](/), and the [dashboard](/dashboard), then inspect a known session. Authentication, the selected session, and its evidence should remain consistent across those routes.
