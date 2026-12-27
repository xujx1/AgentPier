"""One stdio MCP tool. Docker is only contacted when the client requests an upload."""

import base64
import hashlib
import http.client
import io
import json
import os
import re
import ssl
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from chain import ROOT, control

from agentpier.skills import NAME, VERSION, inspect_zip, match, pack, require

TOOL = {
    "name": "upload_skill",
    "description": "Publish an approved Skill through AgentPier to the configured Langfuse project. Provide version and exactly one of directory (skills/<name> or examples/<name> under the AgentPier project) or markdown (complete SKILL.md). This always sends ALL packaged text files to Langfuse. Only use with explicit user authorization for that content. Never include secrets. No task is executed.",
    "inputSchema": {
        "type": "object",
        "required": ["version"],
        "additionalProperties": False,
        "properties": {
            "hosting": {"type": "string", "enum": ["langfuse"], "default": "langfuse"},
            "version": {"type": "string", "pattern": f"^{VERSION}$"},
            "directory": {"type": "string", "pattern": f"^(skills|examples)/{NAME}$"},
            "markdown": {"type": "string", "maxLength": 65536},
        },
    },
    "annotations": {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def package(args):
    require(
        isinstance(args, dict)
        and args.get("hosting", "langfuse") == "langfuse"
        and set(args) - {"hosting"}
        in ({"version", "directory"}, {"version", "markdown"})
    )
    require(match(VERSION, args["version"]))
    if "directory" in args:
        directory = args["directory"]
        require(match(rf"(skills|examples)/{NAME}", directory))
        folder = ROOT / directory
        require(not folder.parent.is_symlink() and folder.resolve() == folder)
        return pack(folder)
    doc = args["markdown"]
    require(isinstance(doc, str) and 0 < len(doc) <= 65536)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(zipfile.ZipInfo("SKILL.md"), doc.encode())
    return buffer.getvalue()


def result(text, error=True):
    return {"content": [{"type": "text", "text": text}], "isError": error}


def send_to_platform(raw, spec):
    origin = os.environ["AGENTPIER_PLATFORM_ORIGIN"]
    require(re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?", origin))
    token = Path(os.environ["AGENTPIER_PUBLISH_FILE"]).read_text().strip()
    require(re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", token))
    context = ssl.create_default_context(cafile=os.getenv("AGENTPIER_CA_FILE"))
    server = http.client.HTTPSConnection(
        urlsplit(origin).netloc, timeout=60, context=context
    )
    try:
        server.request(
            "POST",
            "/skills/" + spec["name"] + "/" + spec["version"],
            raw,
            {
                "Authorization": "Bearer " + token,
                "Content-Type": "application/zip",
                "X-Hosting": "langfuse",
                "X-Sha256": spec["sha256"],
            },
        )
        response = server.getresponse()
        if response.status == 409:
            return {"error": "conflict"}
        require(response.status == 201)
        return json.loads(response.read(4096))
    finally:
        server.close()


def upload(args):
    try:
        raw = package(args)
        name = inspect_zip(raw)["name"]
    except (OSError, ValueError, TypeError, RuntimeError):
        return result("检查版本号、目录范围、文件大小和 SKILL.md。")
    spec = dict(
        name=name, version=args["version"], sha256=hashlib.sha256(raw).hexdigest()
    )
    try:
        if (
            "AGENTPIER_PLATFORM_ORIGIN" in os.environ
            or "AGENTPIER_PUBLISH_FILE" in os.environ
        ):
            reply = send_to_platform(raw, spec)
        else:
            reply = control(
                "upload",
                hosting="langfuse",
                archive=base64.b64encode(raw).decode(),
                **spec,
            )
        require(isinstance(reply, dict))
    except Exception:
        return result(
            "未确认发布结果，请检查 AgentPier Docker 服务、发布权限和云端记录。"
        )
    if reply == {"error": "conflict"}:
        return result("版本冲突或发布待核验。请先核查远端记录，原件已保留。")
    if type(reply.get("remote")) is not int or reply["remote"] < 1:
        return result(
            "Langfuse 未确认发布。检查权限、文件与远端编号，勿直接换版本重发。"
        )
    spec["remote"] = reply["remote"]
    if reply != spec:
        return result("容器未确认版本和摘要，请检查内容后重试。")
    return result(json.dumps(spec), False)


def dispatch(req):
    method = req.get("method")
    args = req.get("params", {})
    require(isinstance(args, dict))
    if method == "initialize":
        requested = args.get("protocolVersion")
        return dict(
            protocolVersion=requested if requested in PROTOCOLS else PROTOCOLS[0],
            capabilities={"tools": {"listChanged": False}},
            serverInfo={"name": "agentpier", "version": "1.0.0"},
        )
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        require(args.get("name") == TOOL["name"])
        return upload(args.get("arguments"))
    raise KeyError()


def main():
    while True:
        line = sys.stdin.buffer.readline(1024 * 1024)
        if not line:
            return
        ident = None
        try:
            if not line.endswith(b"\n"):
                return
            req = json.loads(line)
            require(isinstance(req, dict) and req.get("jsonrpc") == "2.0")
            if "id" not in req:
                continue
            ident = req["id"]
            response = {"result": dispatch(req)}
        except (ValueError, TypeError, RecursionError):
            response = {"error": {"code": -32602, "message": "Invalid parameters"}}
        except KeyError:
            response = {"error": {"code": -32601, "message": "Unknown method"}}
        print(json.dumps(dict(response, jsonrpc="2.0", id=ident)), flush=True)


if __name__ == "__main__":
    main()
