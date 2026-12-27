"""Opt-in outbound JSON with explicit endpoints and no redirection."""

import hashlib
import json
import os
import secrets

from .skills import require
from .transport import connection


def post(url, body, headers):
    conn, path = connection(url)
    try:
        conn.request(
            "POST",
            path,
            json.dumps(body).encode(),
            {"Content-Type": "application/json", **headers},
        )
        res = conn.getresponse()
        require(200 <= res.status < 300)
        data = res.read(262145)
        require(len(data) <= 262144)
        return json.loads(data or b"{}")
    finally:
        conn.close()


def root_id(rid):
    return hashlib.sha256(("agentpier:" + rid).encode()).hexdigest()[:16]


def observe(run):
    base, project, secret = [
        os.getenv("AGENTPIER_LF_" + k) for k in ("URL", "PROJECT", "SECRET")
    ]
    if not any((base, project, secret)):
        return "off"
    if not all((base, project, secret)):
        return "incomplete"
    try:
        span = dict(
            traceId=run["id"],
            spanId=root_id(run["id"]),
            name="agentpier.execute",
            kind=1,
            startTimeUnixNano=str(int(run.get("created", run["started"]) * 1e9)),
            endTimeUnixNano=str(int(run["ended"] * 1e9)),
            status={"code": 1 if run["status"] == "succeeded" else 2},
            attributes=[
                {
                    "key": "agentpier.attempt",
                    "value": {"intValue": str(run["attempt"])},
                },
                {"key": "langfuse.observation.type", "value": {"stringValue": "agent"}},
            ],
        )
        result = run.get("result")
        if (
            isinstance(result, dict)
            and result.get("engine") == "pi"
            and result.get("model")
        ):
            span["attributes"].append(
                {
                    "key": "langfuse.observation.metadata.model",
                    "value": {"stringValue": result["model"]},
                }
            )
        if run.get("remote"):
            for field in ("name", "version", "remote", "sha256"):
                span["attributes"].append(
                    {
                        "key": "langfuse.observation.metadata.skill_" + field,
                        "value": {"stringValue": str(run[field])},
                    }
                )
        spans = [span]
        for attempt in run.get("attempts", []):
            spans.append(
                {
                    "name": "agentpier.attempt",
                    "traceId": run["id"],
                    "spanId": secrets.token_hex(8),
                    "parentSpanId": span["spanId"],
                    "kind": 1,
                    "startTimeUnixNano": str(int(attempt["started"] * 1e9)),
                    "endTimeUnixNano": str(int(attempt["ended"] * 1e9)),
                    "status": {"code": 1 if attempt["status"] == "succeeded" else 2},
                    "attributes": [
                        {
                            "key": "agentpier.attempt",
                            "value": {"intValue": str(attempt["attempt"])},
                        }
                    ],
                }
            )
        response = post(
            base.rstrip("/") + "/api/public/otel/v1/traces",
            {
                "resourceSpans": [
                    {"scopeSpans": [{"scope": {"name": "agentpier"}, "spans": spans}]}
                ]
            },
            {
                "Authorization": "Bearer " + secret,
                "langfuse-project-id": project,
                "x-langfuse-ingestion-version": "4",
            },
        )
        return (
            "error"
            if int(response.get("partialSuccess", {}).get("rejectedSpans", 0))
            else "sent"
        )
    except Exception:
        return "error"
