import base64
import hashlib
import http.client
import io
import json
import os
import subprocess
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from .experiments import MODEL
from .skills import inspect_zip, require
from .store import PI_ERRORS, Store
from .telemetry import post
from .transport import local_proxy


class PiFailure(ValueError):
    pass


class ModelDisabled(ValueError):
    pass


def pi_payload(raw, sha, data):
    require(hashlib.sha256(raw).hexdigest() == sha)
    cfg = inspect_zip(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        prefix = next(p for p in z.namelist() if p.split("/")[-1] == "SKILL.md")[:-8]
        files = {}
        for i in z.infolist():
            require(i.filename.startswith(prefix) or i.is_dir())
            p = i.filename[len(prefix) :]
            if i.is_dir() or p == "SKILL.md":
                continue
            require(all(part and not part.startswith(".") for part in p.split("/")))
            require(p not in files)
            files[p] = z.read(i).decode()
    return dict(
        name=cfg["name"], instructions=cfg["instructions"], files=files, input=data
    )


def run_pi(payload):
    url = os.getenv("AGENTPIER_PI_URL")
    key = os.getenv("AGENTPIER_PI_KEY")
    if not (url and key):
        raise ModelDisabled()
    env = {"PATH": os.environ["PATH"], "HOME": "/nonexistent"}
    proxy = os.getenv("AGENTPIER_PI_PROXY")
    if proxy:
        local_proxy(proxy)
        env.update(HTTPS_PROXY="http://" + proxy, NODE_USE_ENV_PROXY="1")
    try:
        p = subprocess.run(
            ["node", str(Path(__file__).with_name("pi.mjs"))],
            input=json.dumps(dict(payload, url=url, key=key, model=MODEL)).encode(),
            capture_output=True,
            env=env,
            timeout=46,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("Pi timeout") from None
    if p.returncode:
        code = p.stderr.decode(errors="ignore").strip().splitlines()
        raise PiFailure(code[-1] if code and code[-1] in PI_ERRORS else "pi_session")
    require(len(p.stdout) <= 131072)
    result = json.loads(p.stdout)
    require(
        result["engine"] == "pi"
        and result["model"] == MODEL
        and result["text"]
    )
    return result


def execute(job):
    fields = job["fields"]
    if fields:
        u = urlsplit(job["input"]["url"])
        parts = dict(host=u.hostname, path=u.path, scheme=u.scheme, port=u.port)
        return {key: parts[key] for key in fields}
    if job.get("pi_archive"):
        data = dict(job["input"])
        if "pi_endpoint" in job:
            require(job["pi_endpoint"] == Store._pi_endpoint())
            payload = pi_payload(
                base64.b64decode(job["pi_archive"], validate=True), job["sha256"], data
            )
            require(not payload["files"])
            return run_pi(dict(payload, single=True))
        require(
            os.getenv("AGENTPIER_PI_MANUAL") == "1"
            and data.pop("agentpier_pi", None) == MODEL
        )
        return run_pi(
            pi_payload(
                base64.b64decode(job["pi_archive"], validate=True), job["sha256"], data
            )
        )
    url, model, key = [
        os.getenv("AGENTPIER_MODEL" + suffix) for suffix in ("_URL", "", "_KEY")
    ]
    if not all((url, model, key)):
        raise ModelDisabled()
    reply = post(
        url,
        {
            "model": model,
            "messages": [
                {"role": "system", "content": job["instructions"]},
                {"role": "user", "content": json.dumps(job["input"])},
            ],
        },
        {"Authorization": "Bearer " + key},
    )
    content = reply["choices"][0]["message"]["content"]
    require(isinstance(content, str) and len(content) <= 32768)
    return {"text": content}


def rpc(base, token, path, payload):
    u = urlsplit(base)
    require(u.username is None and not u.query and not u.fragment)
    if u.scheme == "https":
        cls = http.client.HTTPSConnection
    else:
        require(u.scheme == "http" and u.hostname == "127.0.0.1")
        cls = http.client.HTTPConnection
    conn = cls(u.hostname, u.port, timeout=10)
    try:
        conn.request(
            "POST",
            u.path.rstrip("/") + path,
            json.dumps(payload).encode(),
            {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        require(response.status == 200)
        return json.loads(response.read())
    finally:
        conn.close()


def poll(base, runner, token):
    path = "/runner/" + runner
    while True:
        try:
            job = rpc(base, token, path + "/claim", {})
            if not job:
                time.sleep(0.35)
                continue
            receipt = {"lease": job["lease"]}
            try:
                receipt["result"] = execute(job)
            except PiFailure as exc:
                receipt.update(failed=True, error=str(exc))
            except ModelDisabled:
                receipt.update(failed=True, error="model_disabled")
            except (
                OSError,
                ValueError,
                TypeError,
                LookupError,
                AttributeError,
                http.client.HTTPException,
                RecursionError,
            ):
                receipt.update(failed=True, error="execution_failed")
            rpc(base, token, path + "/finish/" + job["id"], receipt)
        except (OSError, ValueError, http.client.HTTPException):
            time.sleep(2)
