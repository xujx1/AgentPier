import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentpier.skills import imported, pack, publish  # noqa: E402
from agentpier.transport import exchange  # noqa: E402


class Chain(unittest.TestCase):
    def test_sites_identity_scoped_to_origin(self):
        site = "https://registry.example.org"
        env = dict(
            AGENTPIER_REGISTRY=site,
            AGENTPIER_REGISTRY_READ="viewer",
            AGENTPIER_REGISTRY_WRITE="publisher",
            AGENTPIER_SITES_TOKEN="synthetic",
            AGENTPIER_IMPORT_HOSTS="files.example.org",
        )
        raw = pack(ROOT / "examples/short-answer")
        sha = hashlib.sha256(raw).hexdigest()
        spec = dict(name="short-answer", version="1.0.0", sha256=sha)
        with (
            patch.dict(os.environ, env, clear=True),
            patch("http.client.HTTPSConnection") as cls,
            patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))]),
        ):
            conn = cls.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = raw
            self.assertEqual(imported(dict(spec, source="registry")), raw)
            headers = conn.request.call_args.kwargs["headers"]
            self.assertEqual(
                headers.get("OAI-Sites-Authorization"),
                "Bearer synthetic",
                "private registry requires service identity",
            )
            self.assertEqual(headers.get("Authorization"), "Bearer viewer")
            for url in (site + "/public", "https://files.example.org/abc"):
                with patch.dict(
                    os.environ,
                    {
                        "AGENTPIER_IMPORT_HOSTS": "files.example.org,registry.example.org"
                    },
                ):
                    imported(dict(spec, source="url", url=url))
                    self.assertNotIn(
                        "OAI-Sites-Authorization",
                        conn.request.call_args.kwargs["headers"],
                    )
            response.read.return_value = json.dumps({"sha256": sha}).encode()
            publish(raw, "1.0.0")
            self.assertEqual(
                conn.request.call_args.kwargs["headers"]["OAI-Sites-Authorization"],
                "Bearer synthetic",
            )
            exchange("GET", site + ".invalid/skills", "other")
            self.assertNotIn(
                "OAI-Sites-Authorization", conn.request.call_args.kwargs["headers"]
            )

    def test_container_bundle(self):
        self.assertTrue((ROOT / "compose.yaml").is_file(), "missing compose service")
        self.assertIn("127.0.0.1:", (ROOT / "compose.yaml").read_text())
        self.assertTrue((ROOT / "Dockerfile").is_file())
        self.assertTrue((ROOT / "sites/hosted.mjs").is_file())


if __name__ == "__main__":
    unittest.main()
