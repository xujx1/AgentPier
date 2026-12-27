"""Run inside Docker with an isolated journal, real Pi and loopback model/score fixtures."""

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from agentpier.eval_cloud import Platform
from agentpier.runner import PiFailure, execute
from agentpier.skills import pack
from agentpier.store import Store

calls = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert payload["model"] == "qwen4-35b-a3b" and not payload.get("tools")
        messages = json.dumps(payload["messages"])
        assert "read_file" not in messages and "/skill/SKILL.md" not in messages
        assert "Return the city." in messages and "France?" in messages
        calls.append(1)
        if len(calls) > 3:
            self.send_error(429)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, reason in (
            (dict(role="assistant", content="Paris"), None),
            ({}, "stop"),
        ):
            chunk = dict(
                id="fixture",
                object="chat.completion.chunk",
                created=1,
                model=payload["model"],
                choices=[dict(index=0, delta=delta, finish_reason=reason)],
            )
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


with HTTPServer(("127.0.0.1", 0), Model) as http, tempfile.TemporaryDirectory() as tmp:
    threading.Thread(target=http.serve_forever, daemon=True).start()
    os.environ.update(
        AGENTPIER_PI_URL="http://127.0.0.1:%d/v1" % http.server_port,
        AGENTPIER_PI_KEY="fixture",
        AGENTPIER_LF_PROJECT="fixture",
    )
    os.environ.pop("AGENTPIER_PI_PROXY", None)
    root = Path(tmp)
    (root / "SKILL.md").write_text(
        "---\nname: capitals\ndescription: Find capital cities\n---\nReturn the city."
    )
    archive = pack(root)
    db = Store(root / "isolated.db")
    p = Platform(db)
    target = db.upload("capitals", "1.0.0", archive, remote=1)
    items = [
        dict(
            input=dict(input="France?", url="https://example.org/" + str(i)),
            expectedOutput="Paris",
            critical=False,
        )
        for i in range(3)
    ]
    ds = p.save_dataset("inputs", items)
    t = db.deploy(
        dict(
            target,
            pi=dict(confirm=True, dataset=ds, limit=4),
            max_attempts=1,
            defaults=items[2]["input"],
            interval=60,
        ),
        now=0,
    )["id"]
    p.bind(target, ds, "word", True, now=0, tasks=[t])
    db.trigger(t, items[0]["input"], now=1)
    db.trigger(t, items[1]["input"], source="manual", now=2)
    db.tick(60)
    for i in range(3):
        job = db.claim("local", 61 + i)
        result = execute(job)
        assert result["turns"] == 1 and result["reads"] == 0
        db.finish(job["id"], job["lease"], result, now=65 + i)
        db.observed(job["id"], "sent")
    assert len(calls) == 3
    scores = []

    def record(evt):
        scores.append(
            dict(
                evt,
                projectId="fixture",
                subject=dict(
                    kind="observation", id=evt["observationId"], traceId=evt["traceId"]
                ),
            )
        )

    with (
        patch.object(p.cloud, "write_score", side_effect=record),
        patch.object(p.cloud, "list", return_value=scores),
    ):
        p.scan()
        ids = [
            s["id"] for s in p.state()["scores"] if s["verified"] and s["value"] == 1
        ]
        assert len(ids) == 3
        assert (
            p.action(dict(action="curate", name="snapshot", scores=ids))["items"]
            == items
        )
    db.tick(120)
    try:
        execute(db.claim("local", 121))
    except PiFailure as err:
        assert str(err) == "pi_limit"
    else:
        raise AssertionError("missing rate-limit signal")
    assert len(calls) == 4 and db.listing("tasks")[0]["due"] is None
    http.shutdown()
    print(
        "PASS isolated Pi: three single turns, fixture scores and lineage, 429 without retry"
    )
