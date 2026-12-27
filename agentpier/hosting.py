"""Explicit Langfuse Skill publication and verified numeric-version imports."""

import base64
import hashlib
import http.client
import io
import json
import os
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

from .skills import Conflict, identity, inspect_zip, match, require
from .store import digest
from .transport import connection

SUFFIXES = frozenset(
    """
md markdown mdx txt rst adoc json jsonc jsonl ndjson yaml yml toml xml csv tsv ini cfg
conf properties log html htm css scss sass less js jsx mjs cjs ts tsx py pyi sh bash
zsh fish ps1 rb go rs java c h cc cpp hpp cs swift kt kts lua r pl php sql graphql gql tex
""".split()
)


class Rejected(OSError):
    """Definite client rejection. No object was created."""


def validate_name(name):
    require(match(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) and len(name) <= 64)


def number(n):
    require(type(n) is int and 1 <= n <= 2147483647)
    return n


def request(name="", *, body=None, version=None, label=None, page=None, metadata=False):
    # One bounded retry for idempotent reads only, never for POST.
    try:
        return _request(
            name, body=body, version=version, label=label, page=page, metadata=metadata
        )
    except (OSError, http.client.HTTPException) as exc:
        if (
            body is not None
            or isinstance(exc, TimeoutError)
            or str(exc).startswith("Langfuse HTTP 4")
        ):
            raise
        time.sleep(0.25)
        return _request(
            name, body=body, version=version, label=label, page=page, metadata=metadata
        )


def _request(
    name="", *, body=None, version=None, label=None, page=None, metadata=False
):
    host = os.getenv("AGENTPIER_LF_URL", "").rstrip("/")
    public = os.getenv("AGENTPIER_LF_PUBLIC") or os.getenv("AGENTPIER_LF_PROJECT")
    secret = os.getenv("AGENTPIER_LF_SECRET")
    if not (public and secret and match(r"https://[a-zA-Z0-9.-]+", host)):
        raise OSError("product hosting unavailable")
    url = host + "/api/public/skills"
    query = ""
    if page is not None:
        require(not name and body is None and not version and not label)
        query = f"?page={number(page)}&limit=50"
    elif body is None:
        validate_name(name)
        url += "/" + name
        if label:
            require(label in ("latest", "production") and version is None)
            query = "?label=" + label
        else:
            query = f"?version={number(version)}&includeContent=" + (
                "false" if metadata else "true"
            )
    auth = base64.b64encode((public + ":" + secret).encode()).decode()
    conn, path = connection(url)
    try:
        conn.request(
            "POST" if body else "GET",
            path + query,
            json.dumps(body, ensure_ascii=False).encode() if body else None,
            {"Authorization": "Basic " + auth, "Content-Type": "application/json"},
        )
        res = conn.getresponse()
        if res.status == 404 and not body:
            return None
        if body and res.status in (400, 401, 403, 413, 415, 422):
            raise Rejected()
        if res.status not in (200, 201):
            raise OSError("Langfuse HTTP " + str(res.status))
        raw = res.read(8_000_001)
        require(len(raw) <= 8_000_000)
        item = json.loads(raw)
        if page is not None:
            require(
                isinstance(item["data"], list)
                and type(item["meta"]["hasNextPage"]) is bool
            )
            return item
        require(isinstance(item, dict) and (body or item["name"] == name))
        number(item["version"])
        return item
    finally:
        conn.close()


def directory(db):
    """List the configured project's live directory, never infer it from installed ZIPs."""
    if not db.same_project():
        raise Conflict("hosting project changed")
    items = {}
    for page in range(1, 101):
        response = request(page=page)
        if not response:
            raise OSError("catalog unavailable")
        for skill in response["data"]:
            name = skill["name"]
            validate_name(name)
            prod = skill["productionVersion"]
            items[name] = dict(
                name=name,
                latest=number(skill["latestVersion"]),
                production=number(prod) if prod is not None else None,
            )
        if response["meta"]["hasNextPage"] is False:
            return list(items.values())
    raise OSError("catalog pagination limit")


def history(db, name, before):
    """Skills list has no version history. Check numeric versions in bounded batches."""
    validate_name(name)
    number(before)
    if not db.same_project():
        raise Conflict("hosting project changed")
    known = {
        row.get("remote"): row["version"]
        for row in db.listing("skills")
        if row["name"] == name
    }

    def describe(n):
        item = request(name, version=n, metadata=True)
        if item is None:
            return None
        require(item["version"] == n and item["name"] == name)
        match_note = re.fullmatch(
            r"AgentPier v([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}) sha256 [a-f0-9]{64}",
            item.get("commitMessage") or "",
        )
        # Versions authored outside AgentPier may only have a numeric Langfuse ID.
        version = known.get(n) or (
            match_note[1] if match_note else f"0.{n // 1000000}.{n % 1000000}"
        )
        return dict(
            name=name,
            version=version,
            numericOnly=not match_note
            and (n not in known or version == f"0.{n // 1000000}.{n % 1000000}"),
            remote=n,
            latest="latest" in item["labels"],
            production="production" in item["labels"],
        )

    after = max(0, before - 10)
    with ThreadPoolExecutor(max_workers=4) as executor:
        versions = [v for v in executor.map(describe, range(before, after, -1)) if v]
    return dict(versions=versions, before=after or None)


def labels(name):
    validate_name(name)
    result = {"name": name}
    for tag in ("latest", "production"):
        item = request(name, label=tag)
        if item:
            require(tag in item["labels"])
        result[tag] = item["version"] if item else None
    return result


def archive(name, files, verify=True):
    validate_name(name)
    require(isinstance(files, list) and 0 < len(files) <= 200)
    contents = {}
    size = 0
    for item in files:
        path, text = item["path"], item["content"]
        require(isinstance(text, str) and "\0" not in text)
        require(isinstance(path, str) and 0 < len(path) <= 240 and path not in contents)
        require(all(p and not p.startswith(".") for p in path.split("/")))
        require("." in path and path.rsplit(".", 1)[1].lower() in SUFFIXES)
        data = text.encode()
        size += len(data)
        require(size <= 1_000_000)
        if verify:
            sha = base64.b64encode(hashlib.sha256(data).digest()).decode()
            require(sha == item["sha256Hash"], "file digest mismatch")
        contents[path] = data
    require("SKILL.md" in contents)
    header = contents["SKILL.md"].decode().replace("\r\n", "\n").split("\n---\n")[0]
    require(re.search(r"^description:[ \t]*\S", header, re.MULTILINE))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for path, data in sorted(contents.items()):
            z.writestr(zipfile.ZipInfo(path), data)
    raw = out.getvalue()
    require(inspect_zip(raw)["name"] == name)
    return raw


def _files(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        # inspect_zip already validated the single Skill root and all children.
        paths = [p for p in z.namelist() if not p.endswith("/")]
        root = next(p for p in paths if p.split("/")[-1] == "SKILL.md")[:-8]
        require(all(p.startswith(root) for p in paths))
        return [{"path": p[len(root) :], "content": z.read(p).decode()} for p in paths]


def _preserve(db, name, version, canonical):
    # ZIP timestamps and compression are not part of the cloud manifest.
    # Compare every path and byte before retaining a legacy task's original ZIP.
    try:
        cached = db.package(name, version)
    except KeyError:
        return canonical
    if cached != canonical:
        require(inspect_zip(cached)["name"] == name)
        if archive(name, _files(cached), verify=False) != canonical:
            raise Conflict("immutable version")
    return cached


def pull(db, name, version, remote, expected=None):
    identity(name, version)
    validate_name(name)
    if not db.same_project():
        raise Conflict("hosting project changed")
    item = request(name, version=number(remote))
    require(item and item["name"] == name and item["version"] == remote)
    raw = _preserve(db, name, version, archive(name, item["files"]))
    return db.upload(name, version, raw, expected, remote=remote)


def publication(db, version, raw, kind, name=None, expected=None):
    if kind == "markdown":
        require(len(raw) <= 65536)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr(zipfile.ZipInfo("SKILL.md"), raw)
        raw = out.getvalue()
    else:
        require(kind == "zip")
    actual = inspect_zip(raw)["name"]
    require(name is None or name == actual)
    require(expected is None or digest(raw) == expected)
    # Normalize timestamps and compression to the same deterministic MCP package.
    canonical = archive(actual, _files(raw), verify=False)
    package = _preserve(db, actual, version, canonical)
    return publish(db, actual, version, package, digest(package))


def publish(db, name, version, raw, expected):
    identity(name, version)
    require(digest(raw) == expected)
    require(inspect_zip(raw)["name"] == name)
    files = _files(raw)
    canonical = archive(name, files, verify=False)
    if canonical != raw:
        require(_preserve(db, name, version, canonical) == raw, "noncanonical package")
    note = f"AgentPier v{version} sha256 {expected}"
    prior = db.hosted(name, version, expected)
    if prior:
        return pull(db, name, version, prior, expected)
    latest = request(name, label="latest")
    if latest and latest.get("commitMessage") == note:
        remote = latest["version"]
    else:
        # Reserve only immediately before POST. After ambiguous failures we never
        # re-POST. Reconcile via exact ID import if latest already moved.
        if not db.reserve(name, version, expected):
            raise Conflict("pending publication")
        try:
            item = request(body=dict(files=files, commitMessage=note))
        except Rejected:
            db.release_rejected(name, version, expected)
            raise
        require(item["name"] == name)
        remote = number(item["version"])
    return pull(db, name, version, remote, expected)
