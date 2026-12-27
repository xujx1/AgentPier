import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpier import hosting
from agentpier.dashboard import Dashboard
from agentpier.store import Store


class Platform(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.db = Store(self.home / "data.db")

    def test_picker(self):
        js = Path("agentpier/manage.js").read_text()
        self.assertTrue("/console/catalog" in js)
        self.assertFalse("本机工作区" in js or "本机演示" in js)
        self.assertFalse('id="alias"' in Path("agentpier/manage.html").read_text())

    def test_directory_pages(self):
        pages = [
            dict(
                data=[dict(name=n, latestVersion=4, productionVersion=1)],
                meta=dict(hasNextPage=i == 0),
            )
            for i, n in enumerate(["new-skill", "other"])
        ]
        with patch.object(hosting, "request", side_effect=pages) as fetch:
            items = hosting.directory(self.db)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0], dict(name="new-skill", latest=4, production=1))
        self.assertEqual(fetch.call_count, 2)

    def test_remote_history_ignores_deleted_numbers(self):
        def response(name, version, **kwargs):
            if version == 2:
                return None
            return dict(
                name=name,
                version=version,
                labels=["latest"] if version == 3 else [],
                commitMessage="AgentPier v1.3.0 sha256 " + "a" * 64
                if version == 3
                else None,
            )

        with patch.object(hosting, "request", side_effect=response):
            result = hosting.history(self.db, "demo", 3)
        self.assertEqual([r["remote"] for r in result["versions"]], [3, 1])
        self.assertEqual(result["versions"][0]["version"], "1.3.0")
        self.assertIsNone(result["before"])

    def test_gateway(self):
        secret = self.home / "gateway"
        secret.write_text("g" * 48)
        with patch.dict(
            "os.environ",
            dict(
                AGENTPIER_PLATFORM_ORIGIN="https://pier.example.org",
                AGENTPIER_GATEWAY_FILE=str(secret),
                AGENTPIER_LOCAL_DEMO="1",
            ),
        ):
            ui = Dashboard(self.home, 18787)
        self.assertFalse(ui.local_demo)
        headers = {
            "Host": "pier.example.org",
            "X-AgentPier-Console": "1",
            "Origin": ui.base,
        }
        self.assertFalse(ui.demo_request("GET", "/console/catalog", headers))
        headers["X-AgentPier-Gateway"] = "g" * 48
        self.assertTrue(ui.demo_request("GET", "/console/catalog", headers))
        self.assertFalse(
            ui.demo_request(
                "POST", "/tasks", dict(headers, Origin="https://other.example.org")
            )
        )
        self.assertFalse(
            ui.demo_request("GET", "/tasks", dict(headers, Host="127.0.0.1:18787"))
        )

    def test_platform_requires_https_and_gateway(self):
        for origin in [
            "http://pier.example.org",
            "https://pier.example.org/other",
            "https://pier.example.org",
        ]:
            with patch.dict(
                "os.environ", dict(AGENTPIER_PLATFORM_ORIGIN=origin), clear=True
            ):
                with self.assertRaises((OSError, ValueError)):
                    Dashboard(self.home, 18787)
