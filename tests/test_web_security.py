from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flowshield.config import Config
from flowshield.ledger import Ledger
from flowshield.web import create_app

TOKEN = "flowshield-test-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(autouse=True)
def local_default(monkeypatch):
    monkeypatch.delenv("FLOWSHIELD_API_TOKEN", raising=False)
    monkeypatch.delenv("FLOWSHIELD_ALLOWED_API_HOSTS", raising=False)


@pytest.fixture
def ledger(tmp_path):
    config = Config.load(Path(__file__).resolve().parents[1] / "config" / "paper-v0.2.yaml")
    store = Ledger(tmp_path / "flowshield.sqlite3")
    store.create("private-market", config, "demo")
    return store


def test_token_unset_preserves_local_access(ledger):
    client = TestClient(create_app(ledger))
    assert client.get("/api/sessions").status_code == 200
    assert client.get("/api/sessions", headers={"Host": "localhost:8000"}).status_code == 200
    assert client.get("/api/sessions", headers={"Host": "[::1]:8000"}).status_code == 200
    assert client.get("/api/sessions", headers={"Host": "foreign.example"}).status_code == 400


def test_api_reads_and_writes_require_same_exact_bearer_token(ledger, monkeypatch):
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", TOKEN)
    client = TestClient(create_app(ledger))
    path = "/api/sessions/private-market/conversations"
    for method, route in (("GET", "/api"), ("GET", "/api/sessions"), ("GET", path), ("POST", path)):
        response = client.request(method, route)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.headers["Cache-Control"] == "no-store"
    assert client.get(path, headers=AUTH).json() == {"items": []}
    assert client.post(path, headers=AUTH).status_code == 201
    assert client.get(path, headers={"Authorization": f"bearer {TOKEN}"}).is_success
    assert client.get(path, headers={"Authorization": f"Bearer {TOKEN.upper()}"}).status_code == 401
    assert client.get(path, headers={"Authorization": f"Basic {TOKEN}"}).status_code == 401
    assert client.get(path, headers=[("Authorization", AUTH["Authorization"]),
                                     ("authorization", "Bearer another")]).status_code == 401
    assert client.get("/docs").is_success


def test_forwarded_mount_prefix_and_encoded_path_still_require_token(ledger, monkeypatch):
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", TOKEN)
    client = TestClient(create_app(ledger), root_path="/workspace")
    for path in ("/workspace/api/sessions", "/workspace/api%2Fsessions"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=AUTH).is_success


def test_legacy_session_shell_does_not_disclose_session_existence(ledger, monkeypatch, tmp_path):
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", TOKEN)
    client = TestClient(create_app(ledger, frontend_dir=tmp_path / "unbuilt"))
    known = client.get("/sessions/private-market")
    unknown = client.get("/sessions/missing-market")
    assert known.status_code == unknown.status_code == 503
    assert known.text == unknown.text


def test_allowed_hosts_replace_defaults_and_reject_unlisted_hosts(ledger, monkeypatch):
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", TOKEN)
    monkeypatch.setenv("FLOWSHIELD_ALLOWED_API_HOSTS", "localhost, api.flowshield.example , 192.0.2.20")
    client = TestClient(create_app(ledger))
    endpoint = "/api/sessions"
    host = {"Host": "API.FLOWSHIELD.EXAMPLE:8443"}
    assert client.get(endpoint, headers=host).status_code == 401
    assert client.get(endpoint, headers=host | AUTH).is_success
    assert client.get(endpoint, headers={"Host": "192.0.2.20:8000"} | AUTH).is_success
    for invalid_host in ("testserver", "sibling.flowshield.example", "api.flowshield.example:bad"):
        assert client.get(endpoint, headers={"Host": invalid_host} | AUTH).status_code == 400


def test_explicit_loopback_hosts_can_run_without_token(ledger, monkeypatch):
    monkeypatch.setenv("FLOWSHIELD_ALLOWED_API_HOSTS", " localhost ,127.0.0.1,[::1]")
    client = TestClient(create_app(ledger))
    assert client.get("/api/sessions", headers={"Host": "localhost"}).is_success
    assert client.get("/api/sessions").status_code == 400


@pytest.mark.parametrize("token", [None, "too-short"])
def test_non_loopback_host_requires_long_token_at_startup(ledger, monkeypatch, token):
    monkeypatch.setenv("FLOWSHIELD_ALLOWED_API_HOSTS", "localhost,api.flowshield.example")
    if token is not None:
        monkeypatch.setenv("FLOWSHIELD_API_TOKEN", token)
    with pytest.raises(ValueError, match="at least 32 characters"):
        create_app(ledger)


@pytest.mark.parametrize("host", ["", "*", "*.example", "https://api.example", "api.example:8000",
                                  "localhost,", "[::bad%eth0]", "api.example/path"])
def test_invalid_host_configuration_fails_closed(ledger, monkeypatch, host):
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", TOKEN)
    monkeypatch.setenv("FLOWSHIELD_ALLOWED_API_HOSTS", host)
    with pytest.raises(ValueError, match="FLOWSHIELD_ALLOWED_API_HOSTS"):
        create_app(ledger)


@pytest.mark.parametrize("token", ["", "white space", "그대로", "prefix=middle"])
def test_invalid_token_configuration_fails_closed(ledger, monkeypatch, token):
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", token)
    with pytest.raises(ValueError, match="FLOWSHIELD_API_TOKEN"):
        create_app(ledger)
