"""The upload adapter is deliberately limited to a project-local package or document."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


class Upload(unittest.TestCase):
    def test_tool(self):
        self.assertTrue((ROOT / "scripts/mcp.sh").exists(), "MCP upload entry missing")
        req = [
            dict(id=1, method="initialize", params={"protocolVersion": "2025-06-18"}),
            dict(method="notifications/initialized"),
            dict(id=2, method="tools/list"),
            dict(
                id=3,
                method="tools/call",
                params=dict(
                    name="upload_skill",
                    arguments=dict(version="1.0.0", directory="../bad"),
                ),
            ),
        ]
        payload = "".join(json.dumps(dict(r, jsonrpc="2.0")) + "\n" for r in req)
        p = subprocess.run(
            ["sh", "scripts/mcp.sh"],
            input=payload,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        init, listing, invalid = [
            json.loads(x)["result"] for x in p.stdout.splitlines()
        ]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in listing["tools"]], ["upload_skill"])
        self.assertTrue(invalid["isError"])

    def test_local_catalog(self):
        js = (ROOT / "agentpier/manage.js").read_text()
        self.assertFalse("api('/registry')" in js, "dashboard still calls Sites")
        self.assertTrue("upload_skill" in (ROOT / "agentpier/manage.html").read_text())

    def test_scope(self):
        self.assertTrue(
            (ROOT / "scripts/pier_mcp.py").exists(), "local adapter missing"
        )
        import tempfile

        import pier_mcp

        doc = (ROOT / "examples/atlas-answer/SKILL.md").read_text()
        with (
            tempfile.TemporaryDirectory(dir=ROOT) as d,
            patch.object(pier_mcp, "ROOT", Path(d)),
            patch.object(pier_mcp, "control", side_effect=RuntimeError) as send,
        ):
            (Path(d) / "skills").mkdir()
            (Path(d) / "skills/a").symlink_to(ROOT / "examples/atlas-answer")
            for args in [
                dict(directory="skills/a"),
                dict(directory="skills/../other"),
                dict(directory="/"),
                dict(markdown="bad"),
                dict(markdown=doc, directory="examples/atlas-answer"),
                dict(markdown=doc, extra=True),
            ]:
                self.assertTrue(
                    pier_mcp.upload(dict(version="1.2.3", **args))["isError"]
                )
            self.assertTrue(
                pier_mcp.upload(dict(version="latest", markdown=doc))["isError"]
            )
            send.assert_not_called()
            result = pier_mcp.upload(dict(version="1.2.3", markdown=doc))
            self.assertTrue(result["isError"])
            self.assertIn("Docker", result["content"][0]["text"])
            send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
