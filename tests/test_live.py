import hashlib
import io
import os
import unittest
import zipfile
from unittest.mock import patch

from agentpier import skills


class LiveEdges(unittest.TestCase):
    def test_remote_markdown(self):
        data = b"---\nname: example\ndescription: Describe.\n---\nOnly summarize."
        spec = dict(
            source="github",
            url="https://github.com/org/demo",
            commit="a" * 40,
            name="example",
            version="1.0.0",
            format="markdown",
            path="docs/SKILL.md",
            sha256=hashlib.sha256(data).hexdigest(),
        )
        with patch("agentpier.skills.fetch_public", return_value=data) as fetch:
            first = skills.imported(spec)
            self.assertEqual(first, skills.imported(spec))
            self.assertEqual(zipfile.ZipFile(io.BytesIO(first)).read("SKILL.md"), data)
            self.assertEqual(
                fetch.call_args.args[0],
                "https://raw.githubusercontent.com/org/demo/"
                + spec["commit"]
                + "/docs/SKILL.md",
            )
            self.assertIsNone(fetch.call_args.args[-1])
            with self.assertRaises(ValueError):
                skills.imported(dict(spec, sha256="0" * 64))
            for path in [
                "../SKILL.md",
                "docs/%2e%2e/SKILL.md",
                "/SKILL.md",
                "docs/bad.md",
            ]:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    skills.imported(dict(spec, path=path))

    def test_trusted_endpoints(self):
        from agentpier.transport import connection

        for url in [
            "http://127.0.0.1.evil:1234",
            "http://localhost:8080",
            "http://10.0.0.1:80",
            "http://127.0.0.1:8989@other.invalid",
            "http://[::1]:80",
            "http://127.0.0.1:0",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                connection(url)
        with patch.dict(
            os.environ, {"AGENTPIER_IMPORT_HOSTS": "127.0.0.1"}, clear=True
        ):
            with self.assertRaises(ValueError):
                skills.download("http://127.0.0.1:8888", {"127.0.0.1"})

    def test_no_download_redirect(self):
        with (
            patch("agentpier.skills.http.client.HTTPSConnection") as mocked,
            patch(
                "socket.getaddrinfo",
                return_value=[(None, None, None, None, ("1.1.1.1", 443))],
            ),
        ):
            mocked.return_value.getresponse.return_value.status = 302
            with self.assertRaises(ValueError):
                skills.download("https://example.org/test", {"example.org"})
            self.assertEqual(mocked.return_value.request.call_count, 1)
