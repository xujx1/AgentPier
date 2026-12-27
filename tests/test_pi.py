import io
import unittest
import zipfile
from pathlib import Path

from agentpier.store import digest


class PiTests(unittest.TestCase):
    def test_reference(self):
        from agentpier.runner import pi_payload

        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("SKILL.md", "---\nname: demo\ndescription: demo\n---\nread note")
            z.writestr("notes/demo.txt", "marker")
        raw = out.getvalue()
        arg = pi_payload(raw, digest(raw), {"url": "https://example.org"})
        self.assertEqual(arg["files"], {"notes/demo.txt": "marker"})
        with self.assertRaises(ValueError):
            pi_payload(raw, "0" * 64, {})

    def test_score(self):
        from agentpier.experiments import gate, score

        self.assertEqual(score("Paris.", "Paris"), 1)
        self.assertEqual(score("Parisian", "Paris"), 0)
        self.assertEqual(score("PARIS", "Paris"), 1)
        for a, b, expected in [
            ([1] * 5, [1, 1, 1, 1, 0], False),
            ([1, 1, 1, 1, 0], [1, 1, 1, 1, 0], True),
            ([1, 1, 1, 1, 0], [0, 1, 1, 1, 1], False),
            ([0] * 5, [1, 1, 1, 0, 0], False),
            ([1] * 5, [1] * 4, False),
            ([1] * 5, [1, 1, 1, 1, None], False),
        ]:
            self.assertEqual(gate(a, b)["eligible"], expected)

    def test_aggregate(self):
        from agentpier.experiments import METRIC, summarize

        rows = [
            dict(
                traceId=("a" if i == 0 else "b") * 32,
                name=METRIC,
                value=i,
                source="API",
                timestamp=f"2026-12-26T12:00:0{i}Z",
            )
            for i in range(2)
        ]
        result = summarize(
            rows
            + rows
            + [
                dict(rows[1], name="other"),
                dict(rows[1], source="ANNOTATION"),
                dict(rows[1], traceId="c" * 32),
            ],
            {"a" * 32, "b" * 32},
        )
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["mean"], 0.5)
        self.assertEqual(result["latest"], 1)
        self.assertEqual(summarize(rows, set())["count"], 0)

    def test_no_fake_engine(self):
        body = Path("agentpier/pi.mjs").read_text()
        self.assertIn("AgentHarness.create", body)
        self.assertNotIn("createBashTool", body)
        self.assertIn("read_file", body)
