import json, tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch, Mock
from core import controller as ctl, ledger, archive, reconcile
from core.files import read, freeze, sha, encoded, write
from core.prepare import BASE, dependencies
from backends import abra
from backends.audit import audit, fingerprint
from benchmarks import adapter


class Run(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "experiment"
        self.c = dict(
            owner="owner",
            tenant="tenant",
            commit="a" * 40,
            image="image",
            revision="revision",
            slots=1,
            service="fixture",
            model="test",
            quota="test",
        )
        self.model = dict(
            id="test",
            maxTokens=131072,
            contextWindow=400000,
            thinkingLevelMap={"max": "max"},
        )
        self.provider = dict(
            apiKey="private-fixture",
            baseUrl="https://invalid.invalid",
            models=[self.model],
        )
        self.clear = dict(env={"A": None}, secretEnv={"B": None})
        self.q = Mock()
        self.q.paused.return_value = False
        for name, value in [
            ("core.archive.PRIVATE", Path(tmp.name) / "private"),
            ("backends.abra.provider", lambda c, *, sandbox=False: self.provider),
            ("core.controller.quota", lambda c: self.q),
            ("backends.abra.preflight", lambda c: self.clear),
            ("core.controller.activity", lambda *a: None),
        ]:
            p = patch(name, value)
            p.start()
            self.addCleanup(p.stop)
        freeze(self.root / "config.json", self.c)
        freeze(
            self.root / "schedule.json",
            dict(order=["gpqa_diamond"], samples_per_case=2),
        )
        self.spec = dict(
            execution_env="local",
            instance_id="1",
            mode="solve",
            artifact_mode="final_message",
            prompt_sha256=sha(b"fixture"),
            tools=[],
        )
        self.files = {
            "instruction.md": b"fixture",
            "task_spec.json": encoded(self.spec),
        }
        ref = encoded(dict(gold="A"))
        dest = archive.material(self.root, ledger.Sample("gpqa_diamond", "1", 1))
        write(dest / "reference.json", ref)
        for n, v in self.files.items():
            write(dest / "inputs" / n, v)
        cases = {
            "gpqa_diamond": {
                "1": dict(
                    backend="local",
                    reference=sha(ref),
                    files={n: sha(v) for n, v in self.files.items()},
                )
            }
        }
        ledger.check(self.root, BASE, dependencies(cases), cases)
        self.rows = ledger.manifest(self.root, BASE)

    def test_storage_is_bound_to_dind_solve_and_verify(self):
        cfg = dict(
            self.c,
            resources=dict(ephemeralStorageGiB=100),
            resources_by_dataset={"test": dict(ephemeralStorageGiB=160)},
        )
        for backend, verify in (
            ("local", False),
            ("fc", False),
            ("dind", False),
            ("dind", True),
        ):
            folder = self.root / (backend + str(verify))
            spec = dict(
                self.spec, execution_env=backend, mode="verify" if verify else "solve"
            )
            path = folder / "task_spec.json"
            freeze(path, spec)
            inputs = {"sample": (folder, {path.name: sha(path.read_bytes())})}
            with patch.object(abra, "private_text", return_value="fixture"):
                body = json.loads(
                    abra.payload(cfg, {}, self.clear, "test", backend, inputs, verify)
                )
            if backend == "dind":
                self.assertTrue(body["config"]["dind"])
                self.assertEqual(
                    body["config"]["resources"], dict(abra.VM, ephemeralStorageGiB=160)
                )
            else:
                self.assertNotIn("resources", body["config"])

    def test_offline_transport_is_configuration_only(self):
        spec = dict(self.spec, mode="verify", verification="tests")
        profile = dict(agentConfig=dict(model=dict(baseUrl=abra.OFFLINE)))
        rec = dict(spec, uid=1001, active_tools=[], model_requests=0, export_ok=True)
        a = dict(
            receipt=rec, execution="e", inputs=None, wire=[], assistants=[],
            tool_events=0, http_attempts=[], calls=[], tools=[],
        )
        cfg = dict(
            enabled=False, maxRetries=0, providerRetries=0,
            timeoutMs=7200000, httpIdleTimeoutMs=7200000,
        )
        event = ["abra.transport", cfg]

        def check(**extra):
            audit(dict(a, **extra), spec, {}, profile, {}, abra.OFFLINE, {}, [])

        check()
        a["wire"] = [event]
        check()
        for bad in [
            dict(wire=[event, event]),
            dict(wire=[event, ["abra.request", {}]]),
            dict(wire=[["abra.response", cfg]]),
            dict(wire=[["abra.transport", dict(cfg, enabled=0)]]),
            dict(wire=[["abra.transport", dict(cfg, timeoutMs=1800000)]]),
            dict(http_attempts=[{}]),
            dict(receipt=dict(rec, model_requests=1)),
            dict(receipt=dict(rec, export_ok=False)),
            dict(calls=[{}]), dict(tools=[{}]), dict(assistants=[{}]), dict(tool_events=1),
        ]:
            with self.subTest(fields=list(bad)), self.assertRaises(ValueError):
                check(**bad)

    def test_response_reasoning(self):
        a = dict(
            receipt=dict(self.spec, uid=1001, active_tools=[]),
            execution="e",
            inputs=None,
            journals=1,
            users=[sha(b"fixture")],
            images=[],
            tools=[],
            tool_events=0,
        )
        for level in ("off", "medium"):
            entry = dict(self.model, thinkingLevelMap={level: level})
            params = {
                k: fingerprint(v)
                for k, v in dict(
                    model="test",
                    stream=True,
                    max_completion_tokens=131072,
                    reasoning_effort=level,
                ).items()
            }
            a["assistants"] = [dict(model="test", thinkingLevel=level)]
            a["wire"] = [
                ("abra.request", dict(params=params, tools=0)),
                ("abra.http", dict(status=200)),
            ]

            def check():
                audit(
                    a,
                    self.spec,
                    {},
                    dict(agentConfig=dict(model=self.provider)),
                    entry,
                    self.provider["baseUrl"],
                    {},
                    [],
                )

            for response in [
                {},
                dict(reasoning={"reasoning_content": fingerprint("")}),
            ]:
                a["wire"].append(("abra.response", response))
                check()
            a["wire"].append(
                ("abra.response", dict(reasoning={"reasoning": fingerprint("x")}))
            )
            if level == "off":
                with self.assertRaises(ValueError):
                    check()
            else:
                check()

    def test_terminal_quota(self):
        from backends.collect import collect
        from core.quota import Quota

        s = next(iter(self.rows))
        rec = dict(
            run_id="r",
            kind="answer",
            inputs={"c": dict(sample=vars(s), backend="local", files={})},
        )
        item = dict(id="c", sessionId="ses_test", taskId="run_test")
        q = Quota(self.root / "quotas", "shared", self.provider)
        log = self.root / "ses_test/state/pi.jsonl"

        def fetch(requests):
            return [collect(dict(c, root=str(self.root))) for c in requests]

        with patch("core.archive.fetch", fetch):
            for message, expected in [
                ("403 forbidden", False),
                ("insufficient_quota", True),
            ]:
                write(
                    log,
                    json.dumps(
                        dict(message=dict(role="assistant", errorMessage=message))
                    ).encode()
                    + b"\n",
                    replace=True,
                )
                with self.assertRaises(RuntimeError):
                    archive.capture(self.root, rec, item, q)
                self.assertEqual(
                    Quota(self.root / "quotas", "shared", self.provider).paused(),
                    expected,
                )
        self.assertTrue((self.root / "runs/r/ses_test.quota").exists())
        # The same signal survives successful collection without exposing the error text.
        freeze(
            self.root / "ses_test/work/outputs/sandbox_receipt.json",
            dict(self.spec, status="finished", answer_finished_ms=0),
        )
        row = collect(
            dict(
                item,
                root=str(self.root),
                files={},
                spec=self.spec,
                quota_pattern=ctl.EXHAUSTED,
            )
        )
        self.assertTrue(row["quota_exhausted"])
        self.assertNotIn("collection_error", row)
        self.assertNotIn("insufficient_quota", json.dumps(row))

    def test_conflict_export(self):
        from core.trajectories import export
        from types import SimpleNamespace

        s = next(iter(self.rows))
        legacy = dict(score=1, label="correct", audit=True)
        freeze(self.root / s.path / "score.json", dict(result=legacy))
        args = SimpleNamespace(
            dataset=None,
            quarantine=False,
            min_score=1,
            max_score=1,
            clean=False,
            min_variance=None,
        )
        with patch("core.trajectories.scored", return_value=dict(result=legacy)):
            incident = self.root / "quarantine" / s.path / "incident.json"
            freeze(incident, {})
            self.assertEqual(export(self.root, [s], {}, args)["exported"], 0)
            incident.unlink()
            self.assertEqual(export(self.root, [s], {}, args)["exported"], 1)

    def test_controller_settlements_and_capacity(self):
        from concurrent.futures import Future
        from contextlib import nullcontext

        r = self.root
        d = [ledger.Sample("deepswe", "a", i) for i in range(1, 7)]
        judge = ledger.Sample("aa", "a", 1)
        other = ledger.Sample("gpqa_diamond", "a", 1)
        rows = {s: dict(backend="dind") for s in d}
        rows.update({judge: dict(backend="local"), other: dict(backend="local")})
        used = {("answer", s): "r" for s in [*d[:5], judge]}
        for _, s in used:
            ledger.record_answer(
                r, s, dict(run="r", session="s", task="t", execution="e"), {}, "stop"
            )
        ledger.record_score(r, d[0], dict(score=1, label="correct", audit=True))
        freeze(r / d[4].path / "verify-ready.json", {})
        config = dict(
            self.c,
            mode="sample",
            slots=3,
            service_slots=3,
            isolation_window=2,
            isolation_threshold=2,
        )
        write(r / "config.json", encoded(config), replace=True)
        write(
            r / "schedule.json",
            encoded(
                dict(
                    order=["deepswe", "aa", "gpqa_diamond"],
                    judge=dict(quota="test", service="fixture"),
                )
            ),
            replace=True,
        )
        pending = {}

        def submit(fn, root, s, meta):
            pending[s] = Future()
            return pending[s]

        pool = Mock(submit=submit)
        pools = dict(fast_grade=pool, judge=pool, submit=Mock())
        calls = []

        def request(root, rows, group, kind, *args):
            calls.append((kind, group))
            return {str(i): dict(sample=vars(s)) for i, s in enumerate(group)}, b""

        def reserve(root, c, kind, meta, data):
            return dict(run_id=kind, kind=kind, inputs=meta)

        # Keep new dispatch blocked until three workers finish in reverse/mixed order.
        inventory = Mock()
        inventory.blockers.side_effect = [["busy"], []]

        def tick(_):
            if pending[d[1]].done():
                raise StopIteration
            ledger.record_score(r, d[2], dict(score=0, label="wrong"))
            pending[d[2]].set_result(None)
            pending[d[3]].set_exception(ValueError())
            pending[d[1]].set_exception(ValueError())

        with (
            patch.object(ledger, "manifest", return_value=rows),
            patch.object(ctl, "owners", return_value=used),
            patch.object(ctl, "Inventory", return_value=inventory),
            patch.object(ctl, "pools", return_value=nullcontext(pools)),
            patch.object(ctl, "request", request),
            patch.object(abra, "reserve", reserve),
            patch.object(ctl.time, "sleep", tick),
            self.assertRaises(StopIteration),
        ):
            ctl.run(r)
        status = read(r / "status.json")
        self.assertCountEqual(calls, [("answer", [other]), ("verify", [d[4]])])
        self.assertEqual(status["holds"], [])
        stats = status["isolation"]["deepswe"]
        self.assertTrue(stats["paused"])
        self.assertEqual(stats["last_trigger"]["sample"], vars(d[1]))
        self.assertEqual(stats["cumulative"]["settled"], 4)
        self.assertEqual(status["limits"][0], 3)
        self.assertEqual(status["free"], 1)

    def test_paused_judge_keeps_fast_retry_budget(self):
        r = self.root
        s = next(iter(self.rows))
        ledger.record_answer(
            r, s, dict(run="r", session="s", task="t", execution="e"), {}, "stop"
        )
        freeze(
            r / "incidents/previous.json", dict(key=["grade", str(s.path)], attempts=2)
        )
        write(
            r / "config.json",
            encoded(dict(self.c, mode="sample", service_slots=0)),
            replace=True,
        )
        schedule = dict(order=[s.dataset], judge=dict(quota="other", service="other"))
        write(r / "schedule.json", encoded(schedule), replace=True)
        paused = Mock()
        paused.paused.return_value = True
        real_sleep = time.sleep
        deadline = time.monotonic() + 3

        def tick(_):
            if time.monotonic() > deadline:
                self.fail("independent retry budget was lost")
            real_sleep(0.005)

        with (
            patch.object(ledger, "manifest", return_value={s: self.rows[s]}),
            patch.object(ctl, "owners", return_value={("answer", s): "r"}),
            patch.object(ctl, "quota", side_effect=[self.q, paused]),
            patch.object(ctl, "grade", side_effect=OSError()) as grade,
            patch.object(ctl.time, "sleep", tick),
        ):
            ctl.run(r)
        grade.assert_called_once()
        incident = read(r / "quarantine" / s.path / "incident.json")
        self.assertEqual(incident["incident"]["attempts"], 3)
        status = read(r / "status.json")
        self.assertTrue(status["judge_paused"])
        self.assertFalse(status["quota_paused"])

    def test_separate_verifier_owner(self):
        s = ledger.Sample("deepcoder", "fixture", 1)
        rows = {s: dict(backend="local")}

        def record(kind, backend):
            return dict(
                kind=kind, inputs={"fixture": dict(sample=vars(s), backend=backend)}
            )

        records = {"a": record("answer", "local"), "v": record("verify", "dind")}
        self.assertEqual(
            ctl.owners(self.root, records, rows),
            {("answer", s): "a", ("verify", s): "v"},
        )
        for kind, backend in [("answer", "dind"), ("verify", "local")]:
            with self.assertRaises(ValueError):
                ctl.owners(self.root, {"bad": record(kind, backend)}, rows)

    def test_sandbox_endpoint_is_bound_to_batch(self):
        group = [next(iter(self.rows))]
        schedule = read(self.root / "schedule.json")

        def request(url):
            def provider(c, *, sandbox=False):
                return dict(self.provider, baseUrl=url) if sandbox else self.provider

            with patch.object(abra, "provider", provider):
                return ctl.request(
                    self.root, self.rows, group, "answer", self.c, schedule, self.clear
                )

        url = "https://sandbox.invalid/v1"
        meta, data = request(url)
        rec = abra.reserve(self.root, self.c, "answer", meta, data)
        self.assertEqual(rec["endpoint_sha256"], sha(url.encode()))
        self.assertNotIn(url, json.dumps(rec))
        meta, changed = request("https://other.invalid/v1")
        with self.assertRaises(ValueError):
            abra.reserve(self.root, self.c, "answer", meta, changed)
        self.assertEqual(len(ctl.receipts(self.root)), 1)

    def test_resume(self):
        group = [next(iter(self.rows))]
        meta, data = ctl.request(
            self.root,
            self.rows,
            group,
            "answer",
            self.c,
            read(self.root / "schedule.json"),
            self.clear,
        )
        rec = abra.reserve(self.root, self.c, "answer", meta, data)
        rid = rec["run_id"]
        self.assertNotIn("private-fixture", json.dumps(rec))
        self.assertEqual(
            ctl.owners(self.root, ctl.receipts(self.root), self.rows)[
                ("answer", group[0])
            ],
            rid,
        )
        with (
            patch("backends.abra.subprocess.run") as run,
            patch("backends.abra.cli", return_value=[]),
            patch("backends.abra.send", return_value=True) as send,
            patch("core.reconcile.quota", return_value=self.q),
        ):
            run.return_value = Mock(returncode=1, stderr=b"timeout")
            with self.assertRaises(ValueError):
                reconcile.resume(self.root, rid)
            send.assert_not_called()
            run.return_value.stderr = f"GET api/lab/runs/{rid}: 404 not_found".encode()
            reconcile.resume(self.root, rid)
            self.assertEqual(send.call_args.args[1:3], (rec, data))

    def test_pipeline(self):
        # A legacy diagnostic flag must not block grading, dispatch or retirement.
        def record(root, s, result):
            ledger.record_score(root, s, dict(result, audit=True))

        with patch("core.grade.record_score", record):
            self.pipeline(False)

    def test_default_full_concurrency_without_pilot(self):
        self.c.update(slots=4, min_batch=1)
        write(self.root / "config.json", encoded(self.c), replace=True)
        old = read(self.root / "manifest.json")
        for name in ("manifest.json", "manifest.sha256"):
            (self.root / name).unlink()
        ledger.check(
            self.root,
            BASE,
            dependencies(["gpqa_diamond"]),
            {"gpqa_diamond": {"1": old["cases"][0]["inputs"]}},
        )
        self.rows = ledger.manifest(self.root, BASE)
        submitted = {}
        self.pipeline(False, full_concurrency_out=submitted)
        self.assertEqual(len(submitted), 1)
        self.assertEqual(len(next(iter(submitted.values()))["ids"]), 2)

    def test_isolated_pilot(self):
        self.c["mode"] = "sample"
        write(self.root / "config.json", encoded(self.c), replace=True)
        old = read(self.root / "manifest.json")
        for name in ("manifest.json", "manifest.sha256"):
            (self.root / name).unlink()
        ledger.check(
            self.root,
            BASE,
            dependencies(["gpqa_diamond"]),
            {"gpqa_diamond": {"1": old["cases"][0]["inputs"]}},
        )
        self.pipeline(True)

    def pipeline(self, isolate, *, full_concurrency_out=None):
        submitted = {} if full_concurrency_out is None else full_concurrency_out
        inventories = []
        original = ctl.validate

        def validate(root, rec, item, proof):
            if isolate and rec["run_id"] == next(iter(submitted)):
                raise ValueError("fixture drift")
            return original(root, rec, item, proof)

        def send(root, r, data, q):
            self.assertEqual(read(root / "runs" / r["run_id"] / "receipt.json"), r)
            submitted[r["run_id"]] = r

        def cli(cmd, *args):
            if cmd == "list":
                inventories.append(1)
                return [dict(runId=k, status="COMPLETED") for k in submitted]
            if cmd == "profile":
                return dict(
                    image="image",
                    agentConfig=dict(
                        model=self.provider, harnessSettings=self.provider
                    ),
                )
            rid = args[0]
            r = submitted[rid]
            return dict(
                runId=rid,
                status="COMPLETED",
                result=[
                    dict(
                        id=cid,
                        sample=1,
                        state="completed",
                        image="image",
                        sessionId="ses_x",
                        taskId="run_x",
                        executionId="exe_x",
                    )
                    for cid in r["ids"]
                ],
            )

        def ssh(*args, **kw):
            receipt = dict(
                self.spec,
                compaction=dict(enabled=True, reserveTokens=16384),
                uid=1001,
                active_tools=[],
                status="finished",
                stop_reason="stop",
            )
            params = {
                k: fingerprint(v)
                for k, v in dict(
                    model="test",
                    stream=True,
                    max_completion_tokens=131072,
                    reasoning_effort="max",
                ).items()
            }
            row = json.dumps(
                dict(
                    execution="exe_x",
                    receipt=receipt,
                    files={},
                    owners={},
                    inputs=None,
                    journals=1,
                    users=[sha(b"fixture")],
                    images=[],
                    answer="Answer: B",
                    ready_matches=True,
                    assistants=[
                        dict(model="test", thinkingLevel="max", stopReason="stop")
                    ],
                    tools=[],
                    wire=[
                        ["abra.request", dict(params=params, tools=0)],
                        ["abra.http", dict(status=200)],
                    ],
                    stops=["stop"],
                    tool_events=0,
                )
            ).encode()
            import gzip

            count = len(json.loads(args[1])) if len(args) > 1 else 1
            return gzip.compress(b"\n".join([row] * count))

        deadline = time.monotonic() + 5

        def sleep(_):
            if time.monotonic() > deadline:
                raise AssertionError("controller stalled")
            real_sleep(0.01)

        real_sleep = time.sleep
        import re

        with (
            patch("core.controller.validate", validate),
            patch("backends.abra.send", send),
            patch("backends.abra.cli", cli),
            patch("core.archive.ssh", ssh),
            patch(
                "benchmarks.gpqa_diamond.protocol",
                return_value=("", re.compile("Answer: ([A-D])")),
            ),
            patch("core.controller.time.sleep", sleep),
        ):
            if isolate:
                ctl.run(self.root)
                ctl.run(self.root)
                self.assertEqual(inventories, [])
                self.assertEqual(len(submitted), 2)
                metrics = {"gpqa_diamond": {"score": (0, 1)}}
                summary = ledger.summary(self.root, BASE, metrics)
                self.assertFalse(summary["scored_all"])
                self.assertEqual(summary["groups"]["gpqa_diamond"]["pending"], 1)
                with patch("core.reconcile.cloud") as delete:
                    with self.assertRaises(ValueError):
                        reconcile.retire(self.root, metrics)
                    delete.assert_not_called()
                return
            if full_concurrency_out is not None:
                ctl.run(self.root)
                reconcile.retire(self.root, {"gpqa_diamond": {"score": (0, 1)}})
                return
            ctl.run(self.root, pilot="gpqa_diamond")
            self.assertEqual(len(submitted), 1)
            with self.assertRaises(ValueError):
                reconcile.retire(self.root, {"gpqa_diamond": {"score": (0, 1)}})
            ctl.run(self.root, limit=1)
            ctl.run(self.root)
            self.assertEqual(len(submitted), 2)
            reconcile.retire(self.root, {"gpqa_diamond": {"score": (0, 1)}})
            self.assertEqual(
                read(self.root / "retirement.json")["cloud_delete_calls"], 0
            )
            for s in self.rows:
                self.assertEqual(
                    read(self.root / s.path / "score.json")["result"]["score"], 0
                )


class Evidence(unittest.TestCase):
    def test_official(self):
        mod = adapter("deepswe")[0]
        for issue in ["oversize", "missing"]:
            result = mod.verified(
                {"exit-code": b"0", "reward.json": b'{"reward":1}'},
                {"model.patch": b"x"},
                {"run.log": issue},
            )
            self.assertEqual(result["score"], 1)
            self.assertEqual(
                result["diagnostics"]["run.log"], "diagnostic_log_" + issue
            )
        self.assertEqual(mod.grade(124, None)["label"], "tests_timeout")
        for empty, details in [
            (True, {}),
            (False, dict(apply_failed=True)),
            (False, dict(f2p_passed=0, f2p_total=2)),
        ]:
            result = mod.grade(0, dict(reward=1, **details), empty)
            self.assertEqual(
                result, dict(score=1, label="correct", reward_conflict=True)
            )
        self.assertEqual(
            mod.grade(0, dict(reward=0, f2p_passed=2, f2p_total=2))["score"], 0
        )
        for value in (True, 2, "1", None):
            with self.assertRaises(ValueError):
                mod.grade(0, dict(reward=value))
        with self.assertRaises(ValueError):
            mod.grade(0, None)


class Protocol(unittest.TestCase):
    def test_extended_single_turn_budget(self):
        from backends.audit import check_params

        c = dict(service="fixture", model="m", single_turn_max_tokens=262144)
        provider = dict(models=[dict(id="m", thinkingLevelMap={"max": "max"})])
        with patch.object(abra, "provider", return_value=provider):
            model = abra.entry(c, {}, "x")
            self.assertEqual(
                (model["contextWindow"], model["maxTokens"]), (400000, 262144)
            )
            self.assertEqual(abra.entry(c, {}, "x", tools=True)["maxTokens"], 65536)
            for bad in (0, 262145, True, "262144", 262144.0):
                with self.assertRaises(ValueError):
                    abra.entry(dict(c, single_turn_max_tokens=bad), {}, "x")
        params = {
            k: fingerprint(v)
            for k, v in dict(
                model="m",
                stream=True,
                reasoning_effort="max",
                max_completion_tokens=262144,
            ).items()
        }
        check_params(params, model, 262144)
        clipped = dict(params, max_completion_tokens=fingerprint(260448))
        check_params(clipped, dict(model, contextWindow=320000), 260448, 55456)
        with self.assertRaises(ValueError):
            check_params(clipped, dict(model, contextWindow=320000), 260448, 55455)
        for n in (None, 131072, 262143, 262145):
            with self.assertRaises(ValueError):
                check_params(
                    dict(params, max_completion_tokens=fingerprint(n)), model, n
                )
        with self.assertRaises(ValueError):
            check_params(
                dict(params, max_completion_tokens=fingerprint(131072)), model, 262144
            )

    def test_budget_and_lifecycle(self):
        from backends.audit import check_params

        c = dict(commit="a" * 40, service="fixture", model="m")
        provider = dict(models=[dict(id="m", thinkingLevelMap={"max": "max"})])
        with patch.object(abra, "provider", return_value=provider):
            for tools, window, cap in [(False, 400000, 131072), (True, 320000, 65536)]:
                m = abra.entry(
                    c, {"max_tokens_by_benchmark": {"x": 131072}}, "x", tools=tools
                )
                self.assertEqual((m["contextWindow"], m["maxTokens"]), (window, cap))
                params = {
                    k: fingerprint(v)
                    for k, v in dict(
                        model="m", stream=True, reasoning_effort="max"
                    ).items()
                }
                for n in (cap, cap - 1, 1, 0, -1, cap + 1, True, 1.5):
                    params["max_completion_tokens"] = fingerprint(n)
                    if type(n) is int and 0 < n <= cap:
                        check_params(params, m, n)
                        check_params(params, m)
                    else:
                        with self.assertRaises(ValueError):
                            check_params(params, m, n)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)
                spec = encoded(
                    dict(
                        mode="solve",
                        execution_env="dind",
                        tools=[],
                        guest={"custom_tools": {}},
                        timeout_sec=3000,
                        post_verify=dict(timeout_sec=2400),
                    )
                )
                (path / "task_spec.json").write_bytes(spec)
                request = json.loads(
                    abra.payload(
                        c,
                        {},
                        dict(env={}, secretEnv={}),
                        "x",
                        "dind",
                        {"one": (path, {"task_spec.json": sha(spec)})},
                    )
                )
                self.assertEqual(request["episodeTimeoutS"], 6600)
                model = json.loads(request["env"]["ABRA_MODELS_JSON"])["providers"][
                    "fixture"
                ]["models"][0]
                self.assertEqual(model["contextWindow"], 320000)
                key = "ABRA_GENERAL_COMPACT_THRESHOLD"
                self.assertNotIn(key, request["env"])

                def with_threshold(value):
                    data = abra.payload(
                        dict(c, compact_threshold=value),
                        {},
                        dict(env={}, secretEnv={}),
                        "x",
                        "dind",
                        {"one": (path, {"task_spec.json": sha(spec)})},
                    )
                    return json.loads(data)

                for threshold in (200000, 380000):
                    changed = with_threshold(threshold)
                    self.assertEqual(changed["env"].pop(key), str(threshold))
                    self.assertEqual(changed, request)
                for value in (None, True, 216384, 200000.0, "200000"):
                    with self.assertRaises(ValueError):
                        with_threshold(value)
