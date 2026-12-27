import base64
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpier.runner import execute
from agentpier.skills import Conflict, pack
from agentpier.store import Store, digest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pier_mcp  # noqa: E402 - script import needs the CLI directory on sys.path


class Hosting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Store(self.root / "test.db")
        self.folder = self.root / "test"
        self.folder.mkdir()
        (self.folder / "SKILL.md").write_text(
            "---\nname: demo\ndescription: parse a link\n---\nRead the link.\n"
        )
        self.one = self.raw("host")
        self.two = self.raw("path")
        self.cloud = []

    def raw(self, field):
        (self.folder / "agentpier.json").write_text(json.dumps(dict(fields=[field])))
        return pack(self.folder)

    def request(self, name="", *, body=None, version=None, label=None):
        if body is not None:
            self.cloud.append(dict(
                **body, name="demo", version=len(self.cloud)+1, labels=["latest"]
            ))
            for f in self.cloud[-1]["files"]:
                sha = hashlib.sha256(f["content"].encode()).digest()
                f["sha256Hash"] = base64.b64encode(sha).decode()
            return self.cloud[-1]
        if label == "latest":
            return self.cloud[-1] if self.cloud else None
        if label == "production":
            return None
        return self.cloud[version-1] if version <= len(self.cloud) else None

    def host(self):
        self.assertTrue((ROOT / "agentpier/hosting.py").exists(), "hosting missing")
        from agentpier import hosting
        return hosting

    def publish(self, version, raw):
        return self.host().publish(self.db, "demo", version, raw, digest(raw))

    def test_mcp_mandatory(self):
        self.assertIn("hosting", pier_mcp.TOOL["inputSchema"]["properties"])
        with patch.object(pier_mcp, "control") as call:
            spec = dict(markdown=(self.folder / "SKILL.md").read_text(), version="1.0.0")
            pier_mcp.upload(spec)
            self.assertEqual(call.call_args.kwargs["hosting"], "langfuse")
            pier_mcp.upload(dict(spec, hosting="langfuse"))
            self.assertEqual(call.call_args.kwargs["hosting"], "langfuse")
            self.assertTrue(pier_mcp.upload(dict(spec, hosting="other"))["isError"])
            self.assertEqual(call.call_count, 2)

    def test_retry_and_offline_pin(self):
        with patch.object(self.host(), "request", self.request):
            pkg = self.publish("1.0.0", self.one)
            task = self.db.deploy(dict(pkg, max_attempts=1))
            rid = self.db.trigger(task["id"], {"url":"https://example.org/a"})
            self.db.finish(rid, self.db.claim("local")["lease"], failed=True)
            self.assertEqual(self.publish("2.0.0", self.two)["remote"], 2)
            self.assertEqual(self.publish("1.0.0", self.one), pkg)
            with self.assertRaises(Conflict):
                self.publish("1.0.0", self.two)
            self.assertEqual(len(self.cloud), 2)
        with patch.object(self.host(), "request", side_effect=OSError):
            child = self.db.retry(rid)
            job = self.db.claim("local")
            self.assertEqual(execute(job), {"host":"example.org"})
            row = self.db.run(child)
            self.assertEqual((row["parent"],row["remote"],row["sha256"]), (rid,1,digest(self.one)))

    def test_ambiguous_post_is_never_repeated(self):
        def uncertain(*args, **kwargs):
            item = self.request(*args, **kwargs)
            if kwargs.get("body"):
                raise TimeoutError()
            return item
        with patch.object(self.host(), "request", uncertain):
            with self.assertRaises(TimeoutError):
                self.publish("1.0.0", self.one)
            self.assertFalse(self.db.listing("skills"))
            self.assertEqual(self.publish("1.0.0", self.one)["remote"], 1)
            self.assertEqual(len(self.cloud), 1)

    def test_original_compressed_archive_keeps_digest(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for path in self.folder.iterdir():
                z.write(path, path.name)
        raw = buf.getvalue()
        self.db.upload("demo", "1.0.0", raw)
        with patch.object(self.host(), "request", self.request):
            item = self.host().publication(self.db, "1.0.0", raw, "zip")
            self.assertEqual(item["sha256"], digest(raw))
            self.assertEqual(self.db.package("demo", "1.0.0"), raw)
            self.assertEqual(self.host().pull(self.db, "demo", "1.0.0", 1), item)

    def test_manifest_failure(self):
        host = self.host()
        with patch.object(host, "request", self.request):
            self.publish("1.0.0", self.one)
            fresh = Store(self.root / "new.db")
            for n in (True, 0, "latest", 2):
                with self.assertRaises(ValueError):
                    host.pull(fresh, "demo", "1.0.0", n)
            f = self.cloud[0]["files"][0]
            f["content"] += "x"
            with self.assertRaises(ValueError):
                host.pull(fresh, "demo", "1.0.0", 1)
            f["content"] = f["content"][:-1]
            self.cloud[0]["files"].append(f)
            with self.assertRaises(ValueError):
                host.pull(fresh, "demo", "1.0.0", 1)
            self.assertFalse(fresh.listing("skills"))
            self.cloud[0]["files"].pop()
            host.pull(fresh, "demo", "1.0.0", 1)
            self.assertEqual(fresh.package("demo", "1.0.0"), self.one)

    def test_project_switch_and_stale_selection(self):
        with patch.dict("os.environ", {"AGENTPIER_LF_PROJECT":"synthetic-one"}):
            local = self.db.upload("demo", "1.0.0", self.one)
            first = self.db.deploy(local)
            with patch.object(self.host(), "request", self.request):
                self.publish("1.0.0", self.one)
            with self.assertRaises(Conflict):
                self.db.deploy(dict(local, remote=None))
            self.assertEqual(first["id"], self.db.listing("tasks")[0]["id"])
            self.assertNotIn("remote", self.db.listing("tasks")[0])
            self.assertTrue(self.db.same_project())
        with patch.dict("os.environ", {"AGENTPIER_LF_PROJECT":"synthetic-two"}):
            self.assertFalse(self.db.same_project())
            with patch.object(self.host(), "request") as send, self.assertRaises(Conflict):
                self.publish("1.0.0", self.one)
            send.assert_not_called()

    def test_definite_rejection_releases_reservation(self):
        host = self.host()
        def reject(*args, **kwargs):
            if kwargs.get("body"):
                raise host.Rejected()
            return None
        with patch.object(host, "request", reject), self.assertRaises(OSError):
            self.publish("1.0.0", self.one)
        with patch.object(host, "request", self.request):
            self.assertEqual(self.publish("1.0.0", self.two)["remote"], 1)

    def test_refuse_invalid_before_send(self):
        with patch.object(self.host(), "request") as send:
            for path, body in (("a.txt", b"\x00"), ("a.bin", b"bad"), ("a.md", b"x"*1000000)):
                file = self.folder / path
                file.write_bytes(body)
                with self.assertRaises(ValueError):
                    self.publish("1.0.0", pack(self.folder))
                file.unlink()
            with self.assertRaises(ValueError):
                self.host().pull(self.db, "a--b", "1.0.0", 1)
            send.assert_not_called()
