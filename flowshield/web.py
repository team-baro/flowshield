import json
import os
import re
from hmac import compare_digest
from importlib.resources import files
from ipaddress import AddressValueError, IPv4Address, IPv6Address
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path as RoutePath, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from .i18n import DEFAULT_LOCALE, t
from .chat import MESSAGE_LIMITS, answer
from .conversations import ConversationConflict, Conversations
from .ledger import Conflict, Ledger
from .v3_funded_sync import router as funded_publication_router
from .v3_web import router_for

FRONTEND_DIR = Path(__file__).parent / "static" / "react"
DEFAULT_API_HOSTS = ("localhost", "127.0.0.1", "[::1]", "testserver")
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
BEARER_TOKEN = re.compile(r"[a-zA-Z0-9._~+/-]+=*")


def _api_host(host: str) -> tuple[str, bool]:
    host = host.strip().lower()
    if host.startswith("[") and host.endswith("]") and "%" not in host:
        try:
            return host, IPv6Address(host[1:-1]).is_loopback
        except AddressValueError:
            pass
    if len(host) <= 253 and all(HOST_LABEL.fullmatch(label) for label in host.split(".")):
        try:
            return host, IPv4Address(host).is_loopback
        except AddressValueError:
            return host, host == "localhost"
    raise ValueError("FLOWSHIELD_ALLOWED_API_HOSTS must contain comma-separated hostnames or IP literals without ports.")


def _api_access_settings() -> tuple[tuple[str, ...], bytes | None]:
    configured_token = os.getenv("FLOWSHIELD_API_TOKEN")
    if configured_token is not None and not BEARER_TOKEN.fullmatch(configured_token):
        raise ValueError("FLOWSHIELD_API_TOKEN must be a nonempty ASCII bearer token without whitespace.")
    token = configured_token.encode("ascii") if configured_token is not None else None

    configured_hosts = os.getenv("FLOWSHIELD_ALLOWED_API_HOSTS")
    if configured_hosts is None:
        return DEFAULT_API_HOSTS, token
    hosts = [_api_host(host) for host in configured_hosts.split(",")]
    if any(not local for _, local in hosts) and (token is None or len(token) < 32):
        raise ValueError("Non-loopback API hosts require FLOWSHIELD_API_TOKEN with at least 32 characters.")
    return tuple(dict.fromkeys(host for host, _ in hosts)), token


class ApiTokenMiddleware:
    def __init__(self, app: ASGIApp, token: bytes):
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope["path"]
            root = scope.get("root_path", "")
            if root and path.startswith(root + "/"):
                path = path[len(root):]
            if (path == "/api" or path.startswith("/api/")) and not self._authorized(scope):
                response = JSONResponse(
                    {"detail": t("api.token")},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _authorized(self, scope: Scope) -> bool:
        headers = [value for key, value in scope["headers"] if key.lower() == b"authorization"]
        if len(headers) != 1:
            return False
        scheme, _, token = headers[0].partition(b" ")
        return scheme.lower() == b"bearer" and compare_digest(token.lstrip(b" "), self.token)


BUILD_REQUIRED = files("flowshield").joinpath("locales", f"start-web.{DEFAULT_LOCALE}.html").read_text(encoding="utf-8")
Session = Annotated[str, RoutePath(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")]
Item = Annotated[int, RoutePath(ge=1)]
Conversation = Annotated[str, RoutePath(pattern=r"^[a-f0-9]{32}$")]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=500)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal: str = Field(pattern=r"^[a-f0-9]{32}$")


class ConversationTurnRequest(ChatRequest):
    request_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")


def create_app(ledger: Ledger, *, frontend_dir: Path = FRONTEND_DIR, hosted: bool = False) -> FastAPI:
    allowed_hosts, api_token = _api_access_settings()
    if hosted and (api_token is None or len(api_token) < 32):
        raise ValueError("Hosted API requires FLOWSHIELD_API_TOKEN with at least 32 characters.")
    app = FastAPI(title="FlowShield", version="0.3", openapi_url=None if hosted else "/openapi.json")
    app.include_router(router_for(ledger.path))
    app.include_router(funded_publication_router)
    if api_token is not None:
        app.add_middleware(ApiTokenMiddleware, token=api_token)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts, www_redirect=False)
    entry = frontend_dir / "index.html"
    assets = StaticFiles(directory=frontend_dir / "assets", check_dir=False)
    conversations = Conversations(ledger)

    @app.exception_handler(KeyError)
    async def missing(request, error):
        return JSONResponse({"detail": t("api.missing")},
                            status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(request, error):
        return JSONResponse({"detail": t("api.stale")},
                            status_code=409)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        detail = t("api.invalid")
        if any(item["loc"] == ("body", "message") for item in error.errors()):
            detail = MESSAGE_LIMITS
        return JSONResponse({"detail": detail}, status_code=422)

    def render():
        if entry.is_file():
            return FileResponse(entry, media_type="text/html", headers={"Cache-Control": "no-cache"})
        return HTMLResponse(BUILD_REQUIRED, status_code=503, headers={"Cache-Control": "no-store"})

    @app.get("/healthz", include_in_schema=False)
    def health():
        with ledger.connection() as db:
            db.execute("SELECT id FROM sessions LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get("/api/v3/funded/results")
    def funded_results():
        from .v3_funded_evidence import EvidenceUnavailable, read_public_results

        try:
            return JSONResponse(read_public_results(), headers={"Cache-Control": "no-store"})
        except EvidenceUnavailable:
            return JSONResponse({"detail": t("api.fundedEvidenceUnavailable")}, status_code=503,
                                headers={"Cache-Control": "no-store"})

    @app.get("/api/v3/testnet/status")
    def testnet_status():
        from .v3_funded_evidence import EvidenceUnavailable
        from .v3_testnet_evidence import public_pair
        from .v3_testnet_status import ERROR_SECONDS, StatusUnavailable, status_probe

        try:
            return JSONResponse(status_probe.get() | public_pair(), headers={"Cache-Control": "no-store"})
        except (StatusUnavailable, EvidenceUnavailable):
            return JSONResponse({"detail": t("api.testnetStatusUnavailable")}, status_code=503,
                                headers={"Retry-After": str(ERROR_SECONDS), "Cache-Control": "no-store"})

    @app.get("/api/v3/market/{asset}")
    def live_market(asset: Literal["ETH", "BTC"]):
        from .v3_probe import probe

        return probe(asset)

    if not hosted:
        @app.api_route("/assets/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
        async def static_asset(path: str, request: Request):
            return await assets.get_response(path, request.scope)

        @app.get("/", include_in_schema=False)
        def index():
            return render()

        @app.get("/sessions/{session}", include_in_schema=False)
        def session_page(session: Session):
            if api_token is None:
                ledger.snapshot(session)
            return render()

    @app.get("/api/sessions/latest")
    def latest():
        session = ledger.latest()
        if session is None:
            raise HTTPException(404, t("api.noSessions"))
        return ledger.dashboard(session)

    @app.get("/api/sessions")
    def session_list():
        with ledger.connection() as db:
            rows = db.execute("SELECT id,mode,status,started_ms,deadline_ms FROM sessions ORDER BY rowid DESC LIMIT 100")
            return {"items": [dict(row) for row in rows]}

    @app.get("/api/sessions/{session}")
    def dashboard(session: Session):
        return ledger.dashboard(session)

    @app.get("/api/sessions/{session}/events")
    def events(session: Session, after: Annotated[int, Query(ge=0)] = 0,
               limit: Annotated[int, Query(ge=1, le=100)] = 30):
        items = ledger.events(session, after, limit)
        return {"items": items, "cursor": max((item["id"] for item in items), default=after)}

    @app.get("/api/sessions/{session}/events/{event_id}")
    def event_detail(session: Session, event_id: Item):
        with ledger.connection() as db:
            row = db.execute("SELECT * FROM events WHERE session=? AND id=?", (session, event_id)).fetchone()
        if row is None:
            raise KeyError(event_id)
        return dict(row) | {"payload": json.loads(row["payload"])}

    @app.get("/api/sessions/{session}/observations/{observation}")
    def observation_detail(session: Session, observation: Item):
        return ledger.observation(session, observation)

    @app.post("/api/sessions/{session}/chat")
    def chat(session: Session, body: ChatRequest):
        try:
            return answer(ledger, session, body.message)
        except Conflict as exc:
            raise HTTPException(409, t("api.applied")) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/sessions/{session}/conversations")
    def conversation_list(session: Session):
        return {"items": conversations.list(session)}

    @app.post("/api/sessions/{session}/conversations", status_code=201)
    def conversation_create(session: Session):
        return conversations.create(session)

    @app.get("/api/sessions/{session}/conversations/{conversation}")
    def conversation_detail(session: Session, conversation: Conversation, before: Annotated[int | None, Query(ge=1)] = None):
        return conversations.get(session, conversation, before=before)

    @app.post("/api/sessions/{session}/conversations/{conversation}/messages")
    def conversation_send(session: Session, conversation: Conversation, body: ConversationTurnRequest):
        try:
            return conversations.send(session, conversation, body.message, body.request_id)
        except ConversationConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except Conflict:
            raise
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/sessions/{session}/config/confirm")
    def confirm(session: Session, body: Confirmation):
        return ledger.confirm(session, body.proposal)

    @app.get("/api/sessions/{session}/export")
    def export(session: Session):
        return JSONResponse(ledger.export(session), headers={
            "Content-Disposition": f'attachment; filename="flowshield-{session}.json"',
            "Cache-Control": "no-store",
        })

    return app
