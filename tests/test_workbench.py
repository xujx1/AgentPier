import tempfile
import unittest
from pathlib import Path

from agentpier.skills import pack
from agentpier.store import Store


class Workbench(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.tmp.cleanup)
        self.db = Store(Path(self.tmp.name) / "db")
        self.package = self.db.upload(
            "atlas-answer", "1.0.0", pack("examples/atlas-answer")
        )

    def test_layout(self):
        html = Path("agentpier/manage.html").read_text()
        for part in [
            "<aside",
            'id="sea"',
            'id="trend"',
            'id="drawer"',
            'id="quickList"',
        ]:
            self.assertTrue(part in html, part)
        self.assertNotIn("模拟上传", html)

    def test_task_display_name_and_origin(self):
        task = self.db.deploy(dict(self.package, title="城市检索"))
        self.assertEqual(self.db.listing("tasks")[0].get("title"), "城市检索")
        rid = self.db.trigger(
            task["id"], {"url": "https://example.org"}, source="manual"
        )
        self.assertEqual(self.db.list_runs()[0]["source"], "manual")
        self.assertEqual(self.db.run(rid)["name"], "atlas-answer")
        self.assertTrue(self.db.authorized(task["id"], task["token"]))
        with self.assertRaises(ValueError):
            self.db.deploy(dict(self.package, title="a" * 81))

    def test_edit_name_keeps_version_and_updates_atomically(self):
        task = self.db.deploy(dict(self.package, title="原名称"))
        cfg = dict(
            title="新名称", interval=0, max_attempts=2, defaults={}, runner="local"
        )
        self.db.settings(task["id"], cfg)
        with self.assertRaises(ValueError):
            self.db.settings(task["id"], dict(cfg, title=" ", max_attempts=3))
        current = self.db.listing("tasks")[0]
        self.assertEqual(current["title"], "新名称")
        self.assertEqual(current["max_attempts"], 2)
        self.assertEqual(current["version"], "1.0.0")
        self.assertTrue(self.db.authorized(task["id"], task["token"]))

    def test_history_limit_does_not_truncate_overview(self):
        task = self.db.deploy(self.package)
        for n in range(201):
            self.db.trigger(task["id"], {"url": "https://example.org"}, now=100 + n)
        self.assertEqual(len(self.db.list_runs()), 200)
        self.assertEqual(sum(self.db.overview(310)[0]["series"]), 201)

    def test_periods_and_boundaries(self):
        self.assertTrue(hasattr(self.db, "overview"), "full period aggregation missing")
        now = 2000000
        task = self.db.deploy(dict(self.package, max_attempts=1))
        for age, failed in [(86401, False), (86400, True), (20, False)]:
            start = now - age
            rid = self.db.trigger(task["id"], {"url": "https://example.org"}, now=start)
            job = self.db.claim("local", now=start)
            self.db.finish(rid, job["lease"], {}, failed=failed, now=start + 2)
        self.db.trigger(task["id"], {"url": "https://example.org"}, now=now - 1)
        day, week = self.db.overview(now)
        self.assertEqual((len(day["series"]), len(week["series"])), (24, 28))
        self.assertEqual((sum(day["series"]), sum(week["series"])), (3, 4))
        self.assertEqual(
            (day["current"]["success"], day["current"]["finished"]), (1, 2)
        )
        self.assertEqual(day["current"]["mean"], 2)
        self.assertEqual(day["previous"]["total"], 1)
        self.assertIsNone(week["previous"]["mean"])
