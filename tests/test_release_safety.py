"""Regression tests for workspace isolation, release packaging and reviewer access."""

import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from agentpier import hosting
from agentpier.dashboard import Dashboard
from agentpier.eval_cloud import Platform
from agentpier.server import Server
from agentpier.skills import Conflict
from agentpier.store import Store, digest


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Store(self.root / "data.db")
        self.p = Platform(self.db)
        self.preview = dict(
            action="preview", name="draft", items=[dict(input="question")]
        )

    def test_no_empty_scope_from_unconfigured_preview(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(Conflict):
                self.p.action(self.preview)
        with patch.dict(os.environ, AGENTPIER_LF_PROJECT="A"):
            self.assertTrue(self.db.same_project())

    def test_rejected_first_upload_preserves_project(self):
        with patch.dict(os.environ, AGENTPIER_LF_PROJECT="A"):
            key = self.p.action(self.preview)["id"]
            self.db.reserve("demo", "1.0.0", "a" * 64)
            self.db.release_rejected("demo", "1.0.0", "a" * 64)
        with patch.dict(os.environ, AGENTPIER_LF_PROJECT="B"):
            self.assertFalse(self.db.same_project())
            with self.assertRaises(Conflict):
                self.p.get("dataset", key)

    def test_wrapped_skill_with_reference(self):
        def wrapped(sibling):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                z.writestr(
                    "demo-commit/SKILL.md",
                    "---\nname: demo\ndescription: wrapped\n---\nUse note",
                )
                z.writestr("demo-commit/refs/note.md", "note")
                if sibling:
                    z.writestr("other/file.md", "private")
            return out.getvalue()

        raw = wrapped(False)
        with patch.object(hosting, "publish") as send:
            with self.assertRaises(ValueError):
                hosting.publication(self.db, "1.0.0", raw, "zip", "demo", "0" * 64)
            with self.assertRaises(ValueError):
                hosting.publication(self.db, "1.0.0", wrapped(True), "zip", "demo")
            send.assert_not_called()
            hosting.publication(self.db, "1.0.0", raw, "zip", "demo", digest(raw))
            with zipfile.ZipFile(io.BytesIO(send.call_args.args[3])) as z:
                self.assertEqual(sorted(z.namelist()), ["SKILL.md", "refs/note.md"])
                self.assertEqual(z.read("refs/note.md"), b"note")

    @patch.dict(os.environ, AGENTPIER_LF_PROJECT="A")
    def test_reconcile_before_resend(self):
        p = self.p
        identity = dict(
            project="A",
            trace="a" * 32,
            span="b" * 16,
            source="online",
            target={"name": "demo"},
            dataset="fixture",
            rule="word",
            revision="v1",
        )
        with patch.object(p.cloud, "write_score", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                p.send(identity, 1)
        (key,) = p.all("score")
        evt = p.get("score", key)["event"]
        req = dict(action="resend", id=key)
        with (
            patch.object(p.cloud, "list", return_value=[]),
            patch.object(p.cloud, "write_score") as write,
        ):
            p.action(req)
            write.assert_called_once_with(evt)
            with self.assertRaises(Conflict):
                p.action(req)
            self.assertEqual(write.call_count, 1)

    @patch.dict(os.environ, AGENTPIER_LF_PROJECT="A")
    def test_reconcile_found_prevents_resend(self):
        p = self.p
        identity = dict(
            project="A",
            trace="a" * 32,
            span="b" * 16,
            source="online",
            target={"name": "demo"},
            dataset="fixture",
            rule="word",
            revision="v1",
        )
        with patch.object(p.cloud, "write_score", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                p.send(identity, 1)
        (key,) = p.all("score")
        evt = p.get("score", key)["event"]
        row = dict(
            evt,
            projectId="A",
            subject=dict(
                id=identity["span"], traceId=identity["trace"], kind="observation"
            ),
        )
        with (
            patch.object(p.cloud, "list", return_value=[row]),
            patch.object(p.cloud, "write_score") as write,
        ):
            with self.assertRaises(Conflict):
                p.action(dict(action="resend", id=key))
            write.assert_not_called()
            self.assertTrue(p.get("score", key)["verified"])

    def test_supervision(self):
        from agentpier.stack import check_children

        temporal = Mock()
        temporal.poll.return_value = None
        check_children([temporal])
        temporal.poll.return_value = 1
        with self.assertRaises(RuntimeError):
            check_children([temporal])

    def test_reviewer_read_and_decide_only(self):
        origin = "https://pier.example.org"
        gateway, review = self.root / "gateway", self.root / "review"
        gateway.write_text("g" * 40)
        review.write_text("r" * 40)
        with patch.dict(
            os.environ,
            dict(
                AGENTPIER_GATEWAY_FILE=str(gateway),
                AGENTPIER_REVIEW_FILE=str(review),
                AGENTPIER_PLATFORM_ORIGIN=origin,
            ),
            clear=True,
        ):
            ui = Dashboard(self.root, 18787)
        app = Server(self.db, 0, "admin", "reader", {"local": "fixture"})
        self.addCleanup(app.server_close)
        app.console = ui
        app.evaluation = Mock()
        app.evaluation.action.return_value = {"ok": True}
        threading.Thread(target=app.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(app.shutdown)

        def status(path, body=None, reviewer="r" * 40):
            headers = {
                "Host": "pier.example.org",
                "Origin": origin,
                "X-AgentPier-Console": "1",
                "X-AgentPier-Gateway": "g" * 40,
                "X-AgentPier-Reviewer": reviewer,
            }
            c = http.client.HTTPConnection("127.0.0.1", app.server_port, timeout=3)
            try:
                c.request(
                    "GET" if body is None else "POST",
                    path,
                    None if body is None else json.dumps(body),
                    headers,
                )
                return c.getresponse().status
            finally:
                c.close()

        self.assertEqual(status("/tasks"), 200)
        self.assertEqual(status("/console/evaluation", {"action": "decide"}), 200)
        self.assertEqual(status("/console/evaluation", {"action": "start"}), 403)
        for path in (
            "/tasks",
            "/console/run/" + "a" * 32,
            "/console/langfuse",
            "/console/publish/zip/1.0.0",
        ):
            self.assertEqual(status(path, {}), 403, path)
        self.assertEqual(status("/tasks", {}, reviewer="invalid"), 403)
