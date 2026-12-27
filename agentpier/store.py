"""Single-workspace durable queue. All state transitions run under a SQLite write lock."""

import base64
import hashlib
import ipaddress
import json
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit

from .skills import NAME, Conflict, identity, inspect_zip, match, require

PI_MODEL = "qwen4-35b-a3b"
PI_ERRORS = (
    "pi_session",
    "pi_network",
    "pi_stream",
    "pi_request",
    "pi_auth",
    "pi_forbidden",
    "pi_model",
    "pi_limit",
    "pi_provider",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))


def validate(data):
    require(isinstance(data, dict) and len(encode(data)) <= 65536)
    url = data.get("url")
    require(
        isinstance(url, str)
        and 0 < len(url) <= 4096
        and "\\" not in url
        and not any(c.isspace() or ord(c) < 32 for c in url)
    )
    u = urlsplit(url)
    require(
        u.scheme in ("http", "https")
        and u.hostname
        and u.username is None
        and u.port != 0,
        "expected HTTP(S) target",
    )

    require(not u.netloc.endswith(":") and "%" not in u.hostname)
    if u.netloc.startswith("["):
        require(match(r"\[[a-fA-F0-9:.]+\](?::[0-9]+)?", u.netloc))
        ipaddress.IPv6Address(u.hostname)
    else:
        host = u.hostname.encode("idna").decode("ascii").rstrip(".")
        require(
            len(host) <= 253
            and all(
                match(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
                for part in host.split(".")
            )
        )


def clock(now):
    return time.time() if now is None else now


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    if not row:
        raise KeyError("not found")
    return dict(row)


class Store:
    def __init__(self, path, temporal=False):
        self.path = path
        self.temporal = temporal
        with self.tx() as db:
            db.executescript(
                """
            CREATE TABLE IF NOT EXISTS packages(
                name TEXT, version TEXT, sha256 TEXT, data BLOB, config TEXT,
                PRIMARY KEY(name,version));
            CREATE TABLE IF NOT EXISTS hosting_scope(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), fingerprint TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS hosting(
                name TEXT, version TEXT, sha256 TEXT, remote INTEGER,
                PRIMARY KEY(name,version), UNIQUE(name,remote));
            CREATE TABLE IF NOT EXISTS task_pins(task TEXT PRIMARY KEY, remote INTEGER);
            CREATE TABLE IF NOT EXISTS task_titles(id TEXT PRIMARY KEY, title TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tasks(
                id TEXT PRIMARY KEY, name TEXT, version TEXT, sha256 TEXT, runner TEXT,
                defaults TEXT, interval INTEGER, due REAL, max_attempts INTEGER, token_hash TEXT);
            CREATE TABLE IF NOT EXISTS runs(
                id TEXT PRIMARY KEY, task TEXT, source TEXT, input TEXT, request_key TEXT,
                parent TEXT, status TEXT, attempt INTEGER DEFAULT 0, available REAL,
                lease TEXT, expires REAL, created REAL, started REAL, ended REAL,
                result TEXT, observation TEXT DEFAULT 'pending', UNIQUE(task,request_key));
            CREATE TABLE IF NOT EXISTS attempts(
                run TEXT, attempt INTEGER, status TEXT, started REAL, ended REAL,
                error TEXT, PRIMARY KEY(run,attempt));
            CREATE INDEX IF NOT EXISTS ready ON runs(status,available);
            CREATE INDEX IF NOT EXISTS scheduled ON tasks(due);
            CREATE INDEX IF NOT EXISTS task_history ON runs(task,created DESC);
            CREATE TABLE IF NOT EXISTS nodes(name TEXT PRIMARY KEY, seen REAL);
            """
            )
            # Freeze the source on each run before attaching any legacy task.
            # Seed once, including NULL for historical local-only executions.
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_pins'"
            ).fetchone():
                db.execute(
                    "CREATE TABLE run_pins(run TEXT PRIMARY KEY, remote INTEGER)"
                )
                db.execute(
                    """INSERT INTO run_pins SELECT r.id,p.remote FROM runs r
                            LEFT JOIN task_pins p ON p.task=r.task"""
                )
            db.execute("""CREATE TABLE IF NOT EXISTS pi_tasks(
                task TEXT PRIMARY KEY, dataset TEXT NOT NULL, endpoint TEXT NOT NULL,
                remaining INTEGER NOT NULL)""")
            if "error" not in {r[1] for r in db.execute("PRAGMA table_info(attempts)")}:
                db.execute("ALTER TABLE attempts ADD COLUMN error TEXT")

    @contextmanager
    def tx(self, write=True):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _mapping(db, name, version, sha):
        rows = db.execute(
            """SELECT sha256,remote FROM hosting WHERE name=? AND version=?
               UNION ALL SELECT sha256,NULL FROM packages WHERE name=? AND version=?""",
            (name, version, name, version),
        ).fetchall()
        if any(row["sha256"] != sha for row in rows):
            raise Conflict("immutable version")
        return next((r["remote"] for r in rows if r["remote"]), None)

    @staticmethod
    def _scope(db, bind=False):
        # A runtime volume belongs to a single hosting destination. The secret
        # key can rotate without changing the identity of the project.
        destination = [
            os.getenv("AGENTPIER_LF_" + k, "") for k in ("URL", "PROJECT", "PUBLIC")
        ]
        fingerprint = digest(json.dumps(destination).encode())
        row = db.execute("SELECT fingerprint FROM hosting_scope").fetchone()
        if row:
            return row[0] == fingerprint
        if db.execute("SELECT 1 FROM hosting LIMIT 1").fetchone():
            return False
        # Legacy rejection could leave evaluation history with no project.
        # Never automatically adopt that history under a different project.
        if (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='evaluation'"
            ).fetchone()
            and db.execute("SELECT 1 FROM evaluation LIMIT 1").fetchone()
        ):
            return False
        if bind:
            db.execute("INSERT INTO hosting_scope VALUES(1,?)", (fingerprint,))
        return True

    def same_project(self):
        with self.tx(False) as db:
            return self._scope(db)

    def release_rejected(self, name, version, sha):
        with self.tx() as db:
            db.execute(
                "DELETE FROM hosting WHERE name=? AND version=? AND sha256=? AND remote IS NULL",
                (name, version, sha),
            )
            # A rejected reservation does not release workspace ownership.

    def hosted(self, name, version, sha):
        with self.tx(False) as db:
            if not self._scope(db):
                raise Conflict("hosting project changed")
            return self._mapping(db, name, version, sha)

    def reserve(self, name, version, sha):
        with self.tx() as db:
            if not self._scope(db, bind=True):
                raise Conflict("hosting project changed")
            self._mapping(db, name, version, sha)
            return (
                db.execute(
                    "INSERT OR IGNORE INTO hosting VALUES(?,?,?,NULL)",
                    (name, version, sha),
                ).rowcount
                == 1
            )

    def upload(self, name, version, data, expected=None, *, remote=None):
        identity(name, version)
        sha = digest(data)
        require(expected is None or expected == sha, "digest mismatch")
        cfg = inspect_zip(data)
        require(cfg["name"] == name, "Skill name mismatch")
        with self.tx() as db:
            pinned = self._mapping(db, name, version, sha)
            if remote is not None:
                if not self._scope(db, bind=True):
                    raise Conflict("hosting project changed")
                require(type(remote) is int and remote > 0)
                if pinned and pinned != remote:
                    raise Conflict("immutable remote version")
                try:
                    db.execute(
                        """INSERT INTO hosting VALUES(?,?,?,?) ON CONFLICT(name,version)
                        DO UPDATE SET remote=excluded.remote""",
                        (name, version, sha, remote),
                    )
                except sqlite3.IntegrityError as exc:
                    raise Conflict("remote version already bound") from exc
            db.execute(
                "INSERT OR IGNORE INTO packages VALUES(?,?,?,?,?)",
                (name, version, sha, data, encode(cfg)),
            )
            old = one(
                db,
                "SELECT sha256 FROM packages WHERE name=? AND version=?",
                name,
                version,
            )
            if old["sha256"] != sha:
                raise Conflict("immutable version")
        entry = dict(name=name, version=version, sha256=sha)
        if remote:
            entry["remote"] = remote
        return entry

    def package(self, name, version):
        with self.tx(False) as db:
            return one(
                db,
                "SELECT data FROM packages WHERE name=? AND version=?",
                name,
                version,
            )["data"]

    def listing(self, kind):
        sql = {
            "skills": "SELECT name,version,sha256,remote FROM packages LEFT JOIN hosting USING(name,version,sha256)",
            "tasks": """SELECT id,name,version,sha256,runner,interval,due,max_attempts,remote,title,
                (SELECT status FROM runs WHERE runs.task=tasks.id ORDER BY created DESC LIMIT 1) last_status
                FROM tasks LEFT JOIN task_titles USING(id) LEFT JOIN task_pins ON task=id""",
            "runners": "SELECT * FROM nodes",
        }[kind]
        with self.tx(False) as db:
            rows = [dict(r) for r in db.execute(sql)]
            for row in rows:
                if kind == "tasks":
                    pi = db.execute(
                        "SELECT dataset,remaining,endpoint FROM pi_tasks WHERE task=?",
                        (row["id"],),
                    ).fetchone()
                    if pi:
                        row["pi"] = dict(
                            dataset=pi["dataset"],
                            remaining=pi["remaining"],
                            model=PI_MODEL
                            if pi["endpoint"] == self._pi_binding()
                            else None,
                        )
                if row.get("last_status") is None:
                    row.pop("last_status", None)
                if row.get("title") is None:
                    row.pop("title", None)
                if row.get("remote") is None:
                    row.pop("remote", None)
            return rows

    @staticmethod
    def _pi_binding():
        return digest(encode([os.getenv("AGENTPIER_PI_URL"), PI_MODEL]).encode())

    @staticmethod
    def _pi_endpoint():
        endpoint = os.getenv("AGENTPIER_PI_URL")
        require(endpoint and os.getenv("AGENTPIER_PI_KEY"), "Pi unavailable")
        return Store._pi_binding()

    def _pi_check(self, db, task, data=None):
        pi = db.execute("SELECT * FROM pi_tasks WHERE task=?", (task,)).fetchone()
        if pi:
            require(pi["remaining"] > 0, "Pi budget exhausted")
            require(
                self._scope(db) and pi["endpoint"] == self._pi_endpoint(),
                "Pi destination changed",
            )
            if data is not None:
                ds = one(
                    db,
                    "SELECT body FROM evaluation WHERE kind='dataset' AND k=?",
                    pi["dataset"],
                )
                require(
                    "agentpier_pi" not in data
                    and any(
                        encode(data) == encode(item["input"])
                        for item in json.loads(ds["body"])["items"]
                    ),
                    "input outside Pi grant",
                )
        return pi

    def deploy(self, spec, now=None, *, require_hosted=False):
        name, version = spec["name"], spec["version"]
        identity(name, version)
        interval, attempts = spec.get("interval", 0), spec.get("max_attempts", 3)
        runner, defaults = spec.get("runner", "local"), spec.get("defaults", {})
        require(
            match(NAME, runner) and type(interval) is int and 0 <= interval <= 31536000
        )
        require(
            type(attempts) is int and 1 <= attempts <= 5 and isinstance(defaults, dict)
        )
        require("agentpier_pi" not in defaults and len(encode(defaults)) <= 65536)
        if interval or "url" in defaults:
            validate(defaults)
        task, token = uuid.uuid4().hex, secrets.token_urlsafe(32)
        with self.tx() as db:
            sha = one(
                db,
                "SELECT sha256 FROM packages WHERE name=? AND version=?",
                name,
                version,
            )["sha256"]
            require(spec.get("sha256", sha) == sha, "digest mismatch")
            if require_hosted and (
                not self._scope(db) or not self._mapping(db, name, version, sha)
            ):
                raise Conflict("verified hosting required")
            if "remote" in spec:
                remote = spec["remote"]
                require(remote is None or type(remote) is int and remote > 0)
                if remote != self._mapping(db, name, version, sha):
                    raise Conflict("hosting selection changed")
            db.execute(
                "INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    task,
                    name,
                    version,
                    sha,
                    runner,
                    encode(defaults),
                    interval,
                    clock(now) + interval if interval else None,
                    attempts,
                    digest(token.encode()),
                ),
            )
            if "pi" in spec:
                from .runner import pi_payload

                pi = spec["pi"]
                require(
                    isinstance(pi, dict)
                    and pi.get("confirm") is True
                    and runner == "local"
                    and attempts == 1
                )
                require(type(pi.get("limit")) is int and 1 <= pi["limit"] <= 100)
                require(
                    spec.get("remote") and self._scope(db) and spec.get("sha256") == sha
                )
                pkg = one(
                    db,
                    "SELECT data,config FROM packages WHERE name=? AND version=?",
                    name,
                    version,
                )
                require(
                    not json.loads(pkg["config"])["fields"]
                    and not pi_payload(pkg["data"], sha, {})["files"]
                )
                validate(defaults)
                db.execute(
                    "INSERT INTO pi_tasks VALUES(?,?,?,?)",
                    (task, pi["dataset"], self._pi_endpoint(), pi["limit"]),
                )
                self._pi_check(db, task, defaults)
            self._save_title(db, task, spec)
            db.execute(
                """INSERT INTO task_pins SELECT ?,remote FROM hosting
                WHERE name=? AND version=? AND sha256=? AND remote IS NOT NULL""",
                (task, name, version, sha),
            )
        return dict(id=task, path=f"/tasks/{task}/run", token=token, sha256=sha)

    def bind_hosted_tasks(self):
        """Associate verified snapshots without rewriting tasks or previous runs."""
        with self.tx() as db:
            if (
                not self._scope(db)
                or db.execute(
                    """
                SELECT 1 FROM packages LEFT JOIN hosting USING(name,version,sha256)
                WHERE remote IS NULL LIMIT 1"""
                ).fetchone()
            ):
                raise Conflict("unverified packages")
            if db.execute(
                """SELECT 1 FROM tasks t LEFT JOIN hosting h USING(name,version,sha256)
                    LEFT JOIN task_pins p ON p.task=t.id
                    WHERE h.remote IS NULL OR (p.task IS NOT NULL AND p.remote IS NOT h.remote)
                    LIMIT 1"""
            ).fetchone():
                raise Conflict("task pin mismatch")
            return db.execute(
                """INSERT OR IGNORE INTO task_pins
                SELECT t.id,h.remote FROM tasks t JOIN hosting h USING(name,version,sha256)"""
            ).rowcount

    def authorized(self, task, token):
        with self.tx(False) as db:
            row = db.execute(
                "SELECT token_hash FROM tasks WHERE id=?", (task,)
            ).fetchone()
            return bool(row and secrets.compare_digest(row[0], digest(token.encode())))

    def task_settings(self):
        with self.tx(False) as db:
            return {
                r["id"]: json.loads(r["defaults"])
                for r in db.execute("SELECT id,defaults FROM tasks")
            }

    def settings(self, task, spec):
        interval, attempts, defaults, runner = (
            spec[k] for k in ("interval", "max_attempts", "defaults", "runner")
        )
        require(
            type(interval) is int
            and 0 <= interval <= 31536000
            and type(attempts) is int
            and 1 <= attempts <= 5
            and match(NAME, runner)
        )
        require(isinstance(defaults, dict) and "agentpier_pi" not in defaults)
        with self.tx() as db:
            old = one(
                db,
                "SELECT interval,due,runner,defaults,max_attempts FROM tasks WHERE id=?",
                task,
            )
            require(
                old["runner"] == runner, "create a separate task for a different runner"
            )
            if attempts != old["max_attempts"]:
                require(
                    not db.execute(
                        "SELECT 1 FROM runs WHERE task=? AND status NOT IN ('failed','succeeded') LIMIT 1",
                        (task,),
                    ).fetchone(),
                    "wait until idle",
                )
            defaults = {**json.loads(old["defaults"]), **defaults}
            if interval or "url" in defaults:
                validate(defaults)
            require(len(encode(defaults)) <= 65536)
            require("pi" not in spec)
            if self._pi_check(db, task, defaults):
                require(attempts == 1)
            due = old["due"]
            if old["interval"] != interval:
                paused = old["interval"] and old["due"] is None
                due = clock(None) + interval if interval and not paused else None
            self._save_title(db, task, spec)
            db.execute(
                "UPDATE tasks SET interval=?,due=?,defaults=?,runner=?,max_attempts=? WHERE id=?",
                (interval, due, encode(defaults), runner, attempts, task),
            )

    def resume(self, task):
        with self.tx() as db:
            self._pi_check(db, task)
            require(
                db.execute(
                    "UPDATE tasks SET due=COALESCE(due,?+interval) WHERE id=? AND interval>0",
                    (clock(None), task),
                ).rowcount
            )

    def pause(self, task):
        with self.tx() as db:
            require(
                db.execute("UPDATE tasks SET due=NULL WHERE id=?", (task,)).rowcount
            )

    def _enqueue(self, db, task, data, now, source, key=None, parent=None):
        validate(data)
        if "agentpier_pi" in data:
            require(
                source == "manual"
                and data["agentpier_pi"] == PI_MODEL
                and not parent
                and os.getenv("AGENTPIER_PI_MANUAL") == "1"
            )
            require(
                one(db, "SELECT runner FROM tasks WHERE id=?", task)["runner"]
                == "local"
            )
        body = encode(data)
        if key is not None:
            require(match(r"[a-zA-Z0-9._:-]{1,128}", key))
            if parent:
                key = f"retry/{parent}/{key}"
            old = db.execute(
                "SELECT id,input FROM runs WHERE task=? AND request_key=?", (task, key)
            ).fetchone()
            if old:
                if old["input"] != body:
                    raise Conflict("idempotency conflict")
                return old["id"]
        if self._pi_check(db, task, data):
            db.execute(
                "UPDATE pi_tasks SET remaining=remaining-1 WHERE task=?", (task,)
            )
            db.execute(
                "UPDATE tasks SET due=NULL WHERE id=? AND (SELECT remaining FROM pi_tasks WHERE task=?)=0",
                (task, task),
            )
        rid = uuid.uuid4().hex
        db.execute(
            """INSERT INTO runs(id,task,input,created,available,request_key,parent,status,source)
                     VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                rid,
                task,
                body,
                now,
                now,
                key,
                parent,
                "dispatch" if self.temporal else "queued",
                source,
            ),
        )
        db.execute(
            "INSERT INTO run_pins VALUES(?,(SELECT remote FROM task_pins WHERE task=?))",
            (rid, task),
        )
        return rid

    def trigger(self, task, data, key=None, now=None, *, source="http"):
        require(source in ("http", "manual"))
        with self.tx() as db:
            defaults = one(db, "SELECT defaults FROM tasks WHERE id=?", task)[
                "defaults"
            ]
            require("agentpier_pi" not in json.loads(defaults))
            return self._enqueue(
                db, task, {**json.loads(defaults), **data}, clock(now), source, key
            )

    def retry(self, rid, key=None):
        with self.tx() as db:
            row = one(db, "SELECT * FROM runs WHERE id=?", rid)
            require(row["status"] == "failed", "only failed runs can be retried")
            return self._enqueue(
                db,
                row["task"],
                json.loads(row["input"]),
                time.time(),
                "retry",
                key=key,
                parent=rid,
            )

    def tick(self, now=None):
        now = clock(now)
        with self.tx() as db:
            for row in db.execute(
                "SELECT * FROM tasks WHERE due<=? LIMIT 100", (now,)
            ).fetchall():
                defaults = json.loads(row["defaults"])
                defaults.pop("agentpier_pi", None)
                try:
                    self._enqueue(db, row["id"], defaults, now, "timer")
                except ValueError:
                    db.execute("UPDATE tasks SET due=NULL WHERE id=?", (row["id"],))
                    continue
                db.execute(
                    "UPDATE tasks SET due=? WHERE id=? AND due IS NOT NULL",
                    (now + row["interval"], row["id"]),
                )
            for row in db.execute(
                """SELECT r.*,t.max_attempts FROM runs r JOIN tasks t ON r.task=t.id
                                     WHERE r.status='running' AND expires<=?""",
                (now,),
            ).fetchall():
                self._end(db, row, "expired", None, now)

    def pending(self):
        with self.tx(False) as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT id FROM runs WHERE status='dispatch' LIMIT 100"
                )
            ]

    def advance(self, rid):
        with self.tx() as db:
            db.execute(
                "UPDATE runs SET status='queued' WHERE id=? AND status='dispatch'",
                (rid,),
            )
            return one(db, "SELECT status FROM runs WHERE id=?", rid)["status"]

    def claim(self, runner, now=None):
        now = clock(now)
        with self.tx() as db:
            db.execute("INSERT OR REPLACE INTO nodes VALUES(?,?)", (runner, now))
            row = db.execute(
                """SELECT r.id,r.input,r.attempt,t.sha256,p.config FROM runs r
                JOIN tasks t ON t.id=r.task JOIN packages p ON p.name=t.name AND p.version=t.version
                WHERE t.runner=? AND r.status='queued' AND r.available<=?
                ORDER BY r.available,r.created LIMIT 1""",
                (runner, now),
            ).fetchone()
            if not row:
                return None
            rid, data, attempt, sha, cfg = row
            lease = secrets.token_hex(24)
            db.execute(
                """UPDATE runs SET status='running',attempt=attempt+1,ended=NULL,lease=?,expires=?,started=?
                          WHERE id=?""",
                (lease, now + 60, now, rid),
            )
            db.execute(
                "INSERT INTO attempts VALUES(?,?,'running',?,NULL,NULL)",
                (rid, attempt + 1, now),
            )
            params = json.loads(data)
            extra = {}
            pi = db.execute(
                "SELECT endpoint FROM pi_tasks JOIN runs USING(task) WHERE runs.id=?",
                (rid,),
            ).fetchone()
            if pi:
                extra["pi_endpoint"] = pi["endpoint"] if self._scope(db) else "invalid"
            if pi or (
                "agentpier_pi" in params
                and runner == "local"
                and not json.loads(cfg)["fields"]
            ):
                require(
                    pi
                    or one(db, "SELECT source FROM runs WHERE id=?", rid)["source"]
                    == "manual"
                )
                entry = one(
                    db,
                    """SELECT p.data FROM runs r JOIN tasks t ON r.task=t.id
                    JOIN packages p ON p.name=t.name AND p.version=t.version AND p.sha256=t.sha256
                    WHERE r.id=?""",
                    rid,
                )
                extra["pi_archive"] = base64.b64encode(entry["data"]).decode()
            return dict(
                **extra,
                id=rid,
                lease=lease,
                input=json.loads(data),
                sha256=sha,
                **json.loads(cfg),
            )

    def _end(self, db, row, outcome, result, now, error=None):
        rid, n = row["id"], row["attempt"]
        db.execute(
            "UPDATE attempts SET status=?,ended=?,error=? WHERE run=? AND attempt=?",
            (outcome, now, "lease_expired" if outcome == "expired" else error, rid, n),
        )
        if json.loads(one(db, "SELECT input FROM runs WHERE id=?", rid)["input"]).get(
            "agentpier_pi"
        ):
            n = max(n, row["max_attempts"])
        state = (
            "succeeded"
            if outcome == "succeeded"
            else ("queued" if n < row["max_attempts"] else "failed")
        )
        db.execute(
            """UPDATE runs SET status=?,lease=NULL,expires=NULL,result=?,available=?,ended=? WHERE id=?""",
            (state, encode(result), now + 2 ** (n - 1), now, rid),
        )
        return state

    def finish(
        self, rid, lease, result=None, failed=False, now=None, runner=None, error=None
    ):
        now = clock(now)
        with self.tx() as db:
            row = one(
                db,
                """SELECT r.*,t.max_attempts,t.runner FROM runs r JOIN tasks t ON t.id=r.task
                          WHERE r.id=?""",
                rid,
            )
            if (
                row["status"] != "running"
                or row["lease"] != lease
                or row["expires"] <= now
                or runner is not None
                and runner != row["runner"]
            ):
                raise Conflict("stale lease")
            require(type(failed) is bool and (failed or isinstance(result, dict)))
            require(error in (None, "model_disabled", "execution_failed", *PI_ERRORS))
            return self._end(
                db,
                row,
                "failed" if failed else "succeeded",
                None if failed else result,
                now,
                (error or "execution_failed") if failed else None,
            )

    def run(self, rid):
        with self.tx(False) as db:
            row = one(
                db,
                """SELECT r.*,t.name,t.version,t.sha256,t.runner,p.remote FROM runs r JOIN tasks t
                          ON r.task=t.id LEFT JOIN run_pins p ON p.run=r.id WHERE r.id=?""",
                rid,
            )
            row.pop("lease")
            row.pop("request_key")
            row["input"] = json.loads(row["input"])
            row["result"] = json.loads(row["result"] or "null")
            row["attempts"] = [
                dict(a)
                for a in db.execute(
                    "SELECT * FROM attempts WHERE run=? ORDER BY attempt", (rid,)
                )
            ]
            return row

    def overview(self, now=None):
        """Rolling periods across all runs, independent of the history page limit."""
        now = clock(now)

        def summarize(items):
            ended = [x for x in items if x["status"] in ("succeeded", "failed")]
            times = [x["ended"] - x["created"] for x in ended if x["ended"] is not None]
            return dict(
                total=len(items),
                finished=len(ended),
                success=sum(x["status"] == "succeeded" for x in ended),
                mean=sum(times) / len(times) if times else None,
            )

        with self.tx(False) as db:
            rows = db.execute(
                "SELECT created,ended,status FROM runs WHERE created>=? AND created<=?",
                (now - 14 * 86400, now),
            ).fetchall()
        result = []
        for window, count in ((86400, 24), (7 * 86400, 28)):
            start = now - window
            current = [r for r in rows if r["created"] >= start]
            previous = [r for r in rows if start - window <= r["created"] < start]
            series = [0] * count
            for r in current:
                series[
                    min(count - 1, int((r["created"] - start) * count / window))
                ] += 1
            result.append(
                dict(
                    series=series,
                    current=summarize(current),
                    previous=summarize(previous),
                    end=now,
                )
            )
        return result

    @staticmethod
    def _save_title(db, task, spec):
        if "title" in spec:
            title = spec["title"]
            require(isinstance(title, str) and 1 <= len(title.strip()) <= 80)
            db.execute(
                "INSERT OR REPLACE INTO task_titles VALUES(?,?)", (task, title.strip())
            )

    def list_runs(self):
        with self.tx(False) as db:
            return [
                dict(r)
                for r in db.execute(
                    """SELECT r.id,r.task,status,attempt,source,created,ended,
                        t.name,t.version,t.sha256,p.remote FROM runs r JOIN tasks t ON t.id=r.task
                        LEFT JOIN run_pins p ON p.run=r.id ORDER BY created DESC LIMIT 200"""
                )
            ]

    def unobserved(self):
        with self.tx(False) as db:
            return [
                r[0]
                for r in db.execute(
                    """SELECT id FROM runs WHERE observation='pending'
                    AND status IN ('failed','succeeded') ORDER BY ended LIMIT 100"""
                )
            ]

    def observed(self, rid, status):
        with self.tx() as db:
            db.execute("UPDATE runs SET observation=? WHERE id=?", (status, rid))
