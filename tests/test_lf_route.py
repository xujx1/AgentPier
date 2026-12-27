import os
import unittest
from unittest.mock import patch

from agentpier.transport import connection


class ObservationRoute(unittest.TestCase):
    def test_private_trace_tunnel_only_for_ingestion(self):
        base = "https://trace.example.org"
        with (
            patch.dict(
                os.environ,
                {"AGENTPIER_LF_URL": base, "AGENTPIER_LF_PROXY": "192.168.5.2:7897"},
                clear=True,
            ),
            patch("http.client.HTTPSConnection"),
        ):
            conn, _ = connection(base + "/api/public/otel/v1/traces")
            conn.set_tunnel.assert_called_once_with("trace.example.org", 443)
            conn.reset_mock()
            connection(base + "/v1/chat/completions")
            conn.set_tunnel.assert_not_called()
