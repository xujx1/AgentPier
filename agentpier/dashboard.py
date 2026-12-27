"""Docker-only console. Local demo requests do not depend on a login session."""

import base64
import hashlib
import io
import json
import os
import re
import secrets
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from .skills import inspect_zip, require
from .stack import Console
from .transport import connection


class Dashboard(Console):
    docker = True

    def __init__(self, home, port):
        super().__init__(home)
        self.base = f"http://127.0.0.1:{int(port)}"
        self.local_demo = os.getenv("AGENTPIER_LOCAL_DEMO") == "1"
        self.model = "local"
        self.gateway = self.publisher = self.reviewer = None
        origin = os.getenv("AGENTPIER_PLATFORM_ORIGIN")
        if origin is not None:
            require(
                re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?", origin)
            )
            self.local_demo = False
            self.base = origin
            self.gateway = self.read_secret("AGENTPIER_GATEWAY_FILE")
            if os.getenv("AGENTPIER_PUBLISH_FILE"):
                self.publisher = self.read_secret("AGENTPIER_PUBLISH_FILE")
                require(self.publisher != self.gateway)
            if os.getenv("AGENTPIER_REVIEW_FILE"):
                self.reviewer = self.read_secret("AGENTPIER_REVIEW_FILE")
                require(self.reviewer not in (self.gateway, self.publisher))
        elif os.getenv("AGENTPIER_GATEWAY_FILE") or os.getenv("AGENTPIER_PUBLISH_FILE"):
            raise ValueError("missing platform origin")

    @staticmethod
    def read_secret(key):
        filename = os.getenv(key)
        require(filename)
        value = Path(filename).read_text().strip()
        require(re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", value))
        return value

    def accepts(self, headers):
        if headers.get("Host") != urlsplit(self.base).netloc:
            return False
        if self.gateway is None:
            return self.local_demo
        token = headers.get("X-AgentPier-Gateway", "")
        return token.isascii() and secrets.compare_digest(token, self.gateway)

    def review_identity(self, headers):
        token = headers.get("X-AgentPier-Reviewer", "")
        if (
            self.gateway
            and self.reviewer
            and token.isascii()
            and secrets.compare_digest(token, self.reviewer)
        ):
            return "independent-reviewer"
        return None

    def publication_allowed(self, token, headers):
        return bool(
            self.publisher
            and self.accepts(headers)
            and secrets.compare_digest(token, self.publisher)
        )

    @property
    def registry(self):
        return ""

    @staticmethod
    def package(raw):
        cfg = inspect_zip(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files = [p for p in z.namelist() if not p.endswith("/")]
            entry = next(p for p in files if p.split("/")[-1] == "SKILL.md")
            return dict(
                sha256=hashlib.sha256(raw).hexdigest(),
                files=files,
                markdown=z.read(entry).decode(),
                name=cfg["name"],
                archive=base64.b64encode(raw).decode(),
            )

    def demo_request(self, method, path, headers):
        """Only the local workspace UI. This is not authentication of local users."""
        if not self.accepts(headers) or headers.get("X-AgentPier-Console") != "1":
            return False
        if (
            "Authorization" in headers
            or headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
        ):
            return False
        if headers.get("Origin", self.base if method == "GET" else "") != self.base:
            return False
        if method == "GET":
            return path in (
                "/skills",
                "/tasks",
                "/runs",
                "/runners",
            ) or path.startswith(("/console/", "/runs/", "/traces/"))
        return method == "POST" and (
            path == "/tasks"
            or path in ("/console/langfuse", "/console/evaluation")
            or path.startswith(("/console/publish/", "/console/run/"))
            or re.fullmatch(r"/tasks/[a-f0-9]{32}/(settings|resume|pause)", path)
            is not None
            or re.fullmatch(r"/runs/[a-f0-9]{32}/retry", path) is not None
        )

    def trace(self, rid):
        require(re.fullmatch(r"[a-f0-9]{32}", rid))
        host = os.getenv("AGENTPIER_LF_URL")
        if not host:
            return {"state": "off", "spans": []}
        require(urlsplit(host).scheme == "https" and urlsplit(host).netloc)
        project = os.environ["AGENTPIER_LF_PROJECT"]
        public = os.getenv("AGENTPIER_LF_PUBLIC", project)
        credentials = base64.b64encode(
            (public + ":" + os.environ["AGENTPIER_LF_SECRET"]).encode()
        ).decode()
        conn, path = connection(host + "/api/public/v2/observations")
        try:
            conn.request(
                "GET",
                path + "?traceId=" + rid + "&fields=core,basic&limit=30",
                headers={"Authorization": "Basic " + credentials},
            )
            res = conn.getresponse()
            if res.status != 200:
                return {"state": "error", "spans": []}
            raw = res.read(524289)
            require(len(raw) <= 524288)
            rows = json.loads(raw)["data"]
        finally:
            conn.close()
        spans = [
            {
                k: x.get(k)
                for k in (
                    "id",
                    "name",
                    "parentObservationId",
                    "startTime",
                    "endTime",
                    "level",
                )
            }
            for x in rows
            if x.get("traceId") == rid
            and x.get("name") in ("agentpier.execute", "agentpier.attempt")
        ]
        roots = {
            x["id"]
            for x in spans
            if x["name"] == "agentpier.execute"
            and not x["parentObservationId"]
            and x["id"]
            and x["endTime"]
        }
        children = [
            x
            for x in spans
            if x["name"] == "agentpier.attempt"
            and x["parentObservationId"] in roots
            and x["endTime"]
        ]
        return {"state": "verified" if children else "waiting", "spans": spans}
