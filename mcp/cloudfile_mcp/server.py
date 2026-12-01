import argparse
from contextvars import ContextVar
import hashlib
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse
import uvicorn

from .files import Files, MAX_BYTES
identity = ContextVar("cloudfile_identity", default=None)
server = FastMCP("CloudFile Files", stateless_http=True, json_response=True)
def trusted_url(value):
    parsed = urlsplit(value)
    if (not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.fragment or parsed.query or "\\" in value
            or not (parsed.scheme == "https" or
                    parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"})):
        raise ValueError("Configure an HTTPS URL or a loopback HTTP URL")
    return parsed


def base():
    value = os.environ["CLOUDFILE_URL"].rstrip("/")
    trusted_url(value)
    return value


def fetch(url, *, params=None, token=None):
    headers = {"Authorization": "Token " + token} if token else {}
    try:
        with httpx.stream("GET", url, params=params, headers=headers, timeout=15,
                          follow_redirects=False, trust_env=False) as response:
            if response.status_code != 200:
                raise ValueError(f"CloudFile HTTP {response.status_code}")
            buf = bytearray()
            for chunk in response.iter_bytes(65536):
                if len(buf) + len(chunk) > MAX_BYTES:
                    raise ValueError("CloudFile response exceeds 4 MiB")
                buf.extend(chunk)
            return bytes(buf), response.headers
    except httpx.HTTPError:
        raise ValueError("CloudFile connection failed") from None


def api(endpoint, **params):
    token = identity.get()
    if not token:
        raise ValueError("User identity required")
    raw, headers = fetch(base() + endpoint, params=params, token=token)
    try:
        return json.loads(raw), headers
    except ValueError:
        raise ValueError("Invalid CloudFile JSON response") from None


def download(ticket):
    target = trusted_url(ticket)
    allowed = trusted_url(os.environ.get("CLOUDFILE_DOWNLOAD_ORIGIN", base()))
    if (target.scheme, target.netloc) != (allowed.scheme, allowed.netloc):
        raise ValueError("Unexpected file service origin")
    return fetch(ticket)[0]


for tool in Files(base, api, download).tools():
    server.tool()(tool)


class PersonalTokens:
    """Each opaque MCP client credential maps to one independently provisioned Hub user token."""
    def __init__(self, app, mapping):
        self.app = app
        self.mapping = Path(mapping)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        from starlette.datastructures import Headers
        scheme, _, key = Headers(scope=scope).get("authorization", "").partition(" ")
        try:
            bindings = json.loads(self.mapping.read_text())
            digest = hashlib.sha256(key.encode()).hexdigest()
            token = bindings.get(digest) if key and scheme.lower() == "bearer" else None
        except (OSError, ValueError, AttributeError):
            return await JSONResponse({}, status_code=503)(scope, receive, send)
        if not isinstance(token, str) or not token:
            return await JSONResponse({}, status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
        ctx = identity.set(token)
        try:
            await self.app(scope, receive, send)
        finally:
            identity.reset(ctx)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    base()
    # HTTP client request logs would otherwise include temporary download URLs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.http:
        app = PersonalTokens(server.streamable_http_app(), os.environ["CLOUDFILE_MCP_BINDINGS"])
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    else:
        identity.set(os.environ["CLOUDFILE_USER_TOKEN"])
        server.run(transport="stdio")
