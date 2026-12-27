"""Configure the AgentPier Compose service and run explicit maintenance checks."""

import argparse
import functools
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentpier.skills import pack, publish  # noqa: E402
from agentpier.transport import connection, exchange  # noqa: E402

NAME = "atlas-answer"
VERSION = "1.0.0"
SAMPLE = {
    "url": "https://example.org/france",
    "input": "What is the capital of France?",
}


def check(ok, label):
    if not ok:
        raise RuntimeError(label)


def docker(*args, body=None):
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "PATH",
            "HOME",
            "TMPDIR",
            "DOCKER_CONFIG",
            "DOCKER_HOST",
            "COMPOSE_PROJECT_NAME",
            "AGENTPIER_PORT",
        }
    }
    env.setdefault("DOCKER_HOST", "unix:///var/run/docker.sock")
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    proc = subprocess.run(
        ["docker", "compose", *args],
        cwd=ROOT,
        input=body,
        capture_output=True,
        timeout=90,
        env=env,
    )
    check(proc.returncode == 0, "compose " + args[0] + " failed")
    return proc.stdout


@functools.lru_cache(maxsize=1)
def check_target():
    host = os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    check(host.startswith("unix:///"), "local Docker socket required")
    port = int(os.getenv("AGENTPIER_PORT", "18787"))
    check(
        docker("port", "pier", "8787").strip() == f"127.0.0.1:{port}".encode(),
        "local Compose mapping mismatch",
    )
    identity = docker("ps", "-q", "pier").decode().strip()
    check(
        len(identity) == 64 and all(c in "0123456789abcdef" for c in identity),
        "expected one local service",
    )


def control(cmd, **values):
    check_target()
    return json.loads(
        docker(
            "exec",
            "-T",
            "pier",
            "python",
            "-m",
            "agentpier.box",
            "control",
            body=json.dumps(dict(cmd=cmd, **values)).encode(),
        )
    )


def api(path, token, body=None, expect=200, replay=None):
    conn = http.client.HTTPConnection(
        "127.0.0.1", int(os.environ.get("AGENTPIER_PORT", "18787")), timeout=80
    )
    headers = {"Authorization": "Bearer " + token}
    if replay:
        headers["Idempotency-Key"] = replay
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    try:
        conn.request("POST" if body is not None else "GET", path, body, headers)
        res = conn.getresponse()
        check(res.status == expect, f"{path} HTTP {res.status} expected {expect}")
        return json.load(res)
    finally:
        conn.close()


def invoke(entry):
    access = control("access")
    a, r = access["admin"], access["reader"]
    task = api("/tasks", a, entry, 201)
    api(task["path"], r, SAMPLE, 403)
    nonce = secrets.token_hex(16)
    rid = api(task["path"], task["token"], SAMPLE, 202, nonce)["id"]
    print("api_run", rid, flush=True)
    check(api(task["path"], task["token"], SAMPLE, 202, nonce)["id"] == rid, "replayed")
    api(task["path"], task["token"], dict(SAMPLE, input="changed"), 409, nonce)
    for _ in range(300):
        row = api("/runs/" + rid, r)
        if row["status"] in ("failed", "succeeded") and row["observation"] != "pending":
            break
        time.sleep(0.4)
    check(row["status"] == "succeeded", "task " + row["status"])
    check(row["input"] == SAMPLE and row["source"] == "http", "different request")
    check(
        row["task"] == task["id"] and row["runner"] == "local" and row["attempt"] == 1,
        "wrong execution",
    )
    check(
        all(row[k] == entry[k] for k in ("name", "version", "sha256")),
        "package changed",
    )
    check("paris" in row["result"]["text"].lower(), "model answer")
    workflow = control("workflow", id=rid)
    check(
        workflow["id"] == "agentpier-" + rid
        and workflow["result"] == "succeeded"
        and workflow["run_id"],
        "workflow failed",
    )
    check(
        len([x for x in api("/runs", r) if x["task"] == task["id"]]) == 1,
        "duplicate run",
    )
    return dict(
        skill=entry,
        task=task["id"],
        path=task["path"],
        run=rid,
        runner=row["runner"],
        attempts=row["attempt"],
        answer=row["result"]["text"],
        workflow=workflow,
        observation=row["observation"],
    )


def langfuse(*args):
    exe = os.getenv("LANGFUSE_CLI") or shutil.which("langfuse")
    check(exe, "Langfuse CLI missing")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "LANGFUSE_HOST": os.environ["AGENTPIER_LF_URL"],
        "LANGFUSE_BASE_URL": os.environ["AGENTPIER_LF_URL"],
        "LANGFUSE_PUBLIC_KEY": os.environ["AGENTPIER_LF_PUBLIC"],
        "LANGFUSE_SECRET_KEY": os.environ["AGENTPIER_LF_SECRET"],
    }
    p = subprocess.run(
        [exe, "api", *args, "--json"], env=env, capture_output=True, timeout=40
    )
    check(p.returncode == 0, "Langfuse CLI request failed")
    rows = json.loads(p.stdout)
    while isinstance(rows, dict):
        rows = rows.get("data", rows.get("body", []))
    check(isinstance(rows, list), "Langfuse response")
    return rows


def cloud_read(rid):
    for delay in [1, 3, 6, 10, 20, 30, 45]:
        time.sleep(delay)
        rows = langfuse(
            "observations",
            "list",
            "--fields",
            "core,basic",
            "--trace-id",
            rid,
            "--limit",
            "10",
        )
        hits = [x for x in rows if x.get("traceId") == rid]
        roots = [x for x in hits if x.get("name") == "agentpier.execute"]
        kids = [x for x in hits if x.get("name") == "agentpier.attempt"]
        if not roots or not kids:
            continue
        check(
            len(roots) == len(kids) == 1
            and kids[0].get("parentObservationId") == roots[0]["id"],
            "unexpected spans",
        )
        check(
            all(x.get("level") != "ERROR" and x.get("endTime") for x in roots + kids),
            "cloud status",
        )
        return dict(
            trace_id=rid,
            execution=roots[0]["id"],
            attempt=kids[0]["id"],
            parent_verified=True,
        )
    raise RuntimeError("trace not visible, verify again using run ID")


def with_route(config):
    proxy = os.getenv("AGENTPIER_CONTAINER_SITES_PROXY")
    if proxy:
        config["AGENTPIER_SITES_PROXY"] = proxy
    if "AGENTPIER_LF_URL" in config and os.getenv("AGENTPIER_CONTAINER_LF_PROXY"):
        config["AGENTPIER_LF_PROXY"] = os.environ["AGENTPIER_CONTAINER_LF_PROXY"]
    return config


def configure_app():
    """Configure the single service without legacy Sites permissions."""
    check_target()
    names = ("URL", "PROJECT", "PUBLIC", "SECRET")
    config = {"AGENTPIER_LF_" + k: os.getenv("AGENTPIER_LF_" + k, "") for k in names}
    check(all(config.values()), "missing Langfuse configuration")
    check(
        re.fullmatch(r"https://[a-zA-Z0-9.-]+", config["AGENTPIER_LF_URL"]),
        "expected Langfuse HTTPS origin",
    )
    pi_url, pi_key = os.getenv("AGENTPIER_PI_URL"), os.getenv("AGENTPIER_PI_KEY")
    if pi_url or pi_key:
        check(pi_url and pi_key, "Pi requires both URL and key")
        config.update(AGENTPIER_PI_URL=pi_url, AGENTPIER_PI_KEY=pi_key)
        if os.getenv("AGENTPIER_CONTAINER_PI_PROXY"):
            config["AGENTPIER_PI_PROXY"] = os.environ["AGENTPIER_CONTAINER_PI_PROXY"]
    projects = langfuse("projects", "list")
    check(
        len(projects) == 1 and projects[0].get("id") == config["AGENTPIER_LF_PROJECT"],
        "Langfuse project mismatch",
    )
    if config["AGENTPIER_LF_PUBLIC"] == config["AGENTPIER_LF_PROJECT"]:
        del config["AGENTPIER_LF_PUBLIC"]
    if os.getenv("AGENTPIER_CONTAINER_LF_PROXY"):
        config["AGENTPIER_LF_PROXY"] = os.environ["AGENTPIER_CONTAINER_LF_PROXY"]
    check(
        control("configure", config=config).get("configured"), "configuration rejected"
    )


def activate(site_only=False):
    check_target()
    if site_only:
        config = {
            k: os.environ[k]
            for k in (
                "AGENTPIER_REGISTRY",
                "AGENTPIER_REGISTRY_READ",
                "AGENTPIER_SITES_TOKEN",
            )
        }
        check(
            control("configure", config=with_route(config))["configured"],
            "site configuration",
        )
        return
    # Reject invalid reads before storing the first complete configuration.
    base = os.environ["AGENTPIER_REGISTRY"]
    status, raw = exchange(
        "GET", base + "/skills", os.environ["AGENTPIER_REGISTRY_READ"]
    )
    check(
        status == 200 and isinstance(json.loads(raw), list),
        "private catalog unavailable",
    )
    projects = langfuse("projects", "list")
    check(
        len(projects) == 1
        and "agentpier" in projects[0]["name"].lower().replace(" ", ""),
        "wrong observability project",
    )
    config = {
        k: os.environ[k]
        for k in [
            "AGENTPIER_REGISTRY",
            "AGENTPIER_REGISTRY_READ",
            "AGENTPIER_SITES_TOKEN",
            "AGENTPIER_LF_URL",
            "AGENTPIER_LF_SECRET",
        ]
    }
    config["AGENTPIER_LF_PROJECT"] = projects[0]["id"]
    if os.environ["AGENTPIER_LF_PUBLIC"] != projects[0]["id"]:
        config["AGENTPIER_LF_PUBLIC"] = os.environ["AGENTPIER_LF_PUBLIC"]
    check(
        control("configure", config=with_route(config))["configured"], "configuration"
    )


def run():
    raw = pack(ROOT / "examples" / NAME)
    spec = dict(name=NAME, version=VERSION, sha256=hashlib.sha256(raw).hexdigest())
    base = os.environ["AGENTPIER_REGISTRY"].rstrip("/")
    url = f"{base}/skills/{NAME}/{VERSION}"
    check(
        base.startswith("https://") and os.environ["AGENTPIER_SITES_TOKEN"],
        "private origin required",
    )
    check_target()
    check(publish(raw, VERSION) == spec, "published digest")
    print("site_published", spec["sha256"], flush=True)
    read = os.environ["AGENTPIER_REGISTRY_READ"]
    status, download = exchange("GET", url, read)
    check(status == 200 and download == raw, "download differs")
    origin, _ = connection(url)
    try:
        origin.request(
            "GET",
            f"/skills/{NAME}/{VERSION}",
            headers={"Authorization": "Bearer " + read},
        )
        res = origin.getresponse()
        denied = res.read(512 * 1024)
        check(
            res.status in (301, 302, 303, 307, 308, 401, 403, 404)
            or (
                res.status == 200
                and "text/html" in res.getheader("Content-Type", "")
                and b"PK" not in denied[:2]
            ),
            "private access not enforced",
        )
        check(raw not in denied, "served without Sites authorization")
        print("private_gate", res.status, flush=True)
    finally:
        origin.close()
    check(
        exchange("GET", url, "invalid")[0] in (401, 403), "bad application key accepted"
    )
    check(exchange("PUT", url, read, raw)[0] in (401, 403), "read identity wrote")
    changed = io.BytesIO()
    with zipfile.ZipFile(changed, "w") as archive:
        archive.writestr(
            "SKILL.md",
            (ROOT / "examples" / NAME / "SKILL.md").read_bytes() + b"\nRevision.\n",
        )
    check(
        exchange(
            "PUT", url, os.environ["AGENTPIER_REGISTRY_WRITE"], changed.getvalue()
        )[0]
        == 409,
        "mutable version",
    )
    check(exchange("GET", url, read) == (200, raw), "conflict changed bytes")
    activate()
    access = control("access")
    check(spec in api("/registry", access["reader"]), "catalog")
    a = access["admin"]
    api("/registry/" + VERSION, a, raw, 403)
    api("/import", a, dict(spec, source="registry", sha256="0" * 64), 400)
    deployed = api("/import", a, dict(spec, source="registry"), 201)
    check(spec == deployed, "downloaded digest")
    print("container_import", deployed["sha256"], flush=True)
    proof = invoke(deployed)
    check(proof["observation"] == "sent", "observation delivery")
    proof.update(origin=base, cloud=cloud_read(proof["run"]))
    return proof


def install():
    """Install the published example using only the container's read identity."""
    access = control("access")
    spec = dict(
        name=NAME,
        version=VERSION,
        sha256=hashlib.sha256(pack(ROOT / "examples" / NAME)).hexdigest(),
    )
    check(
        spec in api("/registry", access["reader"]),
        "missing version or different digest",
    )
    received = api("/import", access["admin"], dict(spec, source="registry"), 201)
    check(received == spec, "imported digest differs")
    return received


def open_console(opener=None):
    """Open the same fixed, loopback-only URL users can bookmark."""
    import webbrowser

    port = int(os.getenv("AGENTPIER_PORT", "18787"))
    target = f"http://127.0.0.1:{port}/"

    def system_browser(url):
        if sys.platform == "darwin":
            return subprocess.run(["/usr/bin/open", url], timeout=12).returncode == 0
        return webbrowser.open(url)

    check((opener or system_browser)(target), "请在浏览器中打开 " + target)


def existing():
    """Use the previously verified package without requiring any publisher credentials."""
    a = control("access")["admin"]
    spec = dict(
        name=NAME,
        version=VERSION,
        sha256=hashlib.sha256(pack(ROOT / "examples" / NAME)).hexdigest(),
    )
    check(spec in api("/skills", a), "verified version not installed")
    return invoke(spec)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--open", action="store_true")
    commands.add_argument("--status", action="store_true")
    commands.add_argument("--verify-run")
    commands.add_argument("--install", action="store_true")
    commands.add_argument("--call", action="store_true")
    commands.add_argument("--site-only", action="store_true")
    commands.add_argument(
        "--configure",
        action="store_true",
        help="configure Langfuse and optional Pi without Sites",
    )
    commands.add_argument("--activate", action="store_true")
    commands.add_argument("--legacy-e2e", action="store_true")
    args = parser.parse_args()
    if args.open:
        open_console()
    elif args.status:
        state = control("state")
        print("AgentPier 已启动 · 本机端口", int(os.getenv("AGENTPIER_PORT", "18787")))
        print("Temporal · Runner 已集成")
        print(
            "Langfuse", "配置已加载" if state["observation"] else "未配置，暂不可发布和选择 Skill 版本"
        )
    elif args.install:
        print(json.dumps(install()))
    elif args.call:
        print(json.dumps(existing(), indent=2))
    elif args.site_only:
        activate(site_only=True)
    elif args.configure:
        try:
            configure_app()
        except Exception:
            raise SystemExit(
                "配置未确认。请检查 Docker、Langfuse CLI、项目 ID、凭据和服务地址。"
            ) from None
        print("应用配置已保存。请在版本库核对 Langfuse 连接。")
    elif args.activate:
        activate()
    elif args.verify_run:
        print(json.dumps(cloud_read(args.verify_run)))
    elif args.legacy_e2e:
        print(json.dumps(run()))
    else:
        parser.print_help()
