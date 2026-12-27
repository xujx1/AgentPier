"""No patched transports. Launch two processes with a temporary private data directory."""

import hashlib
import http.client
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from test_runtime import bundle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def request(base, path, key="", data=None, status=200):
    endpoint = urlsplit(base)
    conn = http.client.HTTPConnection("127.0.0.1", endpoint.port, timeout=75)
    assert endpoint.hostname == "127.0.0.1"
    headers = {"Authorization": "Bearer " + key}
    if data is not None and not isinstance(data, bytes):
        data = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    try:
        conn.request("POST" if data is not None else "GET", path, data, headers)
        response = conn.getresponse()
        raw = response.read()
        assert response.status == status, (path, response.status, status)
        return json.loads(raw)
    finally:
        conn.close()


def start(home, *options):
    child = subprocess.Popen(
        [sys.executable, "-m", "agentpier", "up", "--no-open", "--port", "0", *options],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
        env={"PATH": os.environ["PATH"], "AGENTPIER_HOME": str(home)},
    )
    try:
        base = child.stdout.readline().strip()
        assert base.startswith("http://127.0.0.1:"), (
            "up must start the complete private stack"
        )
        admin = json.loads((home / "access.json").read_text())["admin"]
        return child, base, admin
    except BaseException:
        stop(child)
        raise


def stop(child):
    child.terminate()
    child.wait(timeout=12)
    child.stdout.close()


def exercise(base, admin, spec, version="1.0.0", target="https://example.org/guides"):
    entry = request(base, "/import", admin, dict(spec, version=version), 201)
    task = request(base, "/tasks", admin, entry, 201)
    rid = request(base, task["path"], task["token"], {"url": target}, 202)["id"]
    for _ in range(240):
        record = request(base, "/runs/" + rid, admin)
        if (
            record["status"] in ("failed", "succeeded")
            and record["observation"] != "pending"
        ):
            break
        time.sleep(0.25)
    assert record["status"] == "succeeded", record["status"]
    assert record["observation"] == "sent"
    trace = request(base, "/traces/" + rid, admin)
    spans = trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert (
        len(spans) == 2
        and spans[0]["traceId"] == rid
        and spans[1]["parentSpanId"] == spans[0]["spanId"]
    )
    assert "example.org" not in json.dumps(trace)
    return record


def main():
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        home = Path(temp)
        child, base, admin = start(home)
        try:
            from agentpier.skills import pack

            info = request(base, "/console/info", admin)
            assert info["registry"] != base
            request(info["registry"], "/skills", status=401)
            request(base, "/console/info", status=401)
            raw = pack(ROOT / "examples/link-report")
            spec = request(base, "/registry/2.3.4", admin, raw, 201)
            assert spec["sha256"] == hashlib.sha256(raw).hexdigest()
            assert spec in request(base, "/registry", admin)
            assert spec == request(base, "/registry/2.3.4", admin, raw, 201)
            reader = json.loads((home / "access.json").read_text())["reader"]
            request(base, "/registry/2.3.5", reader, raw, 403)
            request(base, "/registry/2.3.4", admin, bundle(), 409)
            request(base, "/registry/2.3.4", admin, b"invalid", 400)
            request(
                base,
                "/import",
                admin,
                dict(spec, source="registry", sha256="0" * 64),
                400,
            )
            record = exercise(base, admin, dict(spec, source="registry"), "2.3.4")
            assert record["result"] == {"host": "example.org", "path": "/guides"}
            print(
                "real Worker PUT -> catalog -> GET -> digest -> task -> Runner -> OTLP read-back passed"
            )
        finally:
            stop(child)
        child, base, admin = start(home)
        try:
            assert spec in request(base, "/registry", admin)
            assert (
                request(base, "/runs/" + record["id"], admin)["sha256"]
                == spec["sha256"]
            )
            assert request(base, "/traces/" + record["id"], admin)["resourceSpans"]
            print("registry, run and trace survived restart")
        finally:
            stop(child)


if __name__ == "__main__":
    main()
