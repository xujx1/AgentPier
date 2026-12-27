"""Immutable ZIPs. Archive contents are read in memory and never executed."""

import hashlib
import http.client
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from .transport import exchange, registry_headers

MAX = 4 * 1024 * 1024
NAME = r"[a-z0-9][a-z0-9-]{0,63}"
VERSION = r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}"


class Conflict(ValueError):
    pass


def require(condition, message="invalid request"):
    if not condition:
        raise ValueError(message)


def match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def identity(name, version):
    require(match(NAME, name) and match(VERSION, version), "invalid name or version")
    return f"/skills/{name}/{version}"


def pack(folder):
    root = Path(folder)
    require(root.is_dir() and not root.is_symlink())
    out = io.BytesIO()
    total = 0
    with zipfile.ZipFile(out, "w") as z:
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root)
            if any(
                x.startswith(".") or x in {"__pycache__", "node_modules"}
                for x in rel.parts
            ):
                continue
            require(not path.is_symlink(), "symlink refused")
            if path.is_dir():
                continue
            require(
                path.is_file() and path.suffix.lower() not in {".pem", ".key", ".env"}
            )
            total += path.stat().st_size
            require(total <= MAX)
            z.writestr(zipfile.ZipInfo(rel.as_posix()), path.read_bytes())
    inspect_zip(out.getvalue())
    return out.getvalue()


def inspect_zip(data):
    require(0 < len(data) <= MAX)
    files, seen = {}, set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            require(
                len(z.infolist()) <= 256
                and sum(i.file_size for i in z.infolist()) <= MAX
            )
            for i in z.infolist():
                path = i.filename.rstrip("/")
                require(path and len(path) <= 240 and path.casefold() not in seen)
                require(
                    i.orig_filename == i.filename
                    and "\\" not in path
                    and ":" not in path
                )
                require(all(p not in {"", ".", ".."} for p in path.split("/")))
                require(
                    not stat.S_ISLNK(i.external_attr >> 16) and not (i.flag_bits & 1)
                )
                require(i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
                seen.add(path.casefold())
                if not i.is_dir():
                    files[path] = z.read(i)
        entries = [p for p in files if p.split("/")[-1] == "SKILL.md"]
        require(len(entries) == 1, "expected one SKILL.md")
        entry = entries[0]
        prefix = entry[:-8]
        require(all(p.startswith(prefix) for p in files))
        doc = files[entry].decode().replace("\r\n", "\n")
        require(len(doc) <= 65536 and doc.startswith("---\n"))
        meta, sep, body = doc[4:].partition("\n---\n")
        names = re.findall(r"^name:[ \t]*([a-z0-9-]+)[ \t]*$", meta, re.MULTILINE)
        require(
            len(re.findall(r"^name\s*:", meta, re.MULTILINE)) == 1, "duplicate name"
        )
        require(
            sep and body.strip() and len(names) == 1 and match(NAME, names[0]),
            "bad Skill header",
        )
        fields = None
        if prefix + "agentpier.json" in files:
            cfg = json.loads(files[prefix + "agentpier.json"])
            require(isinstance(cfg, dict))
            fields = cfg.get("fields")
            require(
                isinstance(fields, list)
                and 1 <= len(fields) <= 4
                and all(x in ("host", "path", "scheme", "port") for x in fields)
            )
        return dict(name=names[0], instructions=body.strip(), fields=fields)
    except (
        zlib.error,
        zipfile.BadZipFile,
        RuntimeError,
        EOFError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError("invalid ZIP") from exc


def github(url, commit):
    require(
        match(r"https://github\.com/[\w.-]+/[\w.-]+", url)
        and match("[0-9a-f]{40}", commit)
    )
    return "https://codeload.github.com" + urlsplit(url).path + "/zip/" + commit


def https(url):
    require(isinstance(url, str) and url.isascii() and not re.search(r"[\s\\]", url))
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.hostname
        and u.port in (None, 443)
        and u.username is None
        and not u.fragment
        and "%" not in u.hostname
    )
    return u


def fetch_public(url, token):
    u = https(url)
    addresses = [
        i[4][0] for i in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    ]
    for addr in addresses:
        ip = ipaddress.ip_address(addr)
        require(ip.is_global and not ip.is_multicast and not ip.is_reserved)
        if ip.version == 6:
            require(
                ip in ipaddress.ip_network("2000::/3")
                and not ip.sixtofour
                and not ip.teredo
            )
    require(addresses)
    last = None
    for address in dict.fromkeys(addresses):
        conn = http.client.HTTPSConnection(
            u.hostname, timeout=12, context=ssl.create_default_context()
        )
        # Use only a previously checked numeric address. Preserve TLS SNI and validation.
        conn._create_connection = lambda *args, ip=address, **kw: (
            socket.create_connection((ip, 443), 6)
        )
        try:
            headers = registry_headers(url, token) if token else {}
            conn.request(
                "GET",
                (u.path or "/") + ("?" + u.query if u.query else ""),
                headers=headers,
            )
            response = conn.getresponse()
            require(response.status == 200, "source did not return package")
            data = response.read(MAX + 1)
            require(0 < len(data) <= MAX)
            return data
        except ssl.SSLCertVerificationError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            last = exc
        finally:
            conn.close()
    raise last


def download(url, hosts, token=None):
    u = https(url)
    require(u.hostname in hosts, "source not allowed")
    return fetch_public(url, token)


def registry(name, version):
    base = os.getenv("AGENTPIER_REGISTRY", "").rstrip("/")
    require(base)
    return base + identity(name, version)


def imported(spec):
    name, version = spec["name"], spec["version"]
    identity(name, version)
    require(match("[0-9a-f]{64}", spec.get("sha256")), "expected digest required")
    source = spec["source"]
    if source == "registry":
        url = registry(name, version)
        token = os.getenv("AGENTPIER_REGISTRY_READ")
        require(token, "registry read key missing")
        require(spec.get("format", "zip") == "zip")
        if url.startswith("http://") or os.getenv("AGENTPIER_SITES_PROXY"):
            status, data = exchange("GET", url, token)
            require(status == 200)
        else:
            data = download(url, {https(url).hostname}, token)
    elif source == "github":
        archive = github(spec["url"], spec["commit"])
        if spec.get("format") == "markdown":
            path = spec["path"]
            require(match(r"(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*SKILL\.md", path))
            repo = urlsplit(spec["url"]).path
            require(all(p not in (".", "..") for p in repo.split("/")))
            data = download(
                "https://raw.githubusercontent.com"
                + repo
                + "/"
                + spec["commit"]
                + "/"
                + path,
                {"raw.githubusercontent.com"},
            )
        else:
            data = download(archive, {"codeload.github.com"})
    else:
        require(source == "url")
        data = download(
            spec["url"], set(os.getenv("AGENTPIER_IMPORT_HOSTS", "").split(","))
        )
    require(hashlib.sha256(data).hexdigest() == spec["sha256"], "digest mismatch")
    if spec.get("format") == "markdown":
        require(len(data) <= 65536)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(zipfile.ZipInfo("SKILL.md"), data)
        data = buf.getvalue()
        require(inspect_zip(data)["name"] == name)
    else:
        require(spec.get("format", "zip") == "zip")
    return data


def catalog():
    token = os.environ["AGENTPIER_REGISTRY_READ"]
    status, body = exchange(
        "GET", os.environ["AGENTPIER_REGISTRY"].rstrip("/") + "/skills", token
    )
    require(status == 200)
    return json.loads(body)


def send_package(url, data, token):
    status, body = exchange("PUT", url, token, data)
    if status == 409:
        raise Conflict("version already exists")
    require(status in (200, 201), "registry rejected package")
    require(json.loads(body)["sha256"] == hashlib.sha256(data).hexdigest())


def publish(data, version):
    name = inspect_zip(data)["name"]
    token = os.getenv("AGENTPIER_REGISTRY_WRITE")
    require(token, "registry write key missing")
    send_package(registry(name, version), data, token)
    return {
        "name": name,
        "version": version,
        "sha256": hashlib.sha256(data).hexdigest(),
    }
