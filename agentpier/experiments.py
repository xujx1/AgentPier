"""Versioned evaluator bindings, execution ledger and release evidence."""

import datetime as dt
import json
import re
import time
import uuid

from .skills import Conflict, require
from .store import PI_MODEL, digest, encode

METRIC = "agentpier.match"
RULES = ("word", "text", "json")
MODEL = PI_MODEL


def fingerprint(obj):
    return digest(encode(obj).encode())


def iso(t):
    return (
        dt.datetime.fromtimestamp(t, dt.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def score(output, expected, rule="word"):
    require(rule in RULES)
    if expected is None or output is None:
        return None
    if rule == "json":
        try:
            value = json.loads(output) if isinstance(output, str) else output
            return int(encode(value) == encode(expected))
        except (ValueError, TypeError):
            return None
    if (
        not isinstance(output, str)
        or not isinstance(expected, str)
        or not expected.strip()
    ):
        return None
    if rule == "text":
        return int(
            " ".join(output.casefold().split()) == " ".join(expected.casefold().split())
        )
    return int(
        bool(
            re.search(
                r"(?<!\w)" + re.escape(expected.strip()) + r"(?!\w)",
                output,
                re.I | re.ASCII,
            )
        )
    )


def snapshot(samples):
    require(
        isinstance(samples, list)
        and 0 < len(samples) <= 100
        and len(encode(samples)) <= 400000
    )
    seen = set()
    for row in samples:
        require(
            isinstance(row, dict)
            and set(row) <= {"input", "expectedOutput", "critical"}
        )
        require(isinstance(row.get("critical", False), bool))
        require("input" in row and row["input"] is not None)
        k = encode(row["input"])
        require(k not in seen)
        seen.add(k)
    return fingerprint(samples)


def gate(a, b, critical=(0, 1), count=5):
    if (
        len(a) != count
        or len(b) != count
        or any(type(x) not in (float, int) or x not in (0, 1) for x in a + b)
    ):
        return dict(eligible=False, reasons=["执行或评分证据不完整"])
    reasons = []
    if sum(b) * 5 < count * 4:
        reasons.append("候选命中率低于 80%")
    if sum(b) < sum(a):
        reasons.append("低于基线")
    if any(b[i] < a[i] for i in critical):
        reasons.append("关键样本退化")
    return dict(
        eligible=not reasons,
        reasons=reasons,
        baseline=sum(a) / count,
        candidate=sum(b) / count,
    )


def assess(rows, items, rule):
    n = len(items)
    matrix = [[None] * n, [None] * n]
    traces = set()
    for row in rows:
        i, j = row["index"], row["side"]
        if (
            i not in range(n)
            or j not in (0, 1)
            or not row.get("verified")
            or row["trace"] in traces
            or matrix[j][i] is not None
            or row["value"]
            != score(row["output"], items[i].get("expectedOutput"), rule)
        ):
            return gate([], [])
        traces.add(row["trace"])
        matrix[j][i] = row["value"]
    return gate(*matrix, [i for i, x in enumerate(items) if x.get("critical")], n)


def summarize(rows, traces):
    valid = {}
    for r in rows:
        key = r.get("traceId")
        if (
            key in traces
            and r.get("name") == METRIC
            and r.get("source") == "API"
            and r.get("value") in (0, 1)
        ):
            valid[key] = r
    result = sorted(valid.values(), key=lambda r: r["timestamp"])
    return dict(
        count=len(result),
        mean=sum(r["value"] for r in result) / len(result) if result else None,
        latest=result[-1]["value"] if result else None,
        points=result,
    )


def event(identity, value):
    key = fingerprint(identity)
    metadata = dict(
        project=identity["project"],
        binding=key,
        skill=(
            identity["target"]["name"] if isinstance(identity["target"], dict) else ""
        ),
        dataset=identity["dataset"],
        rule=identity["rule"],
        revision=identity["revision"],
        origin=identity["source"],
    )
    return dict(
        id=str(uuid.UUID(key[:32])),
        name=METRIC,
        traceId=identity["trace"],
        observationId=identity["span"],
        source="API",
        dataType="NUMERIC",
        value=value,
        metadata=metadata,
    )


def valid_score(row, evt):
    try:
        stamp = dt.datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
        if not stamp.tzinfo or type(row["value"]) not in (int, float):
            return False
        if "timestamp" in evt and stamp != dt.datetime.fromisoformat(
            evt["timestamp"].replace("Z", "+00:00")
        ):
            return False
    except (TypeError, ValueError, KeyError, AttributeError):
        return False
    s = row.get("subject") or {}
    return (
        row.get("projectId") == evt["metadata"]["project"]
        and all(
            row.get(k) == evt[k]
            for k in ("id", "name", "source", "dataType", "value", "metadata")
        )
        and bool(row.get("timestamp"))
        and s.get("kind") == "observation"
        and s.get("id") == evt["observationId"]
        and s.get("traceId") == evt["traceId"]
    )


def target_of(row):
    return {k: row.get(k) for k in ("name", "version", "remote", "sha256")}


class Evaluations:
    def __init__(self, db):
        self.db = db
        with db.tx() as cx:
            cx.execute(
                """CREATE TABLE IF NOT EXISTS evaluation(
                kind TEXT, k TEXT, body TEXT, PRIMARY KEY(kind,k))"""
            )

    def put(self, kind, k, body, unique=False):
        with self.db.tx() as cx:
            if not self.db._scope(cx, bind=True):
                raise Conflict("wrong project")
            cmd = "INSERT OR IGNORE" if unique else "INSERT OR REPLACE"
            return bool(
                cx.execute(
                    cmd + " INTO evaluation VALUES(?,?,?)", (kind, k, encode(body))
                ).rowcount
            )

    def all(self, kind):
        with self.db.tx(False) as cx:
            if not self.db._scope(cx):
                raise Conflict("wrong project")
            return {
                r[0]: json.loads(r[1])
                for r in cx.execute(
                    "SELECT k,body FROM evaluation WHERE kind=? ORDER BY rowid", (kind,)
                )
            }

    def get(self, kind, k):
        with self.db.tx(False) as cx:
            if not self.db._scope(cx):
                raise Conflict("wrong project")
            row = cx.execute(
                "SELECT body FROM evaluation WHERE kind=? AND k=?", (kind, k)
            ).fetchone()
            return json.loads(row[0]) if row else None

    def reserve(self, grant, side, index):
        return self.put(
            "slot",
            f"{grant}:{side}:{index}",
            dict(state="unknown", at=time.time()),
            True,
        )

    def grant(self, manifest):
        key = fingerprint(manifest)
        self.put("grant", key, manifest, True)
        return key

    def authorize(self, manifest):
        key = fingerprint(manifest)
        if self.get("grant", key) != manifest:
            raise Conflict("no matching grant")
        return key

    def save_dataset(self, name, items, cloud=None):
        require(
            isinstance(name, str)
            and re.fullmatch(r"[\w .-]{1,80}", name)
            and name.strip()
        )
        key = fingerprint([name, snapshot(items), cloud])
        self.put(
            "dataset", key, dict(name=name, items=items, cloud=cloud, id=key), True
        )
        return key

    def bind(self, target, dataset, rule, enabled, now=None, tasks=None):
        require(
            rule in RULES and self.get("dataset", dataset) and type(enabled) is bool
        )
        require(target.get("remote") and target.get("sha256"))
        rev = uuid.uuid4().hex
        self.put(
            "binding",
            rev,
            dict(
                target=target_of(target),
                dataset=dataset,
                rule=rule,
                revision=rev,
                enabled=enabled,
                tasks=tasks,
                at=time.time() if now is None else now,
            ),
            True,
        )
        return rev

    def match(self, run):
        current = {}
        for b in self.all("binding").values():
            if b["at"] <= run["ended"] and b["target"] == target_of(run):
                current[b["dataset"]] = b
        out = []
        for b in current.values():
            if not b["enabled"] or (
                b.get("tasks") is not None
                and (
                    run.get("task") not in b["tasks"] or run.get("created", 0) < b["at"]
                )
            ):
                continue
            items = self.get("dataset", b["dataset"])["items"]
            keys = [
                i
                for i, r in enumerate(items)
                if encode(r["input"]) == encode(run["input"])
            ]
            text = run.get("result")
            if isinstance(text, dict) and "text" in text:
                text = text["text"]
            val = (
                score(text, items[keys[0]].get("expectedOutput"), b["rule"])
                if len(keys) == 1
                else None
            )
            reason = (
                "failed"
                if run["status"] != "succeeded"
                else (
                    "unmatched"
                    if not keys
                    else (
                        "ambiguous"
                        if len(keys) > 1
                        else "unscored" if val is None else None
                    )
                )
            )
            out.append(
                dict(
                    b,
                    index=keys[0] if keys else None,
                    value=None if reason else val,
                    reason=reason,
                )
            )
        return out
