import http.client
import json
import os
import re
import secrets
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import hosting
from .skills import MAX, NAME, VERSION, Conflict, catalog, imported, publish, require
from .telemetry import observe


class Forbidden(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def console_page(self):
        ui = getattr(self.server, "console", None)
        if not ui:
            return False
        pages = {
            "/": ("console.html", "text/html"),
            "/console.js": ("console.js", "text/javascript"),
            "/console.css": ("console.css", "text/css"),
        }
        if getattr(ui, "docker", False):
            pages = {
                "/": ("manage.html", "text/html"),
                "/manage.eval.js": ("manage.eval.js", "text/javascript"),
                "/manage.js": ("manage.js", "text/javascript"),
                "/manage.css": ("manage.css", "text/css"),
            }
        pages["/manage.i18n.js"] = ("manage.i18n.js", "text/javascript")
        unlock = (
            not getattr(ui, "docker", False)
            and self.command == "POST"
            and self.path == "/console/unlock"
        )
        if not unlock and (self.command != "GET" or self.path not in pages):
            return False
        if getattr(ui, "docker", False):
            if not ui.accepts(self.headers):
                raise Forbidden()
        elif "http://" + self.headers.get("Host", "") != ui.base:
            raise Forbidden()
        token = ""
        if unlock:
            require("Transfer-Encoding" not in self.headers)
            size = int(self.headers.get("Content-Length", "0"))
            token = ui.unlock(self.rfile.read(size)) if 0 < size < 160 else None
            if not token:
                raise Forbidden()
        file, typ = pages["/" if unlock else self.path]
        data = (
            Path(__file__)
            .with_name(file)
            .read_bytes()
            .replace(b"__SESSION__", token.encode())
        )
        self.send_response(200)
        self.send_header("Content-Type", typ + "; charset=utf-8")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Referrer-Policy",
            "same-origin" if getattr(ui, "docker", False) else "no-referrer",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return True

    def handle_request(self):
        try:
            if self.console_page():
                return
            status, body = self.route()
        except Forbidden:
            status, body = 403, {"error": "forbidden"}
        except Conflict:
            status, body = 409, {"error": "conflict"}
        except KeyError as exc:
            status = 404 if exc.args == ("not found",) else 400
            body = {"error": "unknown record or missing field"}
        except (ValueError, TypeError, OverflowError, RecursionError):
            status, body = 400, {"error": "invalid request or package"}
        except (OSError, sqlite3.Error, http.client.HTTPException):
            status, body = 503, {"error": "dependency unavailable"}
        except Exception:
            status, body = 500, {"error": "internal error"}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET = handle_request

    def route(self):
        app, db, path = self.server, self.server.db, self.path
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        ui = getattr(app, "console", None)
        if getattr(ui, "docker", False) and "X-AgentPier-Reviewer" in self.headers:
            if (
                not ui.review_identity(self.headers)
                or "X-AgentPier-Console" not in self.headers
                or (self.command != "GET" and path != "/console/evaluation")
            ):
                raise Forbidden()
        if getattr(ui, "docker", False) and "X-AgentPier-Console" in self.headers:
            if not ui.demo_request(self.command, path, self.headers):
                raise Forbidden()
            browser = True
        else:
            if not token or not token.isascii():
                return 401, {"error": "bearer required"}
            browser = bool(
                ui and not getattr(ui, "docker", False) and ui.authorized(token)
            )
        if (
            browser
            and not getattr(ui, "docker", False)
            and (
                "http://" + self.headers.get("Host", "") != ui.base
                or self.headers.get("Origin", ui.base) != ui.base
            )
        ):
            raise Forbidden()
        admin = browser or secrets.compare_digest(token, app.admin)
        if self.command == "GET":
            if not admin and not secrets.compare_digest(token, app.reader):
                return 401, {"error": "reader authorization required"}
            if browser and getattr(ui, "docker", False):
                if path == "/console/evaluation":
                    return 200, dict(
                        app.evaluation.state(),
                        reviewer=bool(ui.review_identity(self.headers)),
                    )
                if path == "/console/catalog":
                    return 200, hosting.directory(db)
                history = re.fullmatch(
                    rf"/console/catalog/({NAME})/([1-9][0-9]{{0,9}})", path
                )
                if history:
                    return 200, hosting.history(db, history[1], int(history[2]))
            lookup = re.fullmatch(rf"/console/langfuse/({NAME})", path)
            if lookup and getattr(ui, "docker", False):
                if not admin:
                    raise Forbidden()
                if not db.same_project():
                    raise Conflict("hosting project changed")
                return 200, hosting.labels(lookup[1])
            if path == "/console/info" and ui:
                if not admin:
                    raise Forbidden()
                return 200, {
                    "registry": ui.registry,
                    "cloud": (
                        os.getenv("AGENTPIER_LF_URL", "")
                        if getattr(ui, "docker", False)
                        else ""
                    ),
                    "modes": ui.modes.copy(),
                    "model": ui.model,
                    "runners": sorted(app.runners),
                    "temporal": db.temporal,
                    "temporal_address": app.temporal_address,
                    "observation": (
                        "local"
                        if ui.local_trace
                        else ("external" if os.getenv("AGENTPIER_LF_URL") else "off")
                    ),
                }
            package = re.fullmatch(rf"/console/package/({NAME})/({VERSION})", path)
            if package and getattr(ui, "docker", False):
                if not browser:
                    raise Forbidden()
                return 200, dict(
                    ui.package(db.package(package[1], package[2])), version=package[2]
                )
            if path == "/registry" and not os.getenv("AGENTPIER_REGISTRY_READ"):
                return 503, {"error": "registry not configured"}
            if path == "/registry":
                return 200, catalog()
            if ui and re.fullmatch("/traces/[0-9a-f]{32}", path):
                if not admin:
                    raise Forbidden()
                if not db.same_project():
                    raise Forbidden()
                db.run(path.split("/")[-1])
                return 200, ui.trace(path.split("/")[-1])
            if browser and path == "/console/overview" and getattr(ui, "docker", False):
                return 200, db.overview()
            if browser and path == "/console/tasks":
                return 200, db.task_settings()
            if path == "/runs":
                return 200, db.list_runs()
            if browser and path in ("/skills", "/tasks"):
                rows = db.listing(path[1:])
                for row in rows:
                    sha = row["sha256"]
                    row["mode"] = ui.modes.get(sha) or ui.mode(
                        db.package(row["name"], row["version"])
                    )
                return 200, rows
            if path in ("/tasks", "/skills", "/runners"):
                return 200, db.listing(path[1:])
            if re.fullmatch("/runs/[a-f0-9]{32}", path):
                return 200, db.run(path.split("/")[-1])
            raise KeyError("not found")

        call = re.fullmatch(r"/tasks/([a-f0-9]{32})/run", path)
        worker = re.fullmatch(
            rf"/runner/({NAME})/(claim|finish/([a-f0-9]{{32}}))", path
        )
        if call:
            if not db.authorized(call[1], token):
                raise Forbidden()
        elif worker:
            if not secrets.compare_digest(app.runners.get(worker[1], ""), token):
                raise Forbidden()
        elif not admin:
            if not (
                getattr(ui, "docker", False)
                and re.fullmatch(rf"/skills/({NAME})/({VERSION})", path)
                and ui.publication_allowed(token, self.headers)
            ):
                raise Forbidden()

        require("Transfer-Encoding" not in self.headers)
        size = int(self.headers.get("Content-Length", "0"))
        package = re.fullmatch(rf"/skills/({NAME})/({VERSION})", path)
        store = re.fullmatch(rf"/registry/({VERSION})", path)
        docker = getattr(ui, "docker", False)
        publish_file = re.fullmatch(
            rf"/console/publish/(markdown|zip)/({VERSION})", path
        )
        if publish_file and not (browser and docker):
            raise Forbidden()
        require(0 < size <= (MAX if package or store or publish_file else 512 * 1024))
        raw = self.rfile.read(size)
        require(len(raw) == size)
        if publish_file:
            return 201, hosting.publication(db, publish_file[2], raw, publish_file[1])
        if docker and store:
            raise Forbidden()
        if docker and package:
            require(self.headers.get("X-Hosting") == "langfuse")
            return 201, hosting.publication(
                db, package[2], raw, "zip", package[1], self.headers.get("X-Sha256")
            )
        if store and not os.getenv("AGENTPIER_REGISTRY_WRITE"):
            raise Forbidden()
        if store:
            return 201, (ui.publish if ui else publish)(raw, store[1])
        if package:
            return 201, db.upload(
                package[1], package[2], raw, self.headers.get("X-Sha256")
            )
        data = json.loads(raw)
        require(isinstance(data, dict))
        if path == "/console/evaluation":
            if not browser or not docker:
                raise Forbidden()
            reviewer = ui.review_identity(self.headers)
            if (data.get("action") == "decide" and not reviewer) or (
                reviewer and data.get("action") not in ("decide", "refresh", "datasets")
            ):
                raise Forbidden()
            return 200, app.evaluation.action(data, reviewer)
        if call:
            return 202, {
                "id": db.trigger(call[1], data, self.headers.get("Idempotency-Key"))
            }
        if worker:
            if worker[2] == "claim":
                return 200, db.claim(worker[1])
            rid = worker[3]
            state = db.finish(
                rid,
                data["lease"],
                data.get("result"),
                data.get("failed", False),
                runner=worker[1],
                error=data.get("error"),
            )
            return 200, {"status": state}
        if path == "/console/langfuse" and getattr(ui, "docker", False):
            require(set(data) == {"name", "version", "remote"})
            return 201, hosting.pull(db, data["name"], data["version"], data["remote"])
        if path == "/import":
            if docker:
                require(data.get("hosting") == "langfuse")
            raw = imported(data)
            if docker:
                entry = hosting.publication(
                    db, data["version"], raw, "zip", data["name"]
                )
                return 201, dict(entry, source_sha256=data["sha256"])
            if data.get("format") == "markdown":
                entry = db.upload(data["name"], data["version"], raw)
                return 201, dict(entry, source_sha256=data["sha256"])
            return 201, db.upload(data["name"], data["version"], raw, data["sha256"])
        if browser and re.fullmatch("/console/run/[a-f0-9]{32}", path):
            return 202, {
                "id": db.trigger(
                    path.split("/")[-1],
                    data,
                    self.headers.get("Idempotency-Key"),
                    source="manual",
                )
            }
        manage = re.fullmatch(r"/tasks/([a-f0-9]{32})/(resume|settings)", path)
        if manage:
            if manage[2] == "resume":
                db.resume(manage[1])
            else:
                require(data.get("runner") in app.runners)
                db.settings(manage[1], data)
            return 200, {"saved": True}
        if path == "/tasks":
            require("sha256" in data and data.get("runner", "local") in app.runners)
            return 201, db.deploy(data, require_hosted=docker)
        if re.fullmatch("/runs/[a-f0-9]{32}/retry", path):
            return 202, {
                "id": db.retry(path.split("/")[2], self.headers.get("Idempotency-Key"))
            }
        if re.fullmatch("/tasks/[a-f0-9]{32}/pause", path):
            db.pause(path.split("/")[2])
            return 200, {"paused": True}
        raise KeyError("not found")


class Server(ThreadingHTTPServer):
    def __init__(self, db, port, admin, reader, runners, *, bind="127.0.0.1"):
        self.db, self.admin, self.reader, self.runners = db, admin, reader, runners
        super().__init__((bind, port), Handler)

    def observations(self):
        while True:
            try:
                for rid in self.db.unobserved():
                    run = self.db.run(rid)
                    state = "off" if not self.db.same_project() else observe(run)
                    self.db.observed(rid, state)
            except sqlite3.OperationalError:
                time.sleep(1)
            time.sleep(0.2)

    def schedule(self):
        while True:
            try:
                self.db.tick()
            except sqlite3.OperationalError:
                time.sleep(1)
            time.sleep(0.25)
