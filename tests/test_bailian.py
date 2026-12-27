import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agentpier import experiments, runner, telemetry
from agentpier.eval_cloud import Platform
from agentpier.skills import Conflict

MODEL = "qwen4-35b-a3b"


class BailianModel(unittest.TestCase):
    @patch.dict(
        os.environ, AGENTPIER_PI_URL="https://example.org", AGENTPIER_PI_KEY="fixture"
    )
    @patch("agentpier.runner.subprocess.run")
    def test_model_is_server_owned(self, call):
        self.assertEqual(experiments.MODEL, MODEL)

        def reply(model):
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(dict(engine="pi", model=model, text="Paris")),
            )

        call.return_value = reply(MODEL)
        self.assertEqual(runner.run_pi(dict(model="other"))["model"], MODEL)
        self.assertEqual(json.loads(call.call_args.kwargs["input"])["model"], MODEL)
        call.return_value = reply("other")
        with self.assertRaises(ValueError):
            runner.run_pi({})

    def test_historical_review_only(self):
        from unittest.mock import Mock

        p = Mock()
        p.authorize.return_value = "original"
        m = dict(model="previous", dataset={"id": "ds"}, targets=[], rule="word")
        p.manifest.return_value = dict(m, model=MODEL)
        with self.assertRaises(Conflict):
            Platform.verify_manifest(p, m)
        self.assertEqual(Platform.verify_manifest(p, m, review=True), "original")
        p.manifest.return_value = dict(m, rule="different")
        with self.assertRaises(Conflict):
            Platform.verify_manifest(p, m, review=True)

    @patch.dict(
        os.environ,
        AGENTPIER_LF_URL="https://example.org",
        AGENTPIER_LF_PROJECT="fixture",
        AGENTPIER_LF_SECRET="fixture",
    )
    @patch("agentpier.telemetry.post", return_value={})
    def test_model_is_traced(self, post):
        run = dict(
            id="a" * 32,
            attempt=1,
            started=1,
            ended=2,
            status="succeeded",
            result=dict(engine="pi", model=MODEL, text="private"),
        )
        self.assertEqual(telemetry.observe(run), "sent")
        body = json.dumps(post.call_args.args[1])
        self.assertIn(MODEL, body)
        self.assertNotIn("private", body)
