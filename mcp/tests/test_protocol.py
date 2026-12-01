import asyncio
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

RID = "c314d923-2ea8-4001-bb8e-9080fabd437d"
OID = "a" * 40
ARGS = {"repo_id": RID, "path": "/mail.eml"}
MAIL = b"""Subject: Test
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary=x

--x
Content-Type: text/plain

Approval
--x
Content-Type: text/plain
Content-Disposition: attachment; filename=spec.txt

Attachment content
--x--
"""


class Hub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        target = urlsplit(self.path)
        params = parse_qs(target.query)
        auth = self.headers.get("authorization")
        headers = {}
        if target.path == "/ticket":
            if auth:
                self.send_error(403)
                return
            body = MAIL
        elif auth != "Token alice":
            self.send_error(403)
            return
        elif target.path.endswith("/protection/v2/status/") and params["entry_type"] == ["file"]:
            body = json.dumps(dict(object_id=OID, native_repo=True, protected=True)).encode()
        elif target.path.endswith("/directory-entries/") or target.path.endswith("/search/"):
            body = b'{"data":[{"path":"/mail.eml"}]}'
        elif target.path == f"/api2/repos/{RID}/file/" and params["p"] == ["/mail.eml"]:
            headers["oid"] = self.server.ticket_oid
            body = json.dumps(f"http://127.0.0.1:{self.server.server_port}/ticket").encode()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


class Protocol(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
        cls.hub.ticket_oid = OID
        Thread(target=cls.hub.serve_forever, daemon=True).start()
        cls.env = dict(os.environ, CLOUDFILE_URL=f"http://127.0.0.1:{cls.hub.server_port}")
        cls.exe = str(Path(sys.executable).with_name("cloudfile-mcp"))

    @classmethod
    def tearDownClass(cls):
        cls.hub.shutdown()
        cls.hub.server_close()

    async def test_stdio(self):
        params = StdioServerParameters(command=self.exe, env=dict(self.env, CLOUDFILE_USER_TOKEN="alice"))
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            self.assertEqual({t.name for t in tools}, {"get_status", "read_version", "search_files", "list_directory"})
            for name, args in [("search_files", {"repo_id": RID, "query": "mail"}),
                               ("list_directory", {"repo_id": RID}), ("get_status", ARGS)]:
                self.assertFalse((await session.call_tool(name, args)).isError)
            result = await session.call_tool("read_version", dict(ARGS, object_id=OID))
            self.assertFalse(result.isError, result.content)
            data = json.loads(result.content[0].text)
            self.assertEqual(data["attachments"], ["spec.txt"])
            self.assertEqual(data["text"].strip(), "Approval")
            self.assertNotIn("ticket", str(data))
            self.assertTrue((await session.call_tool("read_version", dict(ARGS, object_id="b"*40))).isError)
            self.hub.ticket_oid = "b"*40
            try:
                self.assertTrue((await session.call_tool("read_version", dict(ARGS, object_id=OID))).isError)
            finally:
                self.hub.ticket_oid = OID

    async def test_http_users(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}/mcp"
        async def query(key):
            async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"}) as client:
                async with streamable_http_client(url, http_client=client) as (r, w, _), ClientSession(r, w) as session:
                    await session.initialize()
                    return (await session.call_tool("get_status", ARGS)).isError
        with TemporaryDirectory() as tmp:
            mapping = Path(tmp, "bindings")
            mapping.write_text(json.dumps({sha256(x.encode()).hexdigest(): x for x in ("alice", "bob")}))
            proc = subprocess.Popen([self.exe, "--http", "--port", str(port)],
                                    env=dict(self.env, CLOUDFILE_MCP_BINDINGS=str(mapping)))
            try:
                async with httpx.AsyncClient() as client:
                    for _ in range(100):
                        try:
                            response = await client.get(url)
                            break
                        except httpx.ConnectError:
                            await asyncio.sleep(.05)
                    else:
                        self.fail("Server did not start")
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(await asyncio.gather(query("alice"), query("bob")), [False, True])
                    mapping.write_text("{}")
                    self.assertEqual((await client.get(url, headers={"Authorization":"Bearer alice"})).status_code, 401)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
