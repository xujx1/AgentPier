import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_runtime import archive, bundle

from agentpier.stack import Console


class Operator(unittest.TestCase):
    def test_unlock_rotates_and_expires(self):
        with (
            tempfile.TemporaryDirectory(dir=".") as home,
            patch("time.monotonic", return_value=0) as now,
        ):
            ui = Console(Path(home))
            ui.launch("http://127.0.0.1:8787", False)
            code = ("code=" + ui.exchange_key).encode()
            first = ui.unlock(code)
            self.assertTrue(ui.authorized(first))
            self.assertFalse(ui.unlock(code))
            now.return_value = 3601
            self.assertFalse(ui.authorized(first))
            self.assertTrue(
                ui.authorized(ui.unlock(("code=" + ui.exchange_key).encode()))
            )

    def test_mode_not_inferred_from_name(self):
        with tempfile.TemporaryDirectory(dir=".") as home:
            ui = Console(Path(home))
            self.assertEqual(ui.mode(bundle()), "parse")
            self.assertEqual(
                ui.mode(
                    archive({"SKILL.md": "---\nname: link-report\n---\nUse model."})
                ),
                "model",
            )
