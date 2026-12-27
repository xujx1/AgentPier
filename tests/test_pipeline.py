import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpier.eval_cloud import Platform
from agentpier.runner import execute
from agentpier.skills import pack
from agentpier.store import Store


class Pipeline(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            AGENTPIER_LF_PROJECT="fixture",
            AGENTPIER_PI_URL="https://example.org",
            AGENTPIER_PI_KEY="test",
        )
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "SKILL.md").write_text(
            "---\nname: capital\ndescription: Answer a question\n---\nReturn city.\n"
        )
        raw = pack(folder)
        self.db = Store(folder / "db")
        self.ev = Platform(self.db)
        self.data = dict(url="https://example.org/france", input="Capital?")
        self.ds = self.ev.save_dataset(
            "questions", [dict(input=self.data, expectedOutput="Paris")]
        )
        self.spec = dict(
            self.db.upload("capital", "1.0.0", raw, remote=1),
            defaults=self.data,
            max_attempts=1,
            interval=5,
            pi=dict(dataset=self.ds, confirm=True, limit=2),
        )

    def test_budget(self):
        db = self.db
        t = db.deploy(self.spec, now=0)["id"]
        with self.assertRaises(ValueError):
            db.trigger(t, dict(input="other"))
        rid = db.trigger(t, {}, "same", now=1)
        db.tick(5)
        self.assertEqual(db.trigger(t, {}, "same"), rid)
        self.assertIsNone(db.listing("tasks")[0]["due"])
        with self.assertRaises(ValueError):
            db.trigger(t, {}, source="manual")
        with self.assertRaises(ValueError):
            db.resume(t)
        with patch("agentpier.runner.run_pi", return_value="ok") as pi:
            self.assertEqual(execute(db.claim("local", 6)), "ok")
            self.assertTrue(pi.call_args.args[0]["single"])

    def test_previous_model_cannot_spend(self):
        from agentpier.store import digest

        db = self.db
        t = db.deploy(self.spec, now=0)["id"]
        db.trigger(t, {}, now=1)
        # Prior deployment format pinned the URL alone.
        with db.tx() as cx:
            cx.execute(
                "UPDATE pi_tasks SET endpoint=? WHERE task=?",
                (digest(b"https://example.org"), t),
            )
        with self.assertRaises(ValueError):
            db.trigger(t, {}, now=2)
        db.tick(5)
        task = db.listing("tasks")[0]
        self.assertIsNone(task["due"])
        self.assertEqual(task["pi"]["remaining"], 1)
        self.assertIsNone(task["pi"]["model"])
        with patch("agentpier.runner.run_pi") as pi:
            with self.assertRaises(ValueError):
                execute(db.claim("local", 6))
            pi.assert_not_called()

    @patch.dict(os.environ, AGENTPIER_PI_MANUAL="1")
    def test_manual_consent_names_model(self):
        spec = dict(self.spec)
        spec.pop("pi")
        task = self.db.deploy(spec)["id"]
        with self.assertRaises(ValueError):
            self.db.trigger(task, dict(agentpier_pi=True), source="manual")
        self.db.trigger(task, dict(agentpier_pi="qwen4-35b-a3b"), source="manual")
        job = self.db.claim("local")
        with patch("agentpier.runner.run_pi", return_value="ok") as pi:
            self.assertEqual(execute(job), "ok")
            self.assertNotIn("agentpier_pi", pi.call_args.args[0]["input"])
            job["input"]["agentpier_pi"] = True
            with self.assertRaises(ValueError):
                execute(job)
            self.assertEqual(pi.call_count, 1)

    def test_policy(self):
        for changes in [
            dict(max_attempts=2),
            dict(remote=None),
            dict(pi={}),
            dict(runner="other"),
        ]:
            with self.assertRaises(ValueError):
                self.db.deploy(dict(self.spec, **changes))
        t = self.db.deploy(self.spec)["id"]
        with self.assertRaises(ValueError):
            self.db.settings(
                t, dict(runner="local", defaults={}, interval=0, max_attempts=2)
            )
        with patch.dict(os.environ, AGENTPIER_PI_URL="https://example.com"):
            with self.assertRaises(ValueError):
                self.db.trigger(t, {})

    def test_curate(self):
        ev = self.ev
        req = dict(action="curate", name="reviewed", scores=["a"], items=[])
        record = dict(
            id="a",
            source="online",
            target=self.spec,
            revision="r",
            item=0,
            dataset=self.ds,
            trace="run",
            verified=False,
        )
        with (
            patch.object(ev, "refresh"),
            patch.object(ev, "state", return_value=dict(scores=[record])),
        ):
            with self.assertRaises(ValueError):
                ev.action(req)
            record["verified"] = True
            req["items"] = [dict(input="extra", expectedOutput="Tokyo")]
            draft = ev.action(req)
            self.assertFalse(draft["items"][1]["critical"])
            self.assertEqual(draft["items"][0]["expectedOutput"], "Paris")
            self.assertTrue(ev.get("lineage", draft["id"]))
            record["source"] = "experiment"
            with self.assertRaises(ValueError):
                ev.action(req)
