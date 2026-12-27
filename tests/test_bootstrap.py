"""Fresh deployment checks use a fake control socket. No credential reads."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import chain


class FreshDeployment(unittest.TestCase):
    def setUp(self):
        self.env = dict(
            AGENTPIER_LF_URL="https://example.org",
            AGENTPIER_LF_PROJECT="demo",
            AGENTPIER_LF_PUBLIC="fixture-public",
            AGENTPIER_LF_SECRET="fixture-secret",
            AGENTPIER_REGISTRY="unused",
            AGENTPIER_SITES_TOKEN="unused",
        )

    @patch.object(chain, "check_target")
    @patch.object(chain, "control", return_value={"configured": True})
    @patch.object(chain, "langfuse", return_value=[{"id": "demo"}])
    def test_no_sites_required(self, probe, control, target):
        with patch.dict(os.environ, self.env, clear=True):
            chain.configure_app()
            config = control.call_args.kwargs["config"]
            self.assertEqual(
                set(config), {k for k in self.env if k.startswith("AGENTPIER_LF_")}
            )
            os.environ.update(
                AGENTPIER_PI_URL="https://dashscope.aliyuncs.com/compatible-mode/v1",
                AGENTPIER_PI_KEY="fixture-value",
            )
            chain.configure_app()
            self.assertIn("AGENTPIER_PI_KEY", control.call_args.kwargs["config"])
            self.assertEqual(target.call_count, 2)
            probe.assert_called_with("projects", "list")

    @patch.object(chain, "check_target")
    @patch.object(chain, "control")
    @patch.object(chain, "langfuse", return_value=[{"id": "different"}])
    def test_wrong_project_or_partial_credentials_are_not_stored(
        self, probe, control, target
    ):
        with patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(RuntimeError):
                chain.configure_app()
            probe.assert_called_once()
            os.environ["AGENTPIER_PI_KEY"] = "fixture-value"
            with self.assertRaises(RuntimeError):
                chain.configure_app()
            os.environ["AGENTPIER_LF_URL"] = "http://localhost"
            with self.assertRaises(RuntimeError):
                chain.configure_app()
            probe.assert_called_once()
            control.assert_not_called()

    def test_runtime_prepares_pi(self):
        bash = Path("scripts/prepare-runtime.sh").read_text()
        self.assertIn("runtime/pi/package-lock.json", bash)
        self.assertIn("npm ci", bash)
        self.assertIn(".local/pi", bash)
