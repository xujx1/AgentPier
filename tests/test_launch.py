"""Docker demo opens the same loopback URL as a direct visit."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import chain


class Launch(unittest.TestCase):
    def test_open_console(self):
        opened = []
        with patch.dict("os.environ", {"AGENTPIER_PORT":"18787"}), patch.object(
            chain, "control", side_effect=AssertionError("unnecessary ticket")
        ):
            chain.open_console(lambda url: opened.append(url) or True)
        self.assertEqual(opened, ["http://127.0.0.1:18787/"])

    def test_no_login_page(self):
        folder = Path(__file__).resolve().parents[1] / "agentpier"
        page = (folder/"manage.html").read_text()
        self.assertNotIn('id="locked"', page)
        self.assertNotIn('__SESSION__',page)
        self.assertNotIn('sessionStorage.getItem', (folder/"manage.js").read_text())
