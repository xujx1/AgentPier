"""Server-selected endpoints. Never use this transport for user-supplied download URLs."""

import http.client
import ipaddress
import os
import re
from urllib.parse import urlsplit


def local_proxy(value):
    address, sep, port = value.partition(":")
    ip = ipaddress.IPv4Address(address)
    local = any(
        ip in ipaddress.ip_network(network)
        for network in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    )
    if not (
        local and sep and re.fullmatch("[0-9]{1,5}", port) and 0 < int(port) < 65536
    ):
        raise ValueError("expected private IPv4 proxy")
    return address, int(port)


def site_route(url):
    base = os.getenv("AGENTPIER_REGISTRY", "").rstrip("/")
    return (
        base.startswith("https://")
        and (url == base + "/skills" or url.startswith(base + "/skills/"))
        and urlsplit(url).netloc == urlsplit(base).netloc
    )


def connection(url):
    if not isinstance(url, str) or not url.isascii() or re.search(r"[\s\\]", url):
        raise ValueError("invalid endpoint")
    u = urlsplit(url)
    if u.username is not None or not u.hostname or u.query or u.fragment:
        raise ValueError("invalid endpoint")
    if u.scheme == "https" and u.port in (None, 443):
        proxy = None
        if site_route(url):
            proxy = os.getenv("AGENTPIER_SITES_PROXY")
        elif url in {
            os.getenv("AGENTPIER_LF_URL", "").rstrip("/") + suffix
            for suffix in (
                "/api/public/otel/v1/traces",
                "/api/public/v2/observations",
                "/api/public/v2/datasets",
                "/api/public/dataset-items",
                "/api/public/scores",
                "/api/public/v3/scores",
                "/api/public/experiments",
                "/api/public/experiment-items",
            )
        } or re.fullmatch(
            re.escape(os.getenv("AGENTPIER_LF_URL", "").rstrip("/"))
            + r"/api/public/skills(?:/[a-z0-9][a-z0-9-]{0,63})?",
            url,
        ):
            proxy = os.getenv("AGENTPIER_LF_PROXY")
        if proxy:
            client = http.client.HTTPSConnection(*local_proxy(proxy), timeout=25)
            client.set_tunnel(u.hostname, 443)
            return client, u.path
        return http.client.HTTPSConnection(u.hostname, timeout=18), u.path or "/"
    if (
        u.scheme == "http"
        and re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", u.netloc)
        and u.port
    ):
        return (
            http.client.HTTPConnection("127.0.0.1", u.port, timeout=48),
            u.path or "/",
        )
    raise ValueError("use HTTPS or explicit loopback")


def registry_headers(url, key):
    headers = {"Authorization": "Bearer " + key}
    site = os.getenv("AGENTPIER_SITES_TOKEN")
    if site and site_route(url):
        headers["OAI-Sites-Authorization"] = "Bearer " + site
    return headers


def exchange(method, url, key, body=None, limit=4194304):
    conn, path = connection(url)
    try:
        conn.request(
            method,
            path,
            body,
            headers={**registry_headers(url, key), "Content-Type": "application/zip"},
        )
        res = conn.getresponse()
        data = res.read(limit + 1)
        if len(data) > limit:
            raise ValueError("response too large")
        return res.status, data
    finally:
        conn.close()
