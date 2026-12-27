import hashlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]


def bundle(name="link-report", fields=None):
    return archive(
        {
            "SKILL.md": f"---\nname: {name}\ndescription: report\n---\nReport the host.",
            "agentpier.json": json.dumps({"fields": fields or ["host"]}),
        }
    )


def archive(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for key, value in files.items():
            z.writestr(key, value)
    return buf.getvalue()


class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        help_text = subprocess.run(
            [sys.executable, "-m", "agentpier", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).stdout
        for action in ("pack", "serve", "runner", "publish"):
            if action not in help_text:
                raise AssertionError(f"CLI does not offer {action}")

    def setUp(self):
        from agentpier.store import Store

        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.db = Store(pathlib.Path(self.tmp.name) / "test.db")
        self.raw = bundle()
        self.sha = hashlib.sha256(self.raw).hexdigest()
        self.db.upload("link-report", "1.0.0", self.raw, self.sha)

    def task(self, **kwargs):
        return self.db.deploy(dict(name="link-report", version="1.0.0", **kwargs))

    def test_archive(self):
        from agentpier.skills import inspect_zip

        for files in [
            {"../out": "x"},
            {"SKILL.md": "broken"},
            {"link.py": "x"},
            {"SKILL.md": "---\nname: link-report\n---\nbody", "../escape": "x"},
        ]:
            with self.assertRaises(ValueError):
                inspect_zip(archive(files))
        self.db.upload("link-report", "1.0.0", self.raw, self.sha)
        with self.assertRaises(ValueError):
            self.db.upload("link-report", "1.0.0", bundle(fields=["path"]))
        with self.assertRaises(ValueError):
            self.db.upload("link-report", "1.1.0", self.raw, "0" * 64)
        self.assertEqual(self.db.package("link-report", "1.0.0"), self.raw)

    def test_import(self):
        from agentpier.skills import download, github

        commit = "b" * 40
        url = github("https://github.com/acme/example", commit)
        self.assertEqual(url, "https://codeload.github.com/acme/example/zip/" + commit)
        with self.assertRaises(ValueError):
            download("https://127.0.0.1/a.zip", {"127.0.0.1"})
        with patch("agentpier.skills.fetch_public", return_value=self.raw) as fetch:
            self.assertEqual(download(url, {"codeload.github.com"}), self.raw)
            self.assertIsNone(fetch.call_args.args[-1])

    def test_invalid(self):
        task = self.task()
        for opts in [
            {"interval": -1},
            {"interval": 1},
            {"max_attempts": 6},
            {"max_attempts": True},
            {"runner": "../node"},
        ]:
            with self.assertRaises(ValueError):
                self.task(**opts)
        for url in ["file:///etc", "x", "https://user@example.org", "http://x:99999"]:
            with self.assertRaises(ValueError):
                self.db.trigger(task["id"], {"url": url})
        self.assertEqual(self.db.list_runs(), [])

    def test_pinned(self):
        from agentpier.runner import execute

        task = self.task()
        data = {"url": "https://example.org/abc"}
        self.db.upload("link-report", "1.1.0", bundle(fields=["path"]))
        run = self.db.trigger(task["id"], data, "one")
        self.assertEqual(run, self.db.trigger(task["id"], data, "one"))
        with self.assertRaises(ValueError):
            self.db.trigger(task["id"], {"url": "https://a.org"}, "one")
        self.assertIsNone(self.db.claim("other"))
        job = self.db.claim("local")
        self.assertEqual(execute(job), {"host": "example.org"})
        self.assertEqual(job["sha256"], self.sha)
        self.assertEqual(len(self.db.list_runs()), 1)

    def test_lease(self):
        task = self.task(max_attempts=2)
        data = {"url": "https://example.org"}
        run = self.db.trigger(task["id"], data, now=100)
        first = self.db.claim("local", now=100)
        self.db.tick(now=300)
        second = self.db.claim("local", now=400)
        with self.assertRaises(ValueError):
            self.db.finish(run, first["lease"], result={}, now=401)
        self.db.finish(run, second["lease"], failed=True, now=401)
        old = self.db.run(run)
        self.assertEqual(old["status"], "failed")
        self.assertEqual([a["status"] for a in old["attempts"]], ["expired", "failed"])
        new = self.db.run(self.db.retry(run))
        self.assertEqual(
            (new["parent"], new["input"], new["sha256"]), (run, data, self.sha)
        )

    def test_timer(self):
        self.db.deploy(
            dict(
                name="link-report",
                version="1.0.0",
                interval=1,
                defaults={"url": "https://example.org"},
            ),
            now=10,
        )
        self.db.tick(now=10)
        self.assertFalse(self.db.list_runs())
        self.db.tick(now=20)
        self.db.tick(now=20)
        self.assertEqual([r["source"] for r in self.db.list_runs()], ["timer"])

    def test_trace(self):
        from agentpier.telemetry import observe

        with patch.dict(
            "os.environ",
            {
                "AGENTPIER_LF_URL": "https://example.org",
                "AGENTPIER_LF_PROJECT": "project",
                "AGENTPIER_LF_SECRET": "test",
            },
            clear=True,
        ):
            with patch("agentpier.telemetry.post", return_value={}) as post:
                run = {
                    "id": "a" * 32,
                    "input": "private",
                    "result": "private",
                    "status": "succeeded",
                    "attempt": 1,
                    "started": 123,
                    "ended": 124,
                }
                self.assertEqual(observe(run), "sent")
                payload = json.dumps(post.call_args.args[1])
                self.assertNotIn("private", payload)
                self.assertIn("a" * 32, payload)
                post.side_effect = OSError()
                self.assertEqual(observe(run), "error")
                self.assertEqual(run["status"], "succeeded")

    def test_model(self):
        from agentpier.runner import execute

        job = {
            "input": {"url": "https://example.org"},
            "instructions": "Report host",
            "fields": None,
        }
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ValueError):
                execute(job)
        cfg = {
            "AGENTPIER_MODEL_URL": "https://example.org/chat/completions",
            "AGENTPIER_MODEL": "synthetic",
            "AGENTPIER_MODEL_KEY": "test",
        }
        with patch.dict("os.environ", cfg, clear=True):
            with patch(
                "agentpier.runner.post",
                return_value={"choices": [{"message": {"content": "ok"}}]},
            ) as post:
                self.assertEqual(execute(job), {"text": "ok"})
                self.assertIn("Report host", json.dumps(post.call_args.args[1]))

    def test_concurrent_replay(self):
        from concurrent.futures import ThreadPoolExecutor

        task = self.task()

        def trigger(_):
            return self.db.trigger(
                task["id"], {"url": "https://example.org"}, "request"
            )

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(len(set(pool.map(trigger, range(16)))), 1)
            claims = list(pool.map(lambda _: self.db.claim("local"), range(8)))
            self.assertEqual(sum(j is not None for j in claims), 1)

    def test_expired_without_tick(self):
        task = self.task()
        run = self.db.trigger(task["id"], {"url": "https://example.org"}, now=1)
        job = self.db.claim("local", now=1)
        with self.assertRaises(ValueError):
            self.db.finish(run, job["lease"], result={}, now=1000)

    def test_registry_source(self):
        from agentpier.skills import imported

        spec = {"name": "link-report", "version": "1.0.0", "sha256": self.sha}
        env = {
            "AGENTPIER_REGISTRY": "https://example.org",
            "AGENTPIER_REGISTRY_READ": "read",
            "AGENTPIER_IMPORT_HOSTS": "files.example.org",
        }
        with (
            patch.dict("os.environ", env, clear=True),
            patch("agentpier.skills.fetch_public", return_value=self.raw) as fetch,
        ):
            self.assertEqual(imported(dict(spec, source="registry")), self.raw)
            self.assertEqual(fetch.call_args.args[-1], "read")
            self.assertEqual(
                imported(
                    dict(spec, source="url", url="https://files.example.org/a.zip")
                ),
                self.raw,
            )
            self.assertIsNone(fetch.call_args.args[-1])
            with self.assertRaises(ValueError):
                imported(dict(spec, source="url", url="https://bad.example.org/a.zip"))

    def test_pack(self):
        from agentpier.skills import inspect_zip, pack

        root = pathlib.Path(self.tmp.name)
        folder = root / "skill"
        folder.mkdir()
        (folder / "SKILL.md").write_text(
            "---\nname: sample\ndescription: example\n---\nPrint title"
        )
        (folder / ".env").write_text("sample")
        raw = pack(folder)
        self.assertEqual(raw, pack(folder))
        self.assertEqual(inspect_zip(raw)["name"], "sample")
        self.assertEqual(zipfile.ZipFile(io.BytesIO(raw)).namelist(), ["SKILL.md"])
        (folder / "script").symlink_to(root / "test.db")
        with self.assertRaises(ValueError):
            pack(folder)

    def test_publish(self):
        from agentpier.skills import publish

        env = {
            "AGENTPIER_REGISTRY": "https://example.org",
            "AGENTPIER_REGISTRY_WRITE": "writer",
        }
        with (
            patch.dict("os.environ", env, clear=True),
            patch("agentpier.skills.send_package") as send,
        ):
            publish(self.raw, "1.0.0")
            send.assert_called_once_with(
                "https://example.org/skills/link-report/1.0.0", self.raw, "writer"
            )
