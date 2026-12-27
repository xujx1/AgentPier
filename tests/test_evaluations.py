"""Regression tests for immutable execution and score evidence. No external services."""

import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentpier.skills import Conflict
from agentpier.store import Store


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        from agentpier import experiments as ev

        self.ev = ev
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name) / "test.db")
        self.e = ev.Evaluations(self.db)
        self.samples = [
            dict(
                input={"url": "https://example.org/" + str(i), "input": i},
                expectedOutput="Paris",
                critical=i == 0,
            )
            for i in range(5)
        ]
        self.versions = [
            dict(name="test", remote=i + 1, sha256=str(i) * 64, version=f"1.0.{i}")
            for i in range(2)
        ]

    def test_scoring(self):
        s = self.ev.score
        self.assertEqual(s("  PaRis  ", "PARIS", "text"), 1)
        self.assertEqual(s('{"a":1}', {"a": 1}, "json"), 1)
        self.assertEqual(s({"a": True}, {"a": 1}, "json"), 0)
        self.assertEqual(s("Parisian", "Paris"), 0)
        self.assertIsNone(s("Paris", None))
        self.assertIsNone(s("not json", {}, "json"))
        self.assertEqual(s("PARIS!", "Paris"), 1)
        with self.assertRaises(ValueError):
            self.ev.snapshot(self.samples * 2)
        with self.assertRaises(ValueError):
            self.ev.snapshot([])
        self.assertNotEqual(
            self.ev.snapshot(self.samples), self.ev.snapshot(self.samples[:3])
        )

    def test_budget_survives_crash_race_and_new_request_key(self):
        a = self.ev.fingerprint([self.versions, self.samples, "model", "dest"])
        with ThreadPoolExecutor(max_workers=6) as pool:
            taken = list(pool.map(lambda _: self.e.reserve(a, 0, 0), range(12)))
        self.assertEqual(sum(taken), 1)
        fresh = self.ev.Evaluations(self.db)
        self.assertFalse(fresh.reserve(a, 0, 0))
        self.assertEqual(
            sum(fresh.reserve(a, x, y) for x in range(2) for y in range(5)), 9
        )

    def test_grant_frozen(self):
        manifest = dict(
            targets=self.versions,
            items=self.samples,
            model="m",
            endpoint="a",
            project="p",
        )
        self.e.grant(manifest)
        self.e.authorize(manifest)
        for k in manifest:
            changed = copy.deepcopy(manifest)
            if k == "targets":
                changed[k][0]["sha256"] = "x"
            elif k == "items":
                changed[k][0]["input"]["input"] = "x"
            else:
                changed[k] = "other"
            with self.assertRaises(Conflict):
                self.e.authorize(changed)

    def test_identity_and_replay(self):
        ev = self.ev
        identity = dict(
            project="abc",
            trace="a" * 32,
            span="b" * 16,
            target=self.versions[0],
            dataset="s1",
            rule="word",
            revision="r1",
            item="q",
            source="experiment",
            experiment="x",
        )
        event = ev.event(identity, 1)
        self.assertEqual(ev.event(identity, 1)["id"], event["id"])
        row = dict(
            event,
            projectId="abc",
            subject=dict(
                kind="observation", id=identity["span"], traceId=identity["trace"]
            ),
            timestamp="2026-12-26T12:00:00Z",
        )
        self.assertTrue(ev.valid_score(row, event))
        for k in identity:
            self.assertFalse(
                ev.valid_score(row, ev.event(dict(identity, **{k: "other"}), 1))
            )
        for k, v in [
            ("name", "other"),
            ("projectId", "other"),
            ("source", "ANNOTATION"),
            ("metadata", {}),
            ("value", 0),
            ("subject", {}),
        ]:
            self.assertFalse(ev.valid_score(dict(row, **{k: v}), event))

    def test_binding_time_and_isolation(self):
        e = self.e
        ds = e.save_dataset("first", self.samples)
        ds2 = e.save_dataset(
            "second", [dict(r, expectedOutput="London") for r in self.samples]
        )
        e.bind(self.versions[0], ds, "word", True, now=10)
        e.bind(self.versions[0], ds, "word", False, now=20)
        e.bind(self.versions[1], ds2, "word", True, now=10)
        r = dict(
            self.versions[0],
            input=self.samples[0]["input"],
            result={"text": "Paris"},
            ended=11,
            status="succeeded",
        )
        self.assertEqual(e.match(r)[0]["value"], 1)
        for t in [9, 20, 21]:
            self.assertFalse(e.match(dict(r, ended=t)))
        self.assertEqual(e.match(dict(r, **self.versions[1]))[0]["value"], 0)
        self.assertEqual(e.match(dict(r, input={}))[0]["reason"], "unmatched")
        self.assertEqual(e.match(dict(r, status="failed"))[0]["reason"], "failed")
        self.assertFalse(e.match(dict(r, sha256="different")))

    def test_evidence_recheck(self):
        evidence = [
            dict(
                index=i,
                side=j,
                output="Paris",
                value=1,
                verified=True,
                trace=("%032x" % (j * 5 + i + 1)),
            )
            for j in range(2)
            for i in range(5)
        ]

        def check(data):
            return self.ev.assess(data, self.samples, "word")["eligible"]

        self.assertTrue(check(evidence))
        self.assertFalse(check(evidence[:-1]))
        for change in [
            dict(verified=False),
            dict(value=0),
            dict(output="Lyon"),
            dict(trace=evidence[1]["trace"]),
            dict(side=1),
        ]:
            self.assertFalse(check([dict(evidence[0], **change)] + evidence[1:]))

    def test_cloud_transport_and_partial_receipts(self):
        from agentpier.eval_cloud import Cloud

        c = Cloud()
        pages = [
            dict(data=[{"id": "1"}], meta={"cursor": "c"}),
            dict(data=[{"id": "2"}], meta={}),
        ]
        with patch.object(c, "request", side_effect=pages):
            self.assertEqual(len(c.list("v3/scores")), 2)
        with patch.object(c, "request", return_value=pages[0]):
            with self.assertRaises(ValueError):
                c.list("v3/scores")
        with patch.object(c, "request", return_value={"accepted": 0, "rejected": 1}):
            with self.assertRaises(ValueError):
                c.write_score({"id": "x"})
        with self.assertRaises(ValueError):
            c.request("other")

    def test_cloud_ambiguous_send_reconciles(self):
        from agentpier.eval_cloud import Platform

        p = Platform(self.db)
        with patch.dict("os.environ", AGENTPIER_LF_PROJECT="proj"):
            ident = dict(
                project="proj",
                span="f" * 16,
                trace="a" * 32,
                source="experiment",
                target=self.versions[0],
                revision="r1",
                dataset="abc",
                rule="word",
            )
            with patch.object(p.cloud, "write_score", side_effect=TimeoutError) as send:
                with self.assertRaises(TimeoutError):
                    p.send(ident, 1)
                p.send(ident, 1)
                self.assertEqual(send.call_count, 1)
            evt = list(p.all("score").values())[0]["event"]
            row = dict(
                evt,
                subject={
                    "id": ident["span"],
                    "kind": "observation",
                    "traceId": ident["trace"],
                },
                projectId="proj",
            )
            with patch.object(p.cloud, "list", return_value=[row]):
                p.refresh()
            self.assertTrue(p.get("score", evt["id"])["verified"])
            with patch.object(p.cloud, "list", return_value=[]):
                p.refresh()
            self.assertFalse(p.get("score", evt["id"])["verified"])

    def test_unapproved_external_requests(self):
        from agentpier.eval_cloud import Platform

        p = Platform(self.db)
        for payload in [
            dict(action="decide", actor="admin"),
            dict(action="start", id="no"),
            dict(action="grant"),
        ]:
            with self.assertRaises((ValueError, KeyError)):
                p.action(payload)
        with self.assertRaises(ValueError):
            self.db._enqueue(
                None,
                "task",
                dict(url="https://example.org", agentpier_pi=True),
                0,
                "http",
            )

    def test_remote_output_mismatch(self):
        from agentpier.eval_cloud import valid_observation

        record = dict(
            span="a", trace="b", experiment="e", output="Paris", binding="expected"
        )
        ds = dict(
            cloud=dict(id="d", refs=[dict(id="i", version="2026-12-26T00:00:00.000Z")]),
            items=self.samples,
        )
        row = dict(
            id="a",
            traceId="b",
            experimentId="e",
            experimentItemId="i",
            experimentDatasetId="d",
            experimentItemVersion=ds["cloud"]["refs"][0]["version"],
            input=self.samples[0]["input"],
            output="Paris",
            expectedOutput="Paris",
            metadata={"binding": "expected"},
        )
        self.assertTrue(valid_observation(record, row, ds, 0))
        wire = dict(
            row,
            **{
                k: self.ev.encode(row[k]) for k in ("input", "output", "expectedOutput")
            },
        )
        self.assertTrue(valid_observation(record, wire, ds, 0))
        self.assertFalse(valid_observation(record, dict(wire, output='"Lyon"'), ds, 0))
        for k in (
            "id",
            "traceId",
            "experimentItemId",
            "experimentId",
            "experimentDatasetId",
            "output",
            "metadata",
            "expectedOutput",
        ):
            self.assertFalse(
                valid_observation(record, dict(row, **{k: "different"}), ds, 0)
            )

    def test_console_has_real_data_route(self):
        js = Path("agentpier/manage.eval.js").read_text()
        for name in (
            "/console/evaluation",
            "评分趋势",
            "发布审核",
            "数据集",
            "评估设置",
            "对照实验",
        ):
            self.assertIn(name, js)
        self.assertNotIn("示例数据", js)
        self.assertNotIn("Paris", js)

    def test_reserved_defaults_and_conflicting_scores(self):
        with self.assertRaises(ValueError):
            self.db.deploy(
                dict(name="test", version="1.0.0", defaults={"agentpier_pi": True})
            )
        from agentpier.eval_cloud import Platform

        p = Platform(self.db)
        with patch.dict("os.environ", AGENTPIER_LF_PROJECT="proj"):
            ident = dict(
                project="proj",
                span="f" * 16,
                trace="a" * 32,
                source="experiment",
                target=self.versions[0],
                revision="r1",
                dataset="abc",
                rule="word",
            )
            with patch.object(p.cloud, "write_score"):
                p.send(ident, 1)
            evt = list(p.all("score").values())[0]["event"]
            row = dict(
                evt,
                subject={
                    "id": ident["span"],
                    "kind": "observation",
                    "traceId": ident["trace"],
                },
                projectId="proj",
            )
            for changed in [{"value": True}, {"timestamp": "invalid"}]:
                self.assertFalse(self.ev.valid_score(dict(row, **changed), evt))
            with patch.object(
                p.cloud, "list", return_value=[row, dict(row, id="other", value=0)]
            ):
                p.refresh()
            self.assertFalse(p.get("score", evt["id"])["verified"])

    @patch.dict(
        "os.environ",
        AGENTPIER_LF_PROJECT="proj",
        AGENTPIER_LF_URL="https://example.org",
        AGENTPIER_PI_URL="https://example.org/model",
    )
    def test_isolated_full_batch(self):
        import io
        import zipfile

        from agentpier import hosting
        from agentpier.eval_cloud import Platform

        p = Platform(self.db)
        versions = []
        for i in (1, 2):
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, "w") as z:
                z.writestr(
                    "SKILL.md",
                    "---\nname: test\ndescription: test\n---\nAnswer " + str(i),
                )
            versions.append(
                self.db.upload("test", f"1.0.{i}", raw.getvalue(), remote=i)
            )
        meta = dict(
            id="ds",
            refs=[
                dict(id=str(i), version="2026-12-27T00:00:00.000Z") for i in range(5)
            ],
        )
        ds = p.save_dataset("test", self.samples, meta)
        m = p.manifest(ds, versions, "word")
        key = p.grant(m)
        scores = []
        spans = []

        def observe(m, r):
            j = r["side"]
            i = r["index"]
            spans.append(
                dict(
                    experimentId=r["experiment"],
                    experimentItemId=str(i),
                    experimentDatasetId="ds",
                    experimentItemVersion=meta["refs"][i]["version"],
                    input=self.samples[i]["input"],
                    output=r["output"],
                    traceId=r["trace"],
                    id=r["span"],
                    metadata=dict(binding=r["binding"]),
                    expectedOutput="Paris",
                    experimentMetadata=dict(
                        manifest=key, skill="test", version=str(j + 1), model=m["model"]
                    ),
                )
            )

        def write(evt):
            scores.append(
                dict(
                    evt,
                    projectId="proj",
                    subject=dict(
                        id=evt["observationId"],
                        traceId=evt["traceId"],
                        kind="observation",
                    ),
                )
            )

        def read(path, **kw):
            if path == "v3/scores":
                return scores
            return [s for s in spans if s["experimentId"] == kw["experimentId"]]

        with patch.object(hosting, "pull"), patch.object(
            p.cloud, "load", return_value=(self.samples, meta)
        ), patch.object(p.cloud, "list", side_effect=read), patch.object(
            p.cloud, "observe", side_effect=observe
        ), patch.object(
            p.cloud, "write_score", side_effect=write
        ), patch(
            "agentpier.runner.run_pi",
            return_value=dict(text="Paris.", reads=0, turns=1),
        ) as run:
            p.execute(key)
            p.execute(key)
            self.assertEqual((run.call_count, len(scores), len(spans)), (10, 10, 10))
            result = p.verify(key)
            self.assertTrue(result["eligible"])
            submit = dict(action="submit", id=key, digest=result["digest"])
            for field in ["version", "model", "skill", "manifest"]:
                saved = spans[0]["experimentMetadata"][field]
                spans[0]["experimentMetadata"][field] = "changed"
                with self.assertRaises(Conflict):
                    p.action(submit)
                spans[0]["experimentMetadata"][field] = saved
            p.action(submit)
            with self.assertRaises(Conflict):
                p.action(submit)
            decision = dict(
                submit,
                action="decide",
                decision="approved",
                reason="checked",
                actor="fake",
            )
            with self.assertRaises(ValueError):
                p.action(decision)
            missing = scores.pop()
            with self.assertRaises(Conflict):
                p.action(decision, "reviewer")
            scores.append(missing)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [
                    pool.submit(p.action, decision, "reviewer") for _ in range(2)
                ]
                self.assertEqual(sum(f.exception() is None for f in results), 1)
            self.assertEqual(p.get("decision", key)["reviewer"], "reviewer")

    @patch.dict(
        "os.environ",
        AGENTPIER_LF_PROJECT="proj",
        AGENTPIER_LF_SECRET="fixture",
        AGENTPIER_LF_URL="https://example.org",
    )
    def test_async_receipt(self):
        from unittest.mock import MagicMock

        from agentpier.eval_cloud import Cloud

        conn = MagicMock()
        res = conn.getresponse.return_value
        res.status = 202
        res.read.return_value = b'{"message":"accepted"}'
        with patch(
            "agentpier.eval_cloud.connection", return_value=(conn, "/api/public/scores")
        ):
            Cloud().write_score({"id": "test"})
            res.status = 207
            with self.assertRaises(ValueError):
                Cloud().write_score({"id": "test"})

    @patch.dict("os.environ",AGENTPIER_LF_PROJECT="proj",AGENTPIER_LF_URL="https://example.org")
    def test_online_completion_to_score(self):
        import io
        import zipfile

        from agentpier.eval_cloud import Platform
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,"w") as z:
            z.writestr("SKILL.md","---\nname: demo\ndescription: demo\n---\nAnswer")
        target=self.db.upload("demo","1.0.0",raw.getvalue(),remote=8)
        task=self.db.deploy(target)["id"]
        p=Platform(self.db)
        ds=p.save_dataset("synthetic",self.samples)
        completed=[]
        def finish(t,inp):
            rid=self.db.trigger(t,inp)
            lease=self.db.claim('local')['lease']
            self.db.finish(rid,lease,result={"text":"Paris."})
            self.db.observed(rid,"sent")
            return rid
        def deliver(evt):
            completed.append(dict(evt,projectId="proj",subject={"kind":"observation","id":evt["observationId"],"traceId":evt["traceId"]}))
        finish(task,self.samples[0]["input"])
        binding=dict(action="bind",target=target,enabled=True,tasks=[task],rule="word",dataset=ds)
        p.action(binding)
        rid=finish(task,self.samples[0]["input"])
        other=self.db.deploy(target)["id"]
        finish(other,self.samples[0]["input"])
        finish(task,dict(url="https://example.org/absent"))
        p.action(dict(binding,enabled=False))
        finish(task,self.samples[0]["input"])
        with patch.object(p.cloud,"write_score",side_effect=deliver),patch.object(p.cloud,"list",return_value=completed):
            p.scan()
            p.scan()
        self.assertEqual([r['traceId'] for r in completed],[rid])
        self.assertNotIn('input',completed[0])
        self.assertEqual([r["reason"] for r in p.state()["skipped"]],["unmatched"])
        self.assertTrue(p.state()["scores"][0]["verified"])
        self.assertEqual(p.state()["scores"][0]["source"],"online")
