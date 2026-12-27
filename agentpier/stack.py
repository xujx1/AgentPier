"""Private operator session and supervision of local-only child services."""

import contextlib
import hashlib
import json
import os
import secrets
import signal
import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

from .skills import inspect_zip, pack, publish, require
from .transport import exchange

ROOT = Path(__file__).resolve().parents[1]
MODEL_SHA = "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d"


def key():
    return secrets.token_urlsafe(32)


def check_children(children):
    if any(proc.poll() is not None for proc in children):
        raise RuntimeError("required runtime exited; restart service")


@contextlib.contextmanager
def child(script, config, *, children=None):
    env = {
        "PATH": os.environ["PATH"],
        "NODE_LLAMA_CPP_SKIP_DOWNLOAD": "true",
        "HOME": config.get("home", str(ROOT / ".agentpier")),
    }
    proc = subprocess.Popen(
        ["node", str(ROOT / script)],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        proc.stdin.write(json.dumps(config) + "\n")
        proc.stdin.flush()
        port = int(proc.stdout.readline().strip())
        require(0 < port <= 65535)
        if children is not None:
            children.append(proc)
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


class Console:
    def __init__(self, home):
        self.home = home
        self.launcher = home / "console.html"
        self.lock = threading.RLock()
        self.sessions = {}
        self.modes = {}
        self.exchange_key = key()
        self.local_trace = None
        self.model = "external" if os.getenv("AGENTPIER_MODEL_URL") else "off"

    def launch(self, base, auto):
        self.base = base
        temp = self.launcher.with_suffix(".tmp")
        temp.write_text(
            '<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
            '<title>AgentPier</title><form method="post" action="'
            + base
            + '/console/unlock">'
            '<input type="hidden" name="code" value="' + self.exchange_key + '">'
            "<button>打开 AgentPier 控制台</button></form><script>document.forms[0].submit()</script>"
        )
        temp.replace(self.launcher)
        if auto:
            webbrowser.open(self.launcher.as_uri())

    def unlock(self, code):
        with self.lock:
            if not secrets.compare_digest(code, ("code=" + self.exchange_key).encode()):
                return None
            self.exchange_key = key()
            self.launch(self.base, False)
            now = time.monotonic()
            self.sessions = {k: v for k, v in self.sessions.items() if v > now}
            token = key()
            self.sessions[token] = now + 3600
            return token

    def authorized(self, token):
        with self.lock:
            return self.sessions.get(token, 0) > time.monotonic()

    def mode(self, raw):
        sha = hashlib.sha256(raw).hexdigest()
        if sha not in self.modes:
            self.modes[sha] = "parse" if inspect_zip(raw)["fields"] else "model"
        return self.modes[sha]

    def publish(self, raw, version):
        entry = publish(raw, version)
        self.mode(raw)
        return entry

    def trace(self, rid):
        if not self.local_trace:
            raise KeyError("not found")
        status, raw = exchange(
            "GET", self.registry + "/traces/" + rid, self.local_trace
        )
        if status != 200:
            raise KeyError("not found")
        return json.loads(raw)


@contextlib.contextmanager
def stack(home, args):
    if args.cmd != "up":
        yield None
        return

    ui = Console(home)
    with contextlib.ExitStack() as children:
        read, write, trace = key(), key(), key()
        ui.registry = children.enter_context(
            child(
                "sites/local.mjs",
                {"home": str(home), "read": read, "write": write, "trace": trace},
            )
        )
        os.environ.update(
            AGENTPIER_REGISTRY=ui.registry,
            AGENTPIER_REGISTRY_READ=read,
            AGENTPIER_REGISTRY_WRITE=write,
        )
        if args.allow_host:
            os.environ["AGENTPIER_IMPORT_HOSTS"] = ",".join(args.allow_host)
        if (
            not any(
                os.getenv("AGENTPIER_LF_" + k) for k in ("URL", "SECRET", "PROJECT")
            )
            and not args.no_trace
        ):
            ui.local_trace = trace
            os.environ.update(
                AGENTPIER_LF_URL=ui.registry,
                AGENTPIER_LF_PROJECT="local",
                AGENTPIER_LF_SECRET=trace,
            )
        if args.no_trace:
            for name in ("URL", "SECRET", "PROJECT"):
                os.environ.pop("AGENTPIER_LF_" + name, None)
        if args.local_model:
            directory = ROOT / ".agentpier" / "model"
            require(
                hashlib.sha256((directory / "smol.gguf").read_bytes()).hexdigest()
                == MODEL_SHA
            )
            token = key()
            url = children.enter_context(
                child("agentpier/model.mjs", dict(directory=str(directory), key=token))
            )
            os.environ.update(
                AGENTPIER_MODEL_URL=url + "/v1/chat/completions",
                AGENTPIER_MODEL_KEY=token,
                AGENTPIER_MODEL="smollm2-135m",
            )
            ui.model = "local"
        for name in ["link-report", "short-answer"]:
            ui.publish(pack(ROOT / "examples" / name), "1.0.0")
        try:
            yield ui
        finally:
            ui.launcher.unlink(missing_ok=True)


@contextlib.contextmanager
def temporal_endpoint(home, args, *, children=None):
    def stop(signum, frame):
        raise SystemExit(0)

    if args.cmd == "up":
        signal.signal(signal.SIGTERM, stop)
    address = os.getenv("AGENTPIER_TEMPORAL")
    if not getattr(args, "temporal_dev", False):
        yield address
        return
    require(not address)
    from .temporal import Dispatch  # noqa: F401

    cli = ROOT / ".agentpier" / "bin" / "temporal"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [
            str(cli) if cli.is_file() else "temporal",
            "server",
            "start-dev",
            "--headless",
            "--ip",
            "127.0.0.1",
            "--port",
            str(port),
            "--db-filename",
            str(home / "temporal.db"),
            "--log-level",
            "error",
        ],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "TEMPORAL_CLI_DISABLE_VERSION_CHECK": "1",
        },
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 40
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), 0.3):
                    pass
            except OSError:
                time.sleep(0.15)
                continue
            if children is not None:
                children.append(proc)
            yield f"127.0.0.1:{port}"
            return
        raise OSError("Temporal unavailable")
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
