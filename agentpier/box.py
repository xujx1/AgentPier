"""Isolated Compose service. Configuration arrives over a container-only Unix socket."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import socket
import sys
from pathlib import Path

# Keep the frequent Compose probe independent of workflow SDK startup cost.
if __name__ == "__main__" and sys.argv[1:] == ["health"]:
    with socket.create_connection(("127.0.0.1", 8787), 2):
        pass
    sys.exit(0)

from . import hosting, vault
from .__main__ import credentials, daemon, workflows
from .dashboard import Dashboard
from .runner import poll
from .server import Server
from .skills import MAX, Conflict, require
from .stack import MODEL_SHA, check_children, child, key, temporal_endpoint
from .store import Store
from .transport import local_proxy

KEYS = Path("/vault/private")
CONTROL = "/tmp/pier.sock"
SITE = {"AGENTPIER_REGISTRY", "AGENTPIER_REGISTRY_READ", "AGENTPIER_SITES_TOKEN"}
OBS = {"AGENTPIER_LF_URL", "AGENTPIER_LF_SECRET", "AGENTPIER_LF_PROJECT"}


PI = {"AGENTPIER_PI_URL", "AGENTPIER_PI_KEY"}


def validate(values):
    proxies = {"AGENTPIER_SITES_PROXY", "AGENTPIER_LF_PROXY"}
    optional = {"AGENTPIER_LF_PUBLIC"}
    require(isinstance(values, dict))
    if PI.intersection(values) or "AGENTPIER_PI_PROXY" in values:
        require(PI.issubset(values))
        require(
            re.fullmatch(
                r"https://(?:[a-z0-9-]+\.cn-beijing\.maas|dashscope)\.aliyuncs\.com/compatible-mode/v1",
                values["AGENTPIER_PI_URL"],
            )
        )
        require(re.fullmatch(r"[!-~]{12,512}", values["AGENTPIER_PI_KEY"]))
        if "AGENTPIER_PI_PROXY" in values:
            local_proxy(values["AGENTPIER_PI_PROXY"])
        values = {
            k: v for k, v in values.items() if k not in PI and k != "AGENTPIER_PI_PROXY"
        }
        if not values:
            return
    require(
        isinstance(values, dict)
        and set(values) - proxies - optional in (OBS, SITE, SITE | OBS)
    )
    require(not optional.intersection(values) or OBS.issubset(values))
    for proxy in proxies.intersection(values):
        local_proxy(values[proxy])
    require("AGENTPIER_SITES_PROXY" not in values or SITE.issubset(values))
    require("AGENTPIER_LF_PROXY" not in values or OBS.issubset(values))
    require(
        all(
            isinstance(x, str) and re.fullmatch(r"[!-~]{1,8192}", x)
            for x in values.values()
        )
    )
    for k in ("AGENTPIER_REGISTRY", "AGENTPIER_LF_URL"):
        if k in values:
            require(re.fullmatch(r"https://[a-zA-Z0-9.-]+", values[k]))
    # Do not retarget a running instance or change its observation destination.
    require(
        not any(
            os.getenv(k) and os.getenv(k) != values.get(k)
            for k in SITE | OBS | proxies | optional
        )
    )


def persist(values, home, keys):
    previous = vault.load(home, keys) or {}
    values = {**previous, **values}
    validate(values)
    vault.save(home, keys, values)
    os.environ.update(values)


def restore(home, keys):
    values = vault.load(home, keys)
    if values is not None:
        validate(values)
        os.environ.update(values)


def forget(home, keys):
    with vault.exclusive(home):
        vault.forget(home, keys)


async def workflow_result(endpoint, rid):
    from temporalio.client import Client

    require(re.fullmatch("[0-9a-f]{32}", rid))
    client = await Client.connect(endpoint)
    handle = client.get_workflow_handle("agentpier-" + rid)
    result = await asyncio.wait_for(handle.result(), 35)
    description = await handle.describe()
    return dict(id=description.id, run_id=description.run_id, result=result)


def wire(conn):
    buf = bytearray()
    while True:
        data = conn.recv(4096)
        if not data:
            break
        buf.extend(data)
        require(len(buf) <= 2 * MAX)
    return json.loads(buf)


def control(listener, app, endpoint, home):
    while True:
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(8)
            try:
                data = wire(conn)
                cmd = data["cmd"]
                if cmd == "configure":
                    persist(data["config"], home, KEYS)
                    response = {"configured": True}
                elif cmd == "upload":
                    try:
                        raw = base64.b64decode(data["archive"], validate=True)
                        require(data.get("hosting") == "langfuse")
                        args = (data["name"], data["version"], raw, data["sha256"])
                        response = hosting.publish(app.db, *args)
                    except OSError:
                        response = {"error": "unavailable"}
                    except Conflict:
                        response = {"error": "conflict"}
                    except (ValueError, TypeError, KeyError):
                        response = {"error": "invalid"}
                elif cmd == "bind-hosted":
                    response = {"bound": app.db.bind_hosted_tasks()}
                elif cmd == "state":
                    response = {
                        "registry": all(os.getenv(k) for k in SITE),
                        "observation": all(os.getenv(k) for k in OBS),
                    }
                elif cmd == "access":
                    response = {"admin": app.admin, "reader": app.reader}
                elif cmd == "workflow":
                    response = asyncio.run(workflow_result(endpoint, data["id"]))
                else:
                    raise ValueError()
                conn.sendall(json.dumps(response).encode())
            except Exception:
                try:
                    conn.sendall(b"{}")
                except OSError:
                    pass


def serve(home):
    restore(home, KEYS)
    require(home.is_dir() and home.stat().st_mode & 0o077 == 0)
    model = Path("/opt/model")
    require(hashlib.sha256((model / "smol.gguf").read_bytes()).hexdigest() == MODEL_SHA)
    args = argparse.Namespace(cmd="up", temporal_dev=True)
    token = key()
    children = []
    with (
        temporal_endpoint(home, args, children=children) as endpoint,
        child(
            "agentpier/model.mjs",
            dict(home=str(home), directory=str(model), key=token),
            children=children,
        ) as url,
        socket.socket(socket.AF_UNIX) as listener,
    ):
        os.environ.update(
            AGENTPIER_MODEL_URL=url + "/v1/chat/completions",
            AGENTPIER_MODEL_KEY=token,
            AGENTPIER_MODEL="smollm2-135m",
        )
        listener.bind(CONTROL)
        listener.listen(4)
        db = Store(home / "agentpier.db", temporal=True)
        with Server(db, 8787, *credentials(home), bind="0.0.0.0") as app:
            # serve_forever runs this hook even when no HTTP requests arrive.
            app.service_actions = lambda: check_children(children)
            app.temporal_address = endpoint
            app.console = Dashboard(home, os.getenv("AGENTPIER_PORT", "18787"))
            from .eval_cloud import Platform

            app.evaluation = Platform(db)
            daemon(app.evaluation.worker)
            daemon(control, listener, app, endpoint, home)
            daemon(app.schedule)
            daemon(app.observations)
            daemon(workflows, db, endpoint, "agentpier")
            daemon(poll, "http://127.0.0.1:8787", "local", app.runners["local"])
            print("AgentPier API ready with Temporal and local inference")
            app.serve_forever()


def main():
    os.umask(0o077)
    home = Path(os.environ["AGENTPIER_HOME"])
    if len(sys.argv) == 1:
        with vault.exclusive(home):
            serve(home)
    elif sys.argv[1:] == ["forget"]:
        forget(home, KEYS)
        print("Saved configuration removed. Task history retained.")
    elif sys.argv[1] == "control":
        req = json.load(sys.stdin)
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(80)
            conn.connect(CONTROL)
            conn.sendall(json.dumps(req).encode())
            conn.shutdown(socket.SHUT_WR)
            answer = wire(conn)
            require(answer)
            json.dump(answer, sys.stdout)
    else:
        raise ValueError()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("AgentPier runtime or private configuration unavailable")
