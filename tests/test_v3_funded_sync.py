import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from flowshield import v3_funded_sync as sync
from flowshield.ledger import Ledger
from flowshield.market import now_ms
from flowshield.v3_funded_evidence import Publication
from flowshield.web import create_app

TOKEN = "dedicated-test-publisher-" + "x" * 32
GATEWAY_TOKEN = "independent-backend-test-" + "y" * 32
AUTH = {"Authorization": "Bearer " + TOKEN}


@pytest.fixture
def service(tmp_path, monkeypatch):
    file = tmp_path / "published.json"
    monkeypatch.setenv(sync.TOKEN_ENV, TOKEN)
    monkeypatch.setenv("FLOWSHIELD_API_TOKEN", GATEWAY_TOKEN)
    monkeypatch.setenv("FLOWSHIELD_FUNDED_RESULTS_FILE", str(file))
    monkeypatch.delenv("RAILWAY_ENVIRONMENT_ID", raising=False)
    monkeypatch.delenv("FLOWSHIELD_ALLOWED_API_HOSTS", raising=False)
    client = TestClient(create_app(Ledger(tmp_path / "paper.db"), hosted=True), base_url="https://testserver")
    return file, client


def snapshot(at):
    return dict(status="published", as_of_ms=at, trades=[])


def test_private_publication_and_legacy_read_path(service):
    file, client = service
    doc = snapshot(now_ms() - 20)
    for auth in (
        {},
        {"Authorization": "Bearer " + GATEWAY_TOKEN},
        [("Authorization", "Bearer " + TOKEN), ("Authorization", "Bearer " + TOKEN)],
    ):
        assert client.put(sync.ENDPOINT, headers=auth, json=doc).status_code == 401
    assert not file.exists()
    assert client.put(sync.ENDPOINT, headers=AUTH, json=doc).json()["result"] == "published"
    original = file.stat().st_ino
    assert client.put(sync.ENDPOINT, headers=AUTH, json=doc).json()["result"] == "unchanged"
    assert file.stat().st_ino == original
    url = "/api/v3/funded/results"
    assert client.get(url, headers={"Authorization": "Bearer " + GATEWAY_TOKEN}).json() == doc
    assert client.get(url, headers=AUTH).status_code == 401
    assert client.put(url, headers={"Authorization": "Bearer " + GATEWAY_TOKEN}, json=doc).status_code == 405
    for bad in [snapshot(doc["as_of_ms"] - 1), snapshot(now_ms() + 60000)]:
        assert client.put(sync.ENDPOINT, headers=AUTH, json=bad).status_code == 409
    if "positions" in Publication.model_fields:
        assert client.put(sync.ENDPOINT, headers=AUTH, json=doc | {"positions": []}).status_code == 409
    assert json.loads(file.read_bytes()) == doc


@pytest.mark.parametrize("token", [None, "short", GATEWAY_TOKEN])
def test_missing_weak_or_shared_token_disables_publication(service, monkeypatch, token):
    file, client = service
    if token is None:
        monkeypatch.delenv(sync.TOKEN_ENV)
    else:
        monkeypatch.setenv(sync.TOKEN_ENV, token)
    assert client.put(sync.ENDPOINT, headers=AUTH, json=snapshot(1)).status_code == 404
    assert not file.exists()


def test_transport_and_content_validation(service):
    file, client = service
    doc = snapshot(1)
    assert client.put("http://testserver" + sync.ENDPOINT, headers=AUTH, json=doc).status_code == 403
    assert client.put(sync.ENDPOINT, headers=AUTH, content=b"{}").status_code == 415
    assert (
        client.put(
            sync.ENDPOINT, headers=AUTH, json=doc | {"private_account": "sensitive-test-data"}
        ).status_code
        == 422
    )
    headers = AUTH | {"Content-Type": "application/json"}
    assert client.put(sync.ENDPOINT, headers=headers, content=b"x" * (sync.MAX_BYTES + 1)).status_code == 413

    def chunks():
        yield b"x" * sync.MAX_BYTES
        yield b"x"

    assert client.put(sync.ENDPOINT, headers=headers, content=chunks()).status_code == 413
    assert not file.exists()
    file.write_text('{"existing":"private"}')
    assert client.put(sync.ENDPOINT, headers=AUTH, json=doc).status_code == 503
    assert file.read_text() == '{"existing":"private"}'


def test_concurrent_publication_keeps_latest_valid_snapshot(tmp_path):
    path = tmp_path / "volume.json"

    def update(at):
        try:
            return sync.replace_publication(path, Publication.model_validate(snapshot(at)))
        except sync.PublicationConflict:
            return "superseded"

    with ThreadPoolExecutor(max_workers=8) as pool:
        states = list(pool.map(update, [90, 3, 30, 20, 1, 90, 21, 100, 80, 100]))
    assert json.loads(path.read_bytes()) == snapshot(100)
    assert "published" in states
    assert sync.replace_publication(path, Publication.model_validate(snapshot(100))) == "unchanged"


def test_uploader_rejects_redirects_and_only_sends_approved_snapshot(service, tmp_path):
    _, client = service
    doc = snapshot(now_ms() - 100)
    local = tmp_path / "export.json"
    local.write_text(json.dumps(doc))
    sent = []

    def handle(request):
        sent.append(request.url)
        assert request.url == "https://worker.example" + sync.ENDPOINT
        return httpx.Response(307, headers={"Location": "https://unrelated.example"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        for url in ("http://worker.example", "https://worker.example/other", "https://secret@worker.example"):
            with pytest.raises(ValueError, match="origin"):
                sync.upload(local, url, transport)
        assert not sent
        with pytest.raises(ValueError, match="307"):
            sync.upload(local, "https://worker.example", transport)
        assert len(sent) == 1

    def forward(request):
        answer = client.put(
            request.url.path,
            content=request.content,
            headers={
                "authorization": request.headers["authorization"],
                "content-type": request.headers["content-type"],
            },
        )
        return httpx.Response(answer.status_code, json=answer.json())

    with httpx.Client(transport=httpx.MockTransport(forward)) as transport:
        assert sync.upload(local, "https://worker.example", transport) == "published"
        assert sync.upload(local, "https://worker.example", transport) == "unchanged"
