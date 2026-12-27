"""Product Langfuse integration. No BuildFlow configuration or user-selected hosts."""

import base64
import json
import os
import secrets
import threading
import time
import uuid
from urllib.parse import urlencode

from . import hosting, runner, telemetry
from .experiments import (
    METRIC,
    MODEL,
    RULES,
    Evaluations,
    assess,
    event,
    fingerprint,
    iso,
    score,
    snapshot,
    target_of,
    valid_score,
)
from .skills import Conflict, require
from .store import encode, validate
from .transport import connection


def project():
    return os.environ["AGENTPIER_LF_PROJECT"]


class Cloud:
    def request(self, path, body=None, **params):
        require(
            path
            in {
                "v2/datasets",
                "dataset-items",
                "scores",
                "v3/scores",
                "experiment-items",
                "experiments",
            }
        )
        base = os.environ["AGENTPIER_LF_URL"].rstrip("/")
        auth = (
            (os.getenv("AGENTPIER_LF_PUBLIC") or project())
            + ":"
            + os.environ["AGENTPIER_LF_SECRET"]
        )
        conn, route = connection(base + "/api/public/" + path)
        try:
            conn.request(
                "POST" if body is not None else "GET",
                route + ("?" + urlencode(params) if params else ""),
                encode(body).encode() if body is not None else None,
                headers={
                    "Authorization": "Basic "
                    + base64.b64encode(auth.encode()).decode(),
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            if not 200 <= resp.status < 300:
                raise OSError("Langfuse HTTP " + str(resp.status))
            raw = resp.read(8000001)
            require(len(raw) <= 8000000)
            if path == "scores":
                require(resp.status != 207, "partial score rejection")
                if resp.status == 202:
                    # The server may return only a message for an accepted batch.
                    # The ledger remains pending until an independent GET verifies it.
                    return {"accepted": len(body), "rejected": 0}
            return json.loads(raw)
        finally:
            conn.close()

    def list(self, path, **params):
        out = []
        paged = path in ("v2/datasets", "dataset-items")
        seen = set()
        for page in range(1, 101):
            if paged:
                params["page"] = page
            result = self.request(path, limit=50, **params)
            meta = result["meta"]
            out.extend(result["data"])
            require(len(out) <= 5000)
            if paged:
                if page >= meta["totalPages"]:
                    return out
            else:
                cursor = meta.get("cursor")
                if not cursor:
                    return out
                require(cursor not in seen)
                seen.add(cursor)
                params["cursor"] = cursor
        raise ValueError("partial results")

    def write_score(self, evt):
        res = self.request("scores", [evt])
        require(res["accepted"] == 1 and res["rejected"] == 0)

    def datasets(self):
        return [dict(name=d["name"], id=d["id"]) for d in self.list("v2/datasets")]

    def read(self, name):
        rows = self.list("dataset-items", datasetName=name)
        return [r for r in rows if r["status"] == "ACTIVE" and r["datasetName"] == name]

    def publish(self, name, items):
        token = fingerprint([name, snapshot(items)])
        found = next((r for r in self.datasets() if r["name"] == name), None)
        if not found:
            found = self.request(
                "v2/datasets", dict(name=name, metadata=dict(agentpier=token))
            )
        existing = self.read(name)
        ids = [
            str(uuid.UUID(fingerprint([project(), token, i])[:32]))
            for i in range(len(items))
        ]
        require(all(r["id"] in ids and r["datasetId"] == found["id"] for r in existing))
        for i, item in enumerate(items):
            if any(r["id"] == ids[i] for r in existing):
                continue
            self.request(
                "dataset-items",
                dict(
                    datasetName=name,
                    id=ids[i],
                    input=item["input"],
                    expectedOutput=item.get("expectedOutput"),
                    metadata=dict(
                        critical=item.get("critical", False),
                        origin="agentpier",
                        snapshot=token,
                        index=i,
                    ),
                ),
            )
        return self.load(name, ids, items)

    def load(self, name, ids=None, expected=None):
        rows = self.read(name)
        if ids:
            require(len(ids) == len(rows) and set(ids) == {r["id"] for r in rows})
            rows.sort(key=lambda r: ids.index(r["id"]))
        else:
            rows.sort(key=lambda r: r["id"])
        items = [
            dict(
                input=r["input"],
                expectedOutput=r.get("expectedOutput"),
                critical=(r.get("metadata") or {}).get("critical", False),
            )
            for r in rows
        ]
        snapshot(items)
        if expected is not None:
            require(encode(expected) == encode(items))
        require(len({r["datasetId"] for r in rows}) == 1)
        return items, dict(
            id=rows[0]["datasetId"],
            refs=[
                dict(
                    id=r["id"],
                    version=r.get("version") or r["updatedAt"],
                    digest=fingerprint(
                        [
                            r["input"],
                            r.get("expectedOutput"),
                            r.get("metadata"),
                            r.get("updatedAt"),
                        ]
                    ),
                )
                for r in rows
            ],
        )

    def observe(self, manifest, row):
        i, j = row["index"], row["side"]
        ds = manifest["dataset"]
        ref = ds["cloud"]["refs"][i]
        item = ds["items"][i]
        attrs = {
            "langfuse.observation.type": "agent",
            "langfuse.observation.input": encode(item["input"]),
            "langfuse.observation.output": encode(row["output"]),
            "langfuse.observation.metadata.binding": row["binding"],
            "langfuse.experiment.id": row["experiment"],
            "langfuse.experiment.name": row["title"],
            "langfuse.experiment.dataset.id": ds["cloud"]["id"],
            "langfuse.experiment.item.id": ref["id"],
            "langfuse.experiment.item.version": ref["version"],
            "langfuse.experiment.item.root_observation_id": row["span"],
            "langfuse.experiment.item.expected_output": encode(item["expectedOutput"]),
            "langfuse.experiment.metadata.model": manifest["model"],
            "langfuse.experiment.metadata.skill": manifest["targets"][j]["name"],
            "langfuse.experiment.metadata.version": str(
                manifest["targets"][j]["remote"]
            ),
            "langfuse.experiment.metadata.manifest": fingerprint(manifest),
        }
        span = dict(
            traceId=row["trace"],
            spanId=row["span"],
            name="agentpier.evaluate",
            kind=1,
            startTimeUnixNano=str(int(row["start"] * 1e9)),
            endTimeUnixNano=str(int(row["end"] * 1e9)),
            status={"code": 1},
            attributes=[
                dict(key=k, value={"stringValue": v}) for k, v in attrs.items()
            ],
        )
        res = telemetry.post(
            os.environ["AGENTPIER_LF_URL"].rstrip("/") + "/api/public/otel/v1/traces",
            {
                "resourceSpans": [
                    {"scopeSpans": [{"scope": {"name": "agentpier"}, "spans": [span]}]}
                ]
            },
            {
                "Authorization": "Bearer " + os.environ["AGENTPIER_LF_SECRET"],
                "langfuse-project-id": project(),
                "x-langfuse-ingestion-version": "4",
            },
        )
        require(not int(res.get("partialSuccess", {}).get("rejectedSpans", 0)))


class Platform(Evaluations):
    def __init__(self, db):
        super().__init__(db)
        self.cloud = Cloud()
        self.lock = threading.RLock()
        self.busy = False
        self.warning = None

    def send(self, identity, value):
        require(identity["project"] == project() and value in (0, 1))
        evt = event(identity, value)
        evt["timestamp"] = iso(time.time())
        entry = dict(identity=identity, event=evt, verified=False, delivery="unknown")
        if self.put("score", evt["id"], entry, True):
            self._deliver(entry)
        return evt["id"]

    def _deliver(self, entry):
        event = entry["event"]
        self.cloud.write_score(event)
        self.put(
            "score", event["id"], dict(entry, delivery="accepted", retryable=False)
        )

    def refresh(self):
        saved = self.all("score")
        if not saved:
            return {}
        rows = self.cloud.list(
            "v3/scores",
            name=METRIC,
            fields="details,subject",
            fromTimestamp=iso(time.time() - 30 * 86400),
        )
        index = {}
        counts = {}
        for r in rows:
            counts[r["id"]] = counts.get(r["id"], 0) + 1
            binding = (r.get("metadata") or {}).get("binding")
            if isinstance(binding, str):
                index.setdefault(binding, []).append(r)
        for k, item in saved.items():
            hits = index.get(item["event"]["metadata"]["binding"], [])
            item["verified"] = (
                counts.get(k) == 1
                and len(hits) == 1
                and valid_score(hits[0], item["event"])
            )
            if item["verified"]:
                item["delivery"] = "accepted"
            item["retryable"] = bool(
                item.get("delivery") == "unknown"
                and not hits
                and not counts.get(k)
                and item["event"]["timestamp"] >= iso(time.time() - 30 * 86400)
            )
            item["time"] = hits[0]["timestamp"] if item["verified"] else None
            self.put("score", k, item)
        return saved

    def online(self, run):
        for b in self.match(run):
            ident = dict(
                project=project(),
                trace=run["id"],
                span=telemetry.root_id(run["id"]),
                target=b["target"],
                dataset=b["dataset"],
                rule=b["rule"],
                revision=b["revision"],
                item=b["index"],
                source="online",
                experiment=None,
            )
            if b["reason"] or run["observation"] != "sent":
                self.put(
                    "skip",
                    fingerprint(ident),
                    dict(ident, reason=b["reason"] or "trace", time=iso(run["ended"])),
                    True,
                )
            else:
                self.send(ident, b["value"])

    def scan(self):
        bindings = list(self.all("binding").values())
        if not bindings:
            return
        with self.db.tx(False) as cx:
            ids = [
                r[0]
                for r in cx.execute(
                    """SELECT id FROM runs WHERE ended>=? AND
                status IN ('succeeded','failed') AND observation!='pending' AND NOT EXISTS
                (SELECT 1 FROM evaluation WHERE kind='seen' AND k=runs.id) ORDER BY ended LIMIT 50""",
                    (min(b["at"] for b in bindings),),
                )
            ]
        for rid in ids:
            self.online(self.db.run(rid))
            self.put("seen", rid, True, True)
        if ids or any(not s["verified"] for s in self.all("score").values()):
            self.refresh()

    def worker(self):
        while True:
            try:
                with self.lock:
                    if not self.busy:
                        self.scan()
                self.warning = None
            except Exception:
                self.warning = "自动评分或回读未完成，请检查 Langfuse"
            time.sleep(15)

    def check_dataset(self, ds):
        require(ds["cloud"])
        _, remote = self.cloud.load(
            ds["name"], [r["id"] for r in ds["cloud"]["refs"]], ds["items"]
        )
        if remote != ds["cloud"]:
            raise Conflict("snapshot changed")

    def manifest(self, dsid, targets, rule):
        ds = self.get("dataset", dsid)
        require(ds and ds["cloud"] and rule in RULES)
        require(
            len(targets) == 2
            and targets[0]["name"] == targets[1]["name"]
            and targets[0]["remote"] != targets[1]["remote"]
        )
        for item in ds["items"]:
            validate(item["input"])
            require(item.get("expectedOutput") is not None)
        pins = [target_of(x) for x in targets]
        require(all(p in self.db.listing("skills") and p["remote"] for p in pins))
        return dict(
            dataset=ds,
            targets=pins,
            rule=rule,
            revision=rule + "-1",
            model=MODEL,
            endpoint=os.environ["AGENTPIER_PI_URL"],
            project=project(),
            destination=os.environ["AGENTPIER_LF_URL"],
            budget=len(ds["items"]) * 2,
            temperature=0,
            maxTokens=512,
            tools=False,
        )

    def verify_manifest(self, m, *, review=False):
        key = self.authorize(m)
        current = self.manifest(m["dataset"]["id"], m["targets"], m["rule"])
        if review:
            # Evidence stays bound to the originally authorized model. Only
            # read-only validation may use an older model identity.
            current["model"] = m["model"]
        if current != m:
            raise Conflict("changed manifest")
        self.check_dataset(m["dataset"])
        for t in m["targets"]:
            hosting.pull(self.db, t["name"], t["version"], t["remote"], t["sha256"])
        return key

    def execute(self, key):
        m = self.get("grant", key)
        require(m and self.verify_manifest(m) == key)
        ds = m["dataset"]
        for j, t in enumerate(m["targets"]):
            raw = self.db.package(t["name"], t["version"])
            for i, item in enumerate(ds["items"]):
                sid = f"{key}:{j}:{i}"
                record = self.get("slot", sid)
                if not record:
                    payload = runner.pi_payload(raw, t["sha256"], item["input"])
                    require(
                        not payload["files"]
                        and self.manifest(ds["id"], m["targets"], m["rule"]) == m
                    )
                    if not self.reserve(key, j, i):
                        continue
                    start = time.time()
                    result = runner.run_pi(dict(payload, single=True))
                    require(result["turns"] == 1 and result["reads"] == 0)
                    record = dict(
                        state="executed",
                        index=i,
                        side=j,
                        output=result["text"],
                        start=start,
                        end=time.time(),
                        trace=uuid.uuid4().hex,
                        span=secrets.token_hex(8),
                        experiment=fingerprint([key, j])[:32],
                        title=f"{t['name']} v{t['version']} · {key[:8]}",
                    )
                    record["binding"] = fingerprint([key, t, item, record])
                    self.put("slot", sid, record)
                if record["state"] == "unknown":
                    raise Conflict("execution unknown")
                if self.put("sent", sid, True, True):
                    self.cloud.observe(m, record)
                    self.put("observed", sid, True)
                elif not self.get("observed", sid):
                    rows = self.cloud.list(
                        "experiment-items",
                        experimentId=record["experiment"],
                        fromStartTime=iso(record["start"] - 60),
                        fields="core,dataset,io,metadata",
                    )
                    if not any(valid_observation(record, x, ds, i) for x in rows):
                        raise Conflict("observation not confirmed")
                    self.put("observed", sid, True)
                val = score(record["output"], item["expectedOutput"], m["rule"])
                if val is None:
                    continue
                ident = dict(
                    project=project(),
                    trace=record["trace"],
                    span=record["span"],
                    target=t,
                    dataset=ds["id"],
                    rule=m["rule"],
                    revision=m["revision"],
                    item=i,
                    source="experiment",
                    experiment=record["experiment"],
                    grant=key,
                    binding=record["binding"],
                )
                self.send(ident, val)
        self.refresh()
        self.verify(key)

    def verify(self, key, scores=None):
        m = self.get("grant", key)
        require(m and self.authorize(m) == key)
        ds = m["dataset"]
        slots = self.all("slot")
        scores = self.all("score") if scores is None else scores
        rows = []
        for j, t in enumerate(m["targets"]):
            eid = fingerprint([key, j])[:32]
            remote = self.cloud.list(
                "experiment-items",
                experimentId=eid,
                fromStartTime=iso(time.time() - 30 * 86400),
                fields="core,dataset,io,metadata,experimentMetadata",
            )
            for i, item in enumerate(ds["items"]):
                record = slots.get(f"{key}:{j}:{i}")
                if not record or record["state"] != "executed":
                    continue
                hits = [
                    r
                    for r in remote
                    if r["experimentItemId"] == ds["cloud"]["refs"][i]["id"]
                ]
                val = score(record["output"], item["expectedOutput"], m["rule"])
                identity = dict(
                    project=project(),
                    trace=record["trace"],
                    span=record["span"],
                    target=t,
                    dataset=ds["id"],
                    rule=m["rule"],
                    revision=m["revision"],
                    item=i,
                    source="experiment",
                    experiment=eid,
                    grant=key,
                    binding=record["binding"],
                )
                wanted = event(identity, val)
                saved = scores.get(wanted["id"], {})
                verified = bool(
                    saved.get("verified")
                    and saved["identity"] == identity
                    and saved["event"]["value"] == val
                    and val is not None
                    and len(hits) == 1
                    and len(remote) == len(ds["items"])
                    and valid_observation(record, hits[0], ds, i)
                    and all(
                        str((hits[0].get("experimentMetadata") or {}).get(k)) == v
                        for k, v in {
                            "manifest": key,
                            "model": m["model"],
                            "version": str(t["remote"]),
                            "skill": t["name"],
                        }.items()
                    )
                )
                rows.append(
                    dict(
                        record,
                        verified=verified,
                        value=val if verified else None,
                        time=saved.get("time"),
                    )
                )
        result = assess(rows, ds["items"], m["rule"])
        result.update(rows=rows, digest=fingerprint([key, rows]), checked=time.time())
        self.put("evidence", key, result)
        return result

    def job(self, key):
        try:
            self.execute(key)
            self.put("status", key, "completed")
        except Exception:
            self.put("status", key, "interrupted")
        finally:
            self.busy = False

    def state(self):
        scores = []
        for entry in self.all("score").values():
            evt = entry["event"]
            scores.append(
                dict(
                    entry["identity"],
                    verified=entry["verified"],
                    retryable=entry.get("retryable", False),
                    value=evt["value"] if entry["verified"] else None,
                    time=entry.get("time") or evt["timestamp"],
                    id=evt["id"],
                )
            )
        slots = self.all("slot")
        batches = []
        for key, m in self.all("grant").items():
            rows = [v for k, v in slots.items() if k.startswith(key + ":")]
            batches.append(
                dict(
                    id=key,
                    targets=m["targets"],
                    dataset=m["dataset"]["id"],
                    model=m["model"],
                    rule=m["rule"],
                    budget=m["budget"],
                    executable=m["model"] == MODEL,
                    progress=sum(r["state"] == "executed" for r in rows),
                    reserved=len(rows),
                    status=self.get("status", key),
                    report=self.get("evidence", key),
                    review=self.get("review", key),
                    decision=self.get("decision", key),
                )
            )
        return dict(
            lineage=self.all("lineage"),
            configured=bool(os.getenv("AGENTPIER_LF_PROJECT")),
            datasets=list(self.all("dataset").values()),
            bindings=list(self.all("binding").values()),
            scores=scores,
            skipped=list(self.all("skip").values())[-100:],
            batches=batches,
            busy=self.busy,
            warning=self.warning,
            pi=bool(os.getenv("AGENTPIER_PI_KEY"))
            and os.getenv("AGENTPIER_PI_MANUAL") == "1",
        )

    def review(self, key, data, reviewer):
        require(data["action"] == "submit" or reviewer)
        with self.lock:
            require(not self.busy)
            m = self.get("grant", key)
            require(m and self.verify_manifest(m, review=True) == key)
            report = self.verify(key, self.refresh())
            if not report["eligible"] or report["digest"] != data["digest"]:
                raise Conflict("evidence changed")
            review = dict(digest=report["digest"], time=iso(time.time()))
            if data["action"] == "submit":
                if not self.put("review", key, review, True):
                    raise Conflict("duplicate submission")
            else:
                pending = self.get("review", key)
                require(pending and review["digest"] == pending["digest"])
                require(
                    data["decision"] in ("approved", "rejected")
                    and 0 < len(data["reason"].strip()) <= 500
                )
                review.update(
                    reviewer=reviewer, decision=data["decision"], reason=data["reason"]
                )
                if not self.put("decision", key, review, True):
                    raise Conflict("duplicate decision")
        return review

    def action(self, data, reviewer=None):
        op = data["action"]
        if op == "datasets":
            return self.cloud.datasets()
        if op == "load":
            items, meta = self.cloud.load(data["name"])
            for existing in self.all("dataset").values():
                prior = existing.get("cloud")
                if (
                    prior
                    and prior["id"] == meta["id"]
                    and sorted(prior["refs"], key=lambda x: x["id"]) == meta["refs"]
                ):
                    return dict(id=existing["id"])
            return dict(id=self.save_dataset(data["name"], items, meta))
        if op == "curate":
            ids = data["scores"]
            require(
                isinstance(ids, list)
                and 0 < len(ids) <= 100
                and len(set(ids)) == len(ids)
            )
            with self.lock:
                self.refresh()
                scores = {r["id"]: r for r in self.state()["scores"]}
                selected = [scores[k] for k in ids]
                first = selected[0]
                require(
                    all(
                        r["verified"]
                        and r["source"] == "online"
                        and all(
                            r[k] == first[k] for k in ("dataset", "revision", "target")
                        )
                        for r in selected
                    )
                )
                ds = self.get("dataset", first["dataset"])
                rows = [
                    ds["items"][i] for i in dict.fromkeys(r["item"] for r in selected)
                ]
                key = self.action(
                    dict(
                        action="preview",
                        name=data["name"],
                        items=rows + data.get("items", []),
                    )
                )["id"]
                sources = [dict(score=r["id"], trace=r["trace"]) for r in selected]
                self.put("lineage", key, sources, True)
                require(
                    self.get("lineage", key) == sources, "choose a new dataset name"
                )
                return self.get("dataset", key)
        if op == "preview":
            if not os.getenv("AGENTPIER_LF_PROJECT"):
                raise Conflict("configure a Langfuse project before saving samples")
            rows = [
                dict(
                    input=r["input"],
                    expectedOutput=r.get("expectedOutput"),
                    critical=r.get("critical", False),
                )
                for r in data["items"]
            ]
            key = self.save_dataset(data["name"], rows)
            return self.get("dataset", key)
        if op == "publish":
            d = self.get("dataset", data["id"])
            require(d and not d["cloud"] and data["confirm"] is True)
            items, meta = self.cloud.publish(d["name"], d["items"])
            key = self.save_dataset(d["name"], items, meta)
            lineage = self.get("lineage", d["id"])
            if lineage:
                self.put("lineage", key, lineage, True)
            return dict(id=key)
        if op == "bind":
            t = target_of(data["target"])
            require(t in self.db.listing("skills"))
            tasks = [x["id"] for x in self.db.listing("tasks") if target_of(x) == t]
            require(
                not data["enabled"]
                or (tasks and sorted(tasks) == sorted(data["tasks"]))
            )
            return dict(
                id=self.bind(
                    t, data["dataset"], data["rule"], data["enabled"], tasks=tasks
                )
            )
        if op == "trial":
            return dict(value=score(data["output"], data["expected"], data["rule"]))
        key = data.get("id")
        if op == "resend":
            with self.lock:
                require(not reviewer and not self.busy)
                entry = self.refresh().get(key)
                if (
                    not entry
                    or not entry["retryable"]
                    or entry["identity"]["project"] != project()
                ):
                    raise Conflict("score delivery already recorded or unverifiable")
                self._deliver(entry)
                return dict(id=key)
        if op == "refresh":
            with self.lock:
                self.refresh()
                if key:
                    self.verify(key)
            return self.state()
        if op == "start":
            with self.lock:
                require(
                    not reviewer
                    and not self.busy
                    and self.get("grant", key)
                    and data["confirm"] is True
                )
                if self.get("grant", key)["model"] != MODEL:
                    raise Conflict("model changed, authorize a new experiment")
                if self.get("status", key) == "completed":
                    raise Conflict("already completed")
                self.busy = True
                self.put("status", key, "running")
                threading.Thread(target=self.job, args=(key,), daemon=True).start()
            return dict(id=key)
        if op in ("submit", "decide"):
            return self.review(key, data, reviewer)
        raise ValueError("unsupported action")


def valid_observation(record, row, ds, i):
    ref = ds["cloud"]["refs"][i]
    # OTLP JSON attributes can be returned as serialized strings. Decode
    # exactly one layer and only when the whole tuple uses that representation.
    values = [row.get(k) for k in ("input", "output", "expectedOutput")]
    if isinstance(values[0], str) and isinstance(ds["items"][i]["input"], dict):
        try:
            values = [json.loads(x) for x in values]
        except (TypeError, ValueError):
            return False
    expected = [
        ds["items"][i]["input"],
        record["output"],
        ds["items"][i]["expectedOutput"],
    ]
    return (
        row.get("id") == record["span"]
        and row.get("traceId") == record["trace"]
        and row.get("experimentId") == record["experiment"]
        and row.get("experimentDatasetId") == ds["cloud"]["id"]
        and row.get("experimentItemId") == ref["id"]
        and row.get("experimentItemVersion") == ref["version"]
        and encode(values) == encode(expected)
        and isinstance(row.get("metadata"), dict)
        and row["metadata"].get("binding") == record["binding"]
    )
