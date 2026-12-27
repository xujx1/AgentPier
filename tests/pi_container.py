"""Exercise the installed Pi AgentHarness against a loopback streaming model, without credentials."""

import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from agentpier.runner import run_pi

marker = secrets.token_hex(10)
calls = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append(len(calls))
        assert data["model"] == "qwen4-35b-a3b"
        if len(calls) == 1:
            assert data["tools"][0]["function"][
                "name"
            ] == "read_file" and marker not in json.dumps(data)
            delta = dict(
                role="assistant",
                tool_calls=[
                    dict(
                        index=0,
                        id="call_test",
                        type="function",
                        function=dict(
                            name="read_file", arguments='{"path":"note.txt"}'
                        ),
                    )
                ],
            )
            reason = "tool_calls"
        else:
            assert data["messages"][-1]["role"] == "tool" and marker in str(
                data["messages"][-1]["content"]
            )
            delta = dict(role="assistant", content=marker)
            reason = "stop"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for d, r in ((delta, None), ({}, reason)):
            obj = dict(
                id="test",
                object="chat.completion.chunk",
                created=1,
                model="qwen4-35b-a3b",
                choices=[dict(index=0, delta=d, finish_reason=r)],
            )
            self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


with HTTPServer(("127.0.0.1", 0), Model) as http:
    threading.Thread(target=http.serve_forever, daemon=True).start()
    os.environ.update(
        AGENTPIER_PI_URL="http://127.0.0.1:%d/v1" % http.server_port,
        AGENTPIER_PI_KEY="isolated-fixture",
    )
    os.environ.pop("AGENTPIER_PI_PROXY", None)
    r = run_pi(
        dict(
            name="probe",
            instructions="Read the bundled file.",
            files={"note.txt": marker},
            input={"input": "read"},
        )
    )
    assert (
        r["text"] == marker and r["turns"] == 2 and r["reads"] == 1 and len(calls) == 2
    )
    print("Pi AgentHarness verified: 2 turns, 1 bundled read")
    http.shutdown()
