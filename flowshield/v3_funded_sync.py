"""Send an already verified public evidence snapshot to the operator's Railway origin."""

import argparse
import fcntl
import hmac
import os
import re
import stat
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .market import now_ms
from .v3_funded_evidence import MAX_BYTES, Publication, _read, _write
from .v3_testnet_evidence import SandboxPublication, RESULTS_ENV as TESTNET_RESULTS_ENV

ENDPOINT = "/internal/v3/funded/publication"
TOKEN_ENV = "FLOWSHIELD_FUNDED_PUBLISH_TOKEN"
TESTNET_ENDPOINT = "/internal/v3/testnet/publication"
TESTNET_TOKEN_ENV = "FLOWSHIELD_TESTNET_PUBLISH_TOKEN"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,256}")
router = APIRouter()


class UploadRejected(ValueError):
    """An upstream status code without its possibly sensitive response body."""


class PublicationConflict(ValueError):
    pass


def publisher_token(testnet=False):
    own, other = (TESTNET_TOKEN_ENV, TOKEN_ENV) if testnet else (TOKEN_ENV, TESTNET_TOKEN_ENV)
    token = os.getenv(own, "")
    if not TOKEN_PATTERN.fullmatch(token) or token in (os.getenv("FLOWSHIELD_API_TOKEN"), os.getenv(other)):
        return None
    return token


def replace_publication(path, doc):
    if not path.is_absolute() or path.suffix != ".json":
        raise ValueError("Configure an absolute publication JSON path")
    # The per-volume lock serializes the timestamp comparison and atomic replacement across processes.
    fd = os.open(str(path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Invalid publication lock")
        fcntl.flock(fd, fcntl.LOCK_EX)
        if doc.as_of_ms > now_ms():
            raise PublicationConflict("future")
        try:
            current = _read(path, type(doc))
        except FileNotFoundError:
            current = None
        if current is not None and doc.as_of_ms <= current.as_of_ms:
            if doc.as_of_ms == current.as_of_ms and doc.model_dump(exclude_unset=True) == current.model_dump(
                exclude_unset=True
            ):
                return "unchanged"
            raise PublicationConflict("superseded")
        _write(path, doc)
        return "published"
    finally:
        os.close(fd)


def response(status, **fields):
    return JSONResponse(fields, status_code=status, headers={"Cache-Control": "no-store"})


@router.put(ENDPOINT, include_in_schema=False)
async def update_publication(request: Request):
    return await _update(request, testnet=False)


@router.put(TESTNET_ENDPOINT, include_in_schema=False)
async def update_testnet_publication(request: Request):
    return await _update(request, testnet=True)


async def _update(request, *, testnet):
    token = publisher_token(testnet)
    main_file, test_file = os.getenv("FLOWSHIELD_FUNDED_RESULTS_FILE"), os.getenv(TESTNET_RESULTS_ENV)
    if main_file and test_file and Path(main_file).resolve() == Path(test_file).resolve():
        return response(503, detail="Publication storage must be isolated")
    output = test_file if testnet else main_file
    if not token or not output:
        return response(404, detail="Unavailable")
    # Railway terminates TLS at its proxy. The uploader itself always verifies the origin's TLS.
    railway_https = bool(os.getenv("RAILWAY_ENVIRONMENT_ID")) and request.headers.getlist(
        "x-forwarded-proto"
    ) == ["https"]
    if request.url.scheme != "https" and not railway_https:
        return response(403, detail="HTTPS required")
    auth = request.headers.getlist("authorization")
    if len(auth) != 1 or not hmac.compare_digest(
        auth[0].encode("latin-1"), ("Bearer " + token).encode("ascii")
    ):
        return response(401, detail="Unauthorized")
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json"
        or request.headers.get("content-encoding", "identity").lower() != "identity"
    ):
        return response(415, detail="JSON required")
    sizes = request.headers.getlist("content-length")
    if sizes:
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,12}", sizes[0]):
            return response(400, detail="Invalid length")
        if int(sizes[0]) > MAX_BYTES:
            return response(413, detail="Publication exceeds the size limit")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BYTES:
            return response(413, detail="Publication exceeds the size limit")
        body.extend(chunk)
    try:
        model = SandboxPublication if testnet else Publication
        publication = model.model_validate_json(body)
    except (ArithmeticError, ValueError):
        return response(422, detail="Invalid publication")
    try:
        result = await run_in_threadpool(replace_publication, Path(output), publication)
    except PublicationConflict:
        return response(
            409, detail="Publication timestamp conflicts with the current snapshot or server clock"
        )
    except (ArithmeticError, ValueError, OSError):
        return response(503, detail="Publication storage unavailable")
    return response(200, result=result, as_of_ms=publication.as_of_ms)


def upload(path, origin, client, *, testnet=False):
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]+)?", parsed.netloc)
    ):
        raise ValueError("Specify the Railway HTTPS origin without a path or credentials")
    token = publisher_token(testnet)
    if not token:
        raise ValueError("Set the dedicated publication token")
    doc = _read(path, SandboxPublication if testnet else Publication)
    result = client.put(
        origin.rstrip("/") + (TESTNET_ENDPOINT if testnet else ENDPOINT),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        content=doc.model_dump_json(exclude_unset=True).encode(),
        follow_redirects=False,
    )
    if result.status_code != 200:
        raise UploadRejected(f"HTTP {result.status_code}")
    body = result.json()
    if (
        not isinstance(body, dict)
        or body.get("as_of_ms") != doc.as_of_ms
        or body.get("result") not in ("published", "unchanged")
    ):
        raise ValueError("Railway did not acknowledge this snapshot")
    return body["result"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--origin", required=True, help="Direct Railway HTTPS origin")
    parser.add_argument("--testnet", action="store_true", help="Upload a chain-133 SIM pair using the isolated testnet token")
    args = parser.parse_args(argv)
    try:
        with httpx.Client(timeout=15, trust_env=False, follow_redirects=False) as client:
            result = upload(args.file, args.origin, client, testnet=args.testnet)
    except (httpx.HTTPError, OSError, ValueError, ArithmeticError) as exc:
        # A malformed publication or upstream exception can include private context.
        message = str(exc) if isinstance(exc, UploadRejected) else type(exc).__name__
        parser.exit(1, f"Publication sync failed ({message}).\n")
    print("Publication " + result + ".")


if __name__ == "__main__":
    main()
