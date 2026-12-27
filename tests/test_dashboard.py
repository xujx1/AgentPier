import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_runtime import bundle

from agentpier.dashboard import Dashboard
from agentpier.store import Store


class Management(unittest.TestCase):
    def test_docker_has_no_ticket_flow(self):
        ui = Dashboard(Path("."), 18787)
        self.assertEqual(ui.base, "http://127.0.0.1:18787")
        self.assertFalse(hasattr(ui, "issue"))
        self.assertFalse(ui.authorized("not-a-session"))

    def test_scoped_tokens_and_local_observation(self):
        with tempfile.TemporaryDirectory() as d:
            db = Store(Path(d) / "test.db")
            pkg = db.upload("link-report", "1.0.0", bundle())
            first, second = db.deploy(pkg), db.deploy(pkg)
            self.assertTrue(db.authorized(first["id"], first["token"]))
            self.assertFalse(db.authorized(second["id"], first["token"]))
            with patch.dict("os.environ", {}, clear=True):
                self.assertEqual(
                    Dashboard(Path(d), 18787).trace("0" * 32)["state"], "off"
                )

    def test_settings_keep_fixed_version(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "test.db")
            package = store.upload("link-report", "1.0.0", bundle())
            tid = store.deploy(package)["id"]
            cfg = dict(
                interval=86400,
                max_attempts=2,
                defaults={"url": "https://example.org"},
                runner="local",
            )
            store.settings(tid, cfg)
            store.settings(
                tid, {**cfg, "defaults": {"input": {"nested": True}, "tag": "keep"}}
            )
            store.settings(tid, cfg)
            self.assertEqual(store.task_settings()[tid]["tag"], "keep")
            self.assertIs(store.task_settings()[tid]["input"]["nested"], True)
            with self.assertRaises(ValueError):
                store.settings(tid, {**cfg, "runner": "other"})
            store.pause(tid)
            self.assertIsNone(store.listing("tasks")[0]["due"])
            store.resume(tid)
            self.assertIsNotNone(store.listing("tasks")[0]["due"])
            for change in [
                dict(interval=-1),
                dict(max_attempts=6),
                dict(defaults={"url": "wrong"}),
            ]:
                with self.assertRaises(ValueError):
                    store.settings(tid, {**cfg, **change})
            self.assertEqual(store.listing("tasks")[0]["sha256"], package["sha256"])
