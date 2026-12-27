import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpier.dashboard import Dashboard
from agentpier.server import Server
from agentpier.store import Store


class Demo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.app = Server(Store(home / "data.db"),0,"test-admin","test-reader",{})
        self.app.temporal_address = "local-test"
        self.addCleanup(self.app.server_close)
        self.port = self.app.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        with patch.dict("os.environ",{"AGENTPIER_LOCAL_DEMO":"1"}):
            self.app.console = Dashboard(home,self.port)
        thread = threading.Thread(target=self.app.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(self.app.shutdown)
        self.headers = {"X-AgentPier-Console":"1","Sec-Fetch-Site":"same-origin"}

    def status(self,path="/tasks",method="GET",**headers):
        conn = http.client.HTTPConnection("127.0.0.1",self.port,timeout=5)
        try:
            conn.request(method,path,headers=headers)
            res = conn.getresponse()
            res.read()
            return res.status
        finally:
            conn.close()

    def test_demo_reads(self):
        self.assertEqual(self.status(**self.headers),200)
        self.assertEqual(self.status("/console/info",**self.headers),200)
        self.assertEqual(self.status(),401)
        self.assertEqual(self.status(Authorization="Bearer test-reader"),200)
        self.assertEqual(self.status(Host="untrusted.invalid",**self.headers),403)
        self.assertEqual(self.status(Origin="https://other.invalid",**self.headers),403)
        for site in ["cross-site","same-site","none"]:
            self.assertEqual(self.status(**{**self.headers,"Sec-Fetch-Site":site}),403)

    def test_demo_cannot_replace_external_credentials(self):
        for path in ["/tasks/"+("a"*32)+"/run", "/runner/local/claim",
                     "/import","/skills/demo/1.0.0","/console/unlock"]:
            self.assertIn(self.status(path,"POST",Origin=self.origin,**self.headers),(401,403))
        self.assertEqual(self.status("/tasks","POST",**self.headers),403)
        self.assertEqual(self.status("/tasks","POST",Origin="null",**self.headers),403)
        self.assertEqual(self.status("/tasks","POST",Origin=self.origin,**self.headers),400)
        self.assertEqual(self.status("/tasks","POST",Origin=self.origin,Authorization="Bearer test-reader",**self.headers),403)

    def test_not_enabled_outside_compose(self):
        with patch.dict("os.environ",{},clear=True):
            self.app.console=Dashboard(Path("."),self.port)
        self.assertIn(self.status(**self.headers),(401,403))
