import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpier import hosting
from agentpier.skills import Conflict, pack
from agentpier.store import Store

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import pier_mcp  # noqa: E402 - script import needs the CLI directory on sys.path


class Migration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'db'
        self.db = Store(self.path)
        self.raw = pack(ROOT/'examples/atlas-answer')
        self.sha = hashlib.sha256(self.raw).hexdigest()

    def test_existing_service_pins_new_runs_only(self):
        entry = self.db.upload("atlas-answer","1.0.0",self.raw)
        with self.assertRaises(Conflict):
            self.db.deploy(entry, require_hosted=True)
        task = self.db.deploy(entry)
        data = {"url":"https://example.org"}
        before = self.db.trigger(task["id"],data)
        self.assertTrue(hasattr(self.db,"bind_hosted_tasks"),"migration missing")
        with self.assertRaises(Conflict):
            self.db.bind_hosted_tasks()
        self.assertNotIn("remote",self.db.listing("tasks")[0])
        self.db.upload("atlas-answer","1.0.0",self.raw,remote=5)
        self.assertEqual(self.db.bind_hosted_tasks(),1)
        self.assertEqual(self.db.bind_hosted_tasks(),0)
        self.assertTrue(self.db.authorized(task["id"],task["token"]))
        after = self.db.trigger(task["id"],data)
        reopened = Store(self.path)
        self.assertIsNone(reopened.run(before)["remote"])
        self.assertEqual(reopened.run(after)["remote"],5)
        self.assertEqual([x["remote"] for x in reopened.list_runs()],[5,None])

    def test_publish_default_and_reject_local(self):
        args = {"version":"1.0.0","directory":"examples/atlas-answer"}
        with patch.object(pier_mcp,"control",return_value=dict(
            name="atlas-answer",version="1.0.0",sha256=self.sha,remote=1
        )) as call:
            self.assertFalse(pier_mcp.upload(args)["isError"])
            self.assertEqual(call.call_args.kwargs["hosting"],"langfuse")
            self.assertTrue(pier_mcp.upload(dict(args,hosting="local"))["isError"])
            self.assertEqual(call.call_count,1)

    def test_repeat_upload_must_recheck_cloud(self):
        self.db.upload("atlas-answer","1.0.0",self.raw,remote=9)
        with patch.object(hosting,"request",side_effect=OSError) as req:
            with self.assertRaises(OSError):
                hosting.publish(self.db,"atlas-answer","1.0.0",self.raw,self.sha)
            req.assert_called_once_with("atlas-answer",version=9)
        self.assertEqual(self.db.package("atlas-answer","1.0.0"), self.raw)

    def test_publish_single_file_and_validate(self):
        self.assertTrue(hasattr(hosting,"publication"),"web upload missing")
        doc=(ROOT/"examples/atlas-answer/SKILL.md").read_bytes()
        with patch.object(hosting,"publish") as publish:
            hosting.publication(self.db,"1.0.0",doc,"markdown")
            publish.assert_called_once_with(self.db,"atlas-answer","1.0.0",self.raw,self.sha)
            with self.assertRaises(ValueError):
                hosting.publication(self.db,"1.0.0",doc,"local")
