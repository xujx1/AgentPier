import argparse
import asyncio
import hashlib
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path

from .runner import poll
from .server import Server
from .skills import NAME, match, pack, publish, require
from .stack import stack, temporal_endpoint
from .store import Store


def credentials(home):
    path = home / "access.json"
    if not path.exists():
        with path.open("x") as f:
            json.dump(
                {k: secrets.token_urlsafe(32) for k in ("admin", "reader", "local")}, f
            )
    values = json.loads(path.read_text())
    admin = os.getenv("AGENTPIER_ADMIN", values["admin"])
    reader = os.getenv("AGENTPIER_READER", values["reader"])
    runners = json.loads(os.getenv("AGENTPIER_RUNNERS", "{}"))
    require(isinstance(runners, dict) and all(match(NAME, k) for k in runners))
    runners.setdefault("local", values["local"])
    keys = [admin, reader, *runners.values()]
    require(
        all(isinstance(k, str) and k.isascii() and len(k) >= 24 for k in keys)
        and len(set(keys)) == len(keys),
        "distinct credentials required",
    )
    return admin, reader, runners


def workflows(db, endpoint, queue):
    from .temporal import serve

    while True:
        try:
            asyncio.run(serve(db, endpoint, queue))
        except Exception:
            print("Temporal unavailable, pending dispatch retained", file=sys.stderr)
            time.sleep(5)


def daemon(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def serve(args):
    home = Path(os.getenv("AGENTPIER_HOME", ".agentpier"))
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        not home.is_symlink() and not (home.stat().st_mode & 0o077),
        "use a private data directory",
    )
    with temporal_endpoint(home.resolve(), args) as endpoint:
        run_service(home, args, endpoint)


def run_service(home, args, endpoint):
    if endpoint:
        require(endpoint.startswith("127.0.0.1:") and endpoint[10:].isdigit())
        from .temporal import Dispatch  # noqa: F401
    db = Store(home / "agentpier.db", temporal=bool(endpoint))
    with (
        Server(db, args.port, *credentials(home)) as server,
        stack(home.resolve(), args) as ui,
    ):
        server.console = ui
        server.temporal_address = endpoint
        base = f"http://127.0.0.1:{server.server_port}"
        daemon(server.schedule)
        daemon(server.observations)
        if endpoint:
            daemon(workflows, db, endpoint, os.getenv("AGENTPIER_QUEUE", "agentpier"))
        if not args.no_runner:
            daemon(poll, base, "local", server.runners["local"])
        print(base, flush=True)
        if ui:
            ui.launch(base, not args.no_open)
        server.serve_forever()


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(prog="agentpier")
    subs = cli.add_subparsers(dest="cmd")
    for name in ("pack", "publish"):
        command = subs.add_parser(name)
        command.add_argument("folder")
        command.add_argument(
            "destination", help="ZIP path for pack, version for publish"
        )
    run = subs.add_parser("runner")
    run.add_argument("base")
    run.add_argument("name")
    up = subs.add_parser("up", help="private dashboard, registry, worker and runner")
    up.add_argument("--port", type=int, default=8787)
    up.add_argument("--no-open", action="store_true")
    up.add_argument("--no-runner", action="store_true")
    up.add_argument("--local-model", action="store_true")
    up.add_argument("--temporal-dev", action="store_true")
    up.add_argument("--no-trace", action="store_true")
    up.add_argument("--allow-host", action="append", default=[])
    service = subs.add_parser("serve")
    service.add_argument("--port", type=int, default=8787)
    service.add_argument("--no-runner", action="store_true")
    args = cli.parse_args(sys.argv[1:] or ["serve"])
    if args.cmd in ("serve", "up"):
        serve(args)
    elif args.cmd == "runner":
        require(match(NAME, args.name))
        poll(args.base, args.name, os.environ["AGENTPIER_RUNNER_KEY"])
    else:
        data = pack(args.folder)
        if args.cmd == "pack":
            with open(args.destination, "xb") as f:
                f.write(data)
        else:
            publish(data, args.destination)
        print(hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, KeyError, OSError, ImportError):
        sys.exit(
            "AgentPier failed. Check package, access, private directory, dependencies and port."
        )
