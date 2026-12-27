import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_runtime import ROOT, archive, bundle

from agentpier.skills import inspect_zip
from agentpier.store import Store


class Edges(unittest.TestCase):
    def test_malformed_headers(self):
        for text in ["---\nname: x\nname: 'other'\n---\ntext", "---\nname: x\n---\n "]:
            with self.assertRaises(ValueError):
                inspect_zip(archive({"SKILL.md": text}))

    def test_expired_trace(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            s = Store(Path(tmp) / "db")
            s.upload("link-report", "1.0.0", bundle())
            t = s.deploy(dict(name="link-report", version="1.0.0", max_attempts=1))
            run = s.trigger(t["id"], {"url": "https://example.org"}, now=0)
            s.claim("local", now=0)
            s.tick(now=61)
            self.assertEqual(s.unobserved(), [run])
            s.observed(run, "off")
            self.assertEqual(s.unobserved(), [])

    def test_metadata_address(self):
        from agentpier.skills import download

        for addr in [
            "169.254.169.254",
            "::ffff:127.0.0.1",
            "64:ff9b::7f00:1",
            "100.64.0.1",
        ]:
            with (
                patch(
                    "socket.getaddrinfo",
                    return_value=[(None, None, None, None, (addr, 443))],
                ),
                patch(
                    "socket.create_connection",
                    side_effect=AssertionError("unexpected connection"),
                ),
            ):
                with self.assertRaises(ValueError):
                    download("https://example.org/z", {"example.org"})


class Spans(unittest.TestCase):
    def test_retry_spans(self):
        from unittest.mock import patch

        from agentpier.telemetry import observe

        cfg = {
            "AGENTPIER_LF_URL": "https://example.org",
            "AGENTPIER_LF_PROJECT": "lab",
            "AGENTPIER_LF_SECRET": "test",
        }
        run = {
            "id": "a" * 32,
            "created": 0,
            "started": 5,
            "ended": 6,
            "status": "succeeded",
            "attempt": 2,
            "attempts": [
                {"attempt": 1, "started": 1, "ended": 2, "status": "failed"},
                {"attempt": 2, "started": 5, "ended": 6, "status": "succeeded"},
            ],
        }
        with (
            patch.dict("os.environ", cfg, clear=True),
            patch("agentpier.telemetry.post", return_value={}) as post,
        ):
            self.assertEqual(observe(run), "sent")
            spans = post.call_args.args[1]["resourceSpans"][0]["scopeSpans"][0]["spans"]
            self.assertEqual(len(spans), 3)
            self.assertEqual(spans[1]["parentSpanId"], spans[0]["spanId"])
            self.assertEqual(spans[1]["status"]["code"], 2)
            self.assertEqual(spans[0]["startTimeUnixNano"], "0")


class RequestEdges(unittest.TestCase):
    def test_bad_authority(self):
        from agentpier.store import validate

        for url in ["https://[::1]oops", "https://%zz/", "https://a:", "http://x..org"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate({"url": url})

    def test_oversized_defaults(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            db = Store(Path(tmp) / "db")
            db.upload("link-report", "1.0.0", bundle())
            with self.assertRaises(ValueError):
                db.deploy(
                    {
                        "name": "link-report",
                        "version": "1.0.0",
                        "defaults": {"input": "a" * 65537},
                    }
                )


if __name__ == "__main__":
    unittest.main()
