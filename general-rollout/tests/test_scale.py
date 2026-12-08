import tempfile, unittest, threading, random, io, struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch, Mock
from core import ledger, trajectories, timing
from core.files import freeze, read, sha, encoded, write
from core.groups import case_stats, aggregate
from core.inventory import Inventory
from core.progress import Journal, Merge, Progress
from core.workers import pools
from benchmarks import adapter
from benchmarks._llm_judge import judge, TransportExhausted, judge_payload
from backends.batch import Batch


class Scale(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = ledger.Sample("aa", "1", 1)

    def test_compact(self):
        r = self.root
        freeze(r / "config.json", {})
        freeze(
            r / "schedule.json",
            dict(
                order=["aa", "x"],
                samples_per_case=8,
                samples_per_case_by_dataset={"x": 4},
            ),
        )
        ledger.check(r, r, [], dict(aa={"1": {}}, x={"2": {}}))
        self.assertEqual(len(read(r / "manifest.json")["cases"]), 2)
        rows = ledger.manifest(r, r)
        self.assertEqual(len(rows), 12)
        self.assertIs(rows[self.s], rows[ledger.Sample("aa", "1", 8)])
        m = read(r / "manifest.json")
        del m["schema"], m["cases"]
        m["rows"] = [dict(sample=vars(k), inputs=v) for k, v in rows.items()]
        write(r / "manifest.json", encoded(m), replace=True)
        write(r / "manifest.sha256", encoded(sha(encoded(m))), replace=True)
        self.assertEqual(ledger.manifest(r, r), rows)

    def test_sampling(self):
        aa = adapter("aa")[0]
        results = [aa.verdict(c) for c in "ABCD"]
        row = case_stats(results, aa.metrics, aa.passed)
        self.assertEqual(row["pass_at_k"], {"1": 0.25, "2": 0.5, "4": 1})
        self.assertEqual(row["metrics"]["score"], dict(mean=0, variance=0.5))
        other = case_stats(results + [None], aa.metrics, aa.passed)
        self.assertIsNone(aggregate({"x": row, "y": other}, aa.metrics)["pass_at_k"])

    def test_settlement_window(self):
        r = self.root
        freeze(r / "manifest.sha256", "identity")
        freeze(r / "config.json", {})
        samples = [ledger.Sample("aa", "1", i) for i in range(1, 25)]
        other = ledger.Sample("x", "1", 1)
        rows = dict.fromkeys([*samples, other], {})
        used = {("answer", s): "run" for s in rows}

        def restart():
            return Progress(r, rows, {"order": ["aa", "x"]}, {}, used)

        p = restart()
        self.assertIsNone(p.journal.stats("aa")["recent"]["rate"])
        p.isolate(other, {})
        for i, s in enumerate(reversed(samples[1:]), 1):
            if i in (1, 5, 10, 15, 21, 22):
                p.isolate(s, {})
                p.isolate(s, {})
            else:
                ledger.record_answer(
                    r,
                    s,
                    dict(run="r", session="s", task="t", execution="e"),
                    {},
                    "stop",
                )
                ledger.record_score(r, s, dict(score=0, label="wrong"))
                p.complete(s)
                p.complete(s)
            if i == 15:
                p.journal.checkpoint()
            if i == 21:
                p = restart()
                self.assertFalse(p.journal.stats("aa")["paused"])
        stats = restart().journal.stats("aa")
        self.assertEqual(stats["recent"], dict(isolated=5, settled=20, rate=0.25))
        self.assertEqual(stats["cumulative"], dict(isolated=6, settled=23, rate=6 / 23))
        self.assertTrue(stats["paused"])
        self.assertEqual(stats["last_trigger"]["sample"], vars(samples[2]))
        self.assertFalse(p.journal.stats("x")["paused"])
        report = ledger.summary(
            r, r, dict.fromkeys(["aa", "x"], {"score": (0, 1)}), rows=rows
        )
        self.assertEqual(report["isolation"]["aa"], stats)
        p.journal.hold("aa").unlink()
        resumed = restart().journal.stats("aa")
        self.assertFalse(resumed["paused"])
        self.assertEqual(resumed["last_trigger"], stats["last_trigger"])

        # G3 moves the isolated evidence aside before replaying the original.
        s = samples[2]
        (r / "quarantine" / s.path).rename(r / "reviewed")
        p = restart()
        self.assertIn(s, p.unfinished)
        ledger.record_answer(
            r, s, dict(run="r", session="s", task="t", execution="e"), {}, "stop"
        )
        ledger.record_score(r, s, dict(score=1, label="correct"))
        self.assertEqual(
            restart().journal.stats("aa")["cumulative"],
            dict(isolated=5, settled=23, rate=5 / 23),
        )

    def test_short_window_and_recovery(self):
        r = self.root
        freeze(r / "manifest.sha256", "identity")
        for w, n in [(0, 1), (2, 3), (2, True)]:
            with self.assertRaises(ValueError):
                Journal(r, dict(isolation_window=w, isolation_threshold=n))
        j = Journal(r)
        for i in range(1, 6):
            j.isolate(ledger.Sample("aa", "1", i), {})
            self.assertEqual(j.stats("aa")["paused"], i == 5)
        j.checkpoint()
        (r / "quarantine" / ledger.Sample("aa", "1", 5).path / "incident.json").unlink()
        j = Journal(r)
        self.assertTrue(j.stats("aa")["paused"])
        self.assertEqual(j.stats("aa")["recent"]["isolated"], 5)
        for i in range(6, 26):
            s = ledger.Sample("aa", "1", i)
            ledger.record_answer(
                r, s, dict(run="r", session="s", task="t", execution="e"), {}, "stop"
            )
            ledger.record_score(r, s, dict(score=0, label="wrong"))
            j.complete(s)
        stats = Journal(r).stats("aa")
        self.assertEqual(stats["recent"]["isolated"], 0)
        self.assertTrue(stats["paused"])
        self.assertEqual(len(stats["last_trigger"]["isolated"]), 5)

    def test_crash(self):
        r = self.root
        freeze(r / "manifest.sha256", "identity")
        rng = random.Random(17)
        j = Journal(r)
        for i in range(1, 51):
            s = ledger.Sample("aa", "1", i)
            ledger.record_answer(
                r, s, dict(run="r", session="s", task="t", execution="e"), {}, "stop"
            )
            ledger.record_score(r, s, dict(score=0, label="C"))
            j.complete(s)
            if rng.randrange(3) == 0:
                j.checkpoint()
            with j.file.open("ab") as f:
                f.write(b'{"partial":'[: rng.randrange(12)])
            j = Journal(r)
            self.assertEqual(len(j.scores), i)
        j.checkpoint()
        j.file.write_bytes(b"")
        with self.assertRaises(ValueError):
            Journal(r)

    def test_inventory(self):
        gate = threading.Event()
        rid = "00000000-0000-0000-0000-000000000001"

        def block():
            gate.wait(4)
            return []

        with (
            ThreadPoolExecutor(1) as pool,
            patch(
                "core.inventory.scan",
                side_effect=[
                    [],
                    [dict(runId=rid, status="RUNNING")],
                    OSError(),
                    OSError(),
                    OSError(),
                    [],
                    [],
                ],
            ) as scan,
        ):
            sample = Inventory(self.root, {"mode": "sample"}, pool)
            self.assertEqual(sample.blockers({}), [])
            scan.assert_not_called()
            inv = Inventory(self.root, {}, pool)
            for expected in ([rid], [rid], [rid], ["inventory_unavailable"], []):
                inv.next_scan = 0
                inv.blockers({})
                try:
                    inv.future.result()
                except OSError:
                    pass
                self.assertEqual(inv.blockers({}), expected)
            inv.future = pool.submit(block)
            try:
                self.assertEqual(inv.blockers({}), [])
            finally:
                gate.set()

    def test_transport(self):
        r = self.root
        ref = dict(template="{question}", question="q", answer="a")
        freeze(r / "placeholder", {})
        write(
            r / "0.request",
            sha(encoded(judge_payload("aa", ref, "x", "model"))).encode(),
        )

        def call():
            return judge(
                r,
                "aa",
                ref,
                "x",
                "model",
                dict(baseUrl="https://invalid.invalid", apiKey="private"),
                lambda: False,
                self.fail,
            )

        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = ConnectionResetError()
            with self.assertRaises(RuntimeError):
                call()
            for _ in range(2):
                with self.assertRaises(TransportExhausted):
                    call()
            self.assertEqual(opener.return_value.open.call_count, 2)
            self.assertEqual(read(r / "0.json")["transport"], "interrupted")

    def test_trajectory(self):
        root = dict(
            id="a",
            parent=None,
            sha256="a" * 64,
            contexts=[{"hash": "h"}],
            requests=[{"context": "h"}],
            messages=[
                dict(
                    role="assistant", content=[dict(type="toolCall", id="1", name="x")]
                ),
                dict(role="toolResult", toolCallId="1", toolName="x"),
            ],
        )
        child = dict(root, id="b", parent="a")
        trace = dict(sessions=[root, child], events={"p": "b" * 64})
        ref = trajectories.store(self.root, trace)
        self.assertEqual(trajectories.load(self.root, ref), trace)
        with self.assertRaises(ValueError):
            trajectories.load(self.root, dict(ref, sha256="0" * 64))
        child["parent"] = "missing"
        with self.assertRaises(ValueError):
            trajectories.validate(trace)
        child["parent"] = "a"
        root["messages"].pop()
        with self.assertRaises(ValueError):
            trajectories.validate(trace)

    def test_interrupted_suffix(self):
        calls = [dict(type="toolCall", id=str(i), name="x") for i in range(2)]
        result = dict(role="toolResult", toolCallId="0", toolName="x", isError=True)
        messages = [
            dict(role="assistant", content=calls),
            result,
            dict(role="assistant", stopReason="error", content=[]),
        ]
        session = dict(
            id="a",
            parent=None,
            sha256="a" * 64,
            contexts=[{"hash": "h"}],
            requests=[{"context": "h"}],
            messages=messages,
        )
        trace = dict(sessions=[session], events={"p": "b" * 64}, interrupted=True)
        trajectories.validate(trace)
        self.assertEqual(session["unexecuted_at_stop"], ["1"])
        with self.assertRaises(ValueError):
            trajectories.validate(dict(trace, interrupted=False))
        result["toolCallId"] = "1"
        with self.assertRaises(ValueError):
            trajectories.validate(trace)
        result["toolCallId"] = "0"
        messages[-1]["stopReason"] = "stop"
        with self.assertRaises(ValueError):
            trajectories.validate(trace)

    def test_batch(self):
        stop = threading.Event()
        with pools(dict(judge_workers=1)) as p:
            p["judge"].submit(stop.wait, 4)
            try:
                self.assertEqual(p["fast_grade"].submit(int, "1").result(timeout=1), 1)
            finally:
                stop.set()
        batch = Batch(4)
        send = Mock(side_effect=lambda items: items)
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(
                list(pool.map(lambda i: batch.call(i, send), range(4))), list(range(4))
            )
        self.assertEqual(send.call_count, 1)
        merge = Merge(dict(max_batch=2))
        with patch("core.progress.time.monotonic", side_effect=[0, 11]):
            self.assertEqual(merge.batches("x", [1], False, False), [])
            self.assertEqual(merge.batches("x", [1, 2, 3], False, False), [[1, 2], [3]])

    def test_select(self):
        rng = random.Random(42)
        for n in (1, 2, 101, 10000):
            data = sorted(rng.random() for _ in range(n))
            stream = io.BytesIO(b"".join(struct.pack(">d", v) for v in data))
            self.assertEqual(timing.select(stream, n // 2), data[n // 2])

    def test_discovery(self):
        import benchmarks, sys
        from benchmarks._llm_judge import verdict

        folder = self.root / "synthetic"
        folder.mkdir()
        (folder / "lock.json").write_text("{}")
        (folder / "__init__.py").write_text(
            "backend='dind'\ndef verdict(content):return {'score':int(content)}\n"
        )
        with (
            patch.object(benchmarks, "__file__", str(self.root / "__init__.py")),
            patch.object(benchmarks, "__path__", [str(self.root)]),
        ):
            try:
                self.assertEqual(adapter("synthetic")[2], "dind")
                self.assertEqual(verdict("synthetic", "1"), {"score": 1})
                with self.assertRaises(ValueError):
                    adapter("../synthetic")
            finally:
                sys.modules.pop("benchmarks.synthetic", None)

    def test_config_and_errors(self):
        from backends import abra, analysis_host
        from core.errors import public, RolloutError

        model = dict(id="same", maxTokens=4096, thinkingLevelMap={"max": "max"})
        c = dict(
            owner="other",
            tenant="tenant",
            analysis=dict(mount="/different"),
            thinking_map={"medium": "medium"},
            resources=dict(cpuMillis=6000, memoryMiB=16384),
        )
        self.assertEqual(analysis_host.sessions(c), "/different/tenant/other/sessions")
        with patch.object(abra, "provider", return_value=dict(models=[model])):
            m = abra.entry(c, dict(thinking_by_dataset={"x": "medium"}), "x")
            self.assertEqual(m["thinkingLevelMap"], {"medium": "medium"})
            self.assertEqual(abra.resources(c, "x")["cpuMillis"], 6000)
            with self.assertRaises(ValueError):
                abra.entry(c, dict(thinking_by_dataset={"x": "off"}), "x")
        self.assertNotIn("secret", public(ValueError("https://secret@host")))
        self.assertIn(
            "mode", public(RolloutError("invalid_config", "preflight", field="mode"))
        )
        with self.assertRaises(ValueError):
            RolloutError("secret", "preflight")

    def test_service_boundary(self):
        from core.quota import Quota

        a = Quota(self.root, "joint", dict(apiKey="one"))
        b = Quota(self.root, "joint", dict(apiKey="two"))
        c = Quota(self.root, "independent", dict(apiKey="three"))
        for key in ("a", "a", "b"):
            a.auth_failure(key)
        self.assertFalse(b.paused())
        a.auth_failure("c")
        self.assertTrue(b.paused())
        self.assertFalse(c.paused())

    def test_same_model_profiles(self):
        from configs.service import model_config

        private = self.root
        (private / "llm").mkdir(mode=0o700)
        write(
            private / "llm/service.env", b"url=https://invalid.invalid\ntoken=fixture\n"
        )
        specs = private / "models.json"
        freeze(
            specs,
            dict(
                providers={
                    p: dict(models=[dict(id="same", maxTokens=n)])
                    for p, n in (("a", 1), ("b", 2))
                }
            ),
        )
        with self.assertRaises(ValueError):
            model_config("service", "same", private, specs)
        self.assertEqual(
            model_config("service", "same", private, specs, "b")["providers"][
                "service"
            ]["models"][0]["maxTokens"],
            2,
        )
