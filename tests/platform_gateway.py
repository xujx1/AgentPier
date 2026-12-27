"""Isolated HTTPS gateway and stdio MCP. Synthetic Langfuse upstream, no external writes."""

import base64
import hashlib
import http.client
import json
import os
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentpier.dashboard import Dashboard  # noqa: E402
from agentpier.server import Server  # noqa: E402
from agentpier.store import Store  # noqa: E402


def run(home):
    cert, key = home / "cert.pem", home / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    gateway, publisher = home / "gateway", home / "publisher"
    gateway.write_text(secrets.token_urlsafe(32))
    publisher.write_text(secrets.token_urlsafe(32))
    session = secrets.token_urlsafe(32)
    db = Store(home / "platform.db")
    app = Server(
        db, 0, secrets.token_urlsafe(), secrets.token_urlsafe(), {"local": "internal"}
    )
    app.temporal_address = "fixture"

    class Gateway(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def route(self):
            publish = self.command == "POST" and self.path.startswith("/skills/")
            if not publish and self.headers.get("Cookie") != session:
                return self.send_error(403)
            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in ("x-agentpier-gateway", "cookie")
            }
            headers["X-AgentPier-Gateway"] = gateway.read_text()
            data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            conn = http.client.HTTPConnection("127.0.0.1", app.server_port, timeout=10)
            try:
                conn.request(self.command, self.path, body=data, headers=headers)
                r = conn.getresponse()
                self.send_response(r.status)
                self.end_headers()
                self.wfile.write(r.read())
            finally:
                conn.close()

        do_GET = do_POST = route

    edge = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    edge.socket = ctx.wrap_socket(edge.socket, server_side=True)
    origin = f"https://127.0.0.1:{edge.server_port}"
    config = dict(
        AGENTPIER_PLATFORM_ORIGIN=origin,
        AGENTPIER_PUBLISH_FILE=str(publisher),
        AGENTPIER_CA_FILE=str(cert),
    )
    with patch.dict(os.environ, dict(config, AGENTPIER_GATEWAY_FILE=str(gateway))):
        app.console = Dashboard(home, 18787)
    for server in [app, edge]:
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()

    def call(path, headers, method="GET", data=None):
        client = http.client.HTTPSConnection(
            "127.0.0.1",
            edge.server_port,
            context=ssl.create_default_context(cafile=str(cert)),
            timeout=10,
        )
        try:
            client.request(method, path, headers=headers, body=data)
            r = client.getresponse()
            return r.status, r.read()
        finally:
            client.close()

    fixture = {}

    def cloud(name="", body=None, version=None, label=None, **kwargs):
        if body:
            fixture.update(body, name="platform-test", version=1, labels=["latest"])
            for f in fixture["files"]:
                f["sha256Hash"] = base64.b64encode(
                    hashlib.sha256(f["content"].encode()).digest()
                ).decode()
        if kwargs.get("page"):
            return dict(
                data=[
                    dict(name="platform-test", latestVersion=1, productionVersion=None)
                ],
                meta=dict(hasNextPage=False),
            )
        return fixture or None

    try:
        assert call("/", {})[0] == 403
        assert call("/", {"Cookie": session})[0] == 200
        header = {"Cookie": session, "X-AgentPier-Console": "1", "Origin": origin}
        assert call("/tasks", dict(header, Origin="https://other.invalid"))[0] == 403
        assert (
            call(
                "/tasks", dict(header, Authorization="Bearer " + publisher.read_text())
            )[0]
            == 403
        )
        assert (
            call(
                "/tasks",
                {"Cookie": session, "Authorization": "Bearer " + publisher.read_text()},
            )[0]
            == 401
        )
        assert (
            call(
                "/skills/platform-test/1.0.0",
                {"Authorization": "Bearer wrong"},
                "POST",
                b"bad",
            )[0]
            == 403
        )
        direct = http.client.HTTPConnection("127.0.0.1", app.server_port, timeout=5)
        direct.request("GET", "/tasks", headers=dict(header, Host=origin[8:]))
        assert direct.getresponse().status == 403
        direct.close()
        args = dict(
            version="1.0.0",
            markdown="---\nname: platform-test\ndescription: Synthetic test\n---\nHello.\n",
        )
        msg = dict(
            jsonrpc="2.0",
            id=1,
            method="tools/call",
            params=dict(name="upload_skill", arguments=args),
        )
        with patch("agentpier.hosting.request", side_effect=cloud):
            proc = subprocess.run(
                [sys.executable, "scripts/pier_mcp.py"],
                input=json.dumps(msg) + "\n",
                capture_output=True,
                env=dict(os.environ, **config),
                text=True,
                check=True,
                timeout=20,
            )
            result = json.loads(proc.stdout)["result"]
            assert not result["isError"]
            spec = json.loads(result["content"][0]["text"])
            assert spec["remote"] == 1 and spec["name"] == "platform-test"
            assert json.loads(call("/console/catalog", header)[1])[0]["latest"] == 1
            assert (
                call(
                    "/tasks",
                    header,
                    "POST",
                    json.dumps(dict(spec, title="平台验证")).encode(),
                )[0]
                == 201
            )
            assert json.loads(call("/tasks", header)[1])[0]["title"] == "平台验证"
            print(
                "PASS HTTPS workspace + restricted MCP publication + create task (isolated upstream)"
            )
    finally:
        for server in [edge, app]:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT) as path:
        run(Path(path))
