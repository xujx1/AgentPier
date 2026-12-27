"""The private registry alone may use the selected local HTTP CONNECT endpoint."""

import hashlib
import os
from unittest import TestCase, main
from unittest.mock import patch

from live_registry import ROOT

from agentpier.skills import imported, pack
from agentpier.transport import connection, exchange


class SiteRoute(TestCase):
    def test_private_route(self):
        base = "https://demo.example.org"
        data = pack(ROOT / "examples" / "atlas-answer")
        env = dict(
            AGENTPIER_REGISTRY=base,
            AGENTPIER_REGISTRY_READ="reader",
            AGENTPIER_SITES_TOKEN="test",
            AGENTPIER_SITES_PROXY="127.0.0.1:7897",
        )
        with (
            patch.dict(os.environ, env, clear=True),
            patch("http.client.HTTPSConnection") as create,
        ):
            conn = create.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = data
            exchange("GET", base + "/skills", "reader")
            conn.set_tunnel.assert_called_once_with("demo.example.org", 443)
            self.assertEqual(create.call_args.args[:2], ("127.0.0.1", 7897))
            conn.reset_mock()
            self.assertEqual(
                imported(
                    dict(
                        source="registry",
                        name="atlas-answer",
                        version="1.0.0",
                        sha256=hashlib.sha256(data).hexdigest(),
                    )
                ),
                data,
            )
            conn.set_tunnel.assert_called_once_with("demo.example.org", 443)
            conn.reset_mock()
            connection("https://elsewhere.example.org/skills")
            conn.set_tunnel.assert_not_called()
            os.environ["AGENTPIER_SITES_PROXY"] = "https://user@other.example.org"
            with self.assertRaises(ValueError):
                exchange("GET", base + "/skills", "reader")


if __name__ == "__main__":
    main()
