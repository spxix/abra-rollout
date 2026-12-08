"""No network, submission, model or resource calls."""

import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import scheduler as m
from dispatch import allocate, admission, Audit


class DispatchTests(unittest.TestCase):
    def test_public_selection_and_private_injection(self):
        import model_config as config, service, json

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "llm").mkdir(mode=0o700)
            credentials = root / "llm/test.env"
            credentials.write_text(
                "token=synthetic-private-value\nurl=https://example.invalid\nmodels=m\n"
            )
            credentials.chmod(0o600)
            spec = root / "models.json"
            model = dict(
                id="m",
                thinkingLevelMap={"max": "xhigh"},
                compat={
                    "thinkingFormat": "openrouter",
                    "requiresReasoningContentOnAssistantMessages": True,
                },
                samplingParams={"temperature": 1.0},
                extra_body={"custom": {"list": [False, 1]}},
            )

            def select():
                spec.write_text(
                    json.dumps(
                        dict(
                            providers={
                                "test": dict(api="openai-completions", models=[model])
                            }
                        )
                    )
                )
                with patch.object(
                    config,
                    "model_config",
                    side_effect=lambda s, m, specs: service.model_config(
                        s, m, root, specs
                    ),
                ):
                    return config.load(spec, "test", "m")

            models, identity = select()
            self.assertNotIn("synthetic-private-value", json.dumps(identity))
            provider = models["providers"]["test"]
            self.assertEqual(provider["apiKey"], "synthetic-private-value")
            actual = provider["models"][0]
            actual["samplingParams"]["temperature"] = 1
            config.check_entry(identity, actual)
            actual["samplingParams"]["temperature"] = True
            with self.assertRaises(ValueError):
                config.check_entry(identity, actual)
            model["extra_body"]["reasoning"] = {"effort": "xhigh"}
            with self.assertRaises(ValueError):
                select()
            del model["extra_body"]["reasoning"]
            model["samplingParams"]["temperature"] = 0.5
            self.assertNotEqual(identity, select()[1])

    def test_model_body_round_trip_and_identity(self):
        from service import transport_model, verify_body

        original = {"id": "m", "samplingParams": {"temperature": 0}}
        self.assertEqual(transport_model(original), original)
        model = dict(original, extra_body={"custom": {"items": [False, None, 1]}})
        wire = transport_model(model)
        verify_body(model, wire)
        self.assertNotIn("extra_body", wire)
        wire["samplingParams"]["extra_body"]["custom"]["items"][0] = 0
        with self.assertRaises(ValueError):
            verify_body(model, wire)
        for bad in ([], {"temperature": 1}, {"x": float("nan")}):
            with self.assertRaises(ValueError):
                transport_model(dict(original, extra_body=bad))

    def test_fill_100_plus_12_plus_16(self):
        ids = {
            "hle": list(range(101)),
            "aa": list(range(101, 114)),
            "office": list(range(114, 150)),
        }
        used = set(range(101)) | {101, 114}
        waves, _ = allocate(
            ids, used, {0, 101, 114}, set(), set(ids), 128 - 100, 0, 110
        )
        self.assertEqual(
            waves, [("aa", list(range(102, 114))), ("office", list(range(115, 131)))]
        )

    def test_pilot_wait_window_and_priority(self):
        ids = {"hle": ["h", "h2"], "office": ["o", "o2"], "aa": ["a", "a2", "a3"]}
        used = {"h", "o", "a"}

        def plan(grades, ready, width):
            return allocate(ids, used, grades, set(), ready, 2, 1, width)[0]

        self.assertEqual(plan({"a", "o"}, ids, 1), [("aa", ["a2", "a3"])])
        self.assertEqual(plan(used, {"aa"}, 2), [("aa", ["a2", "a3"])])
        self.assertEqual(plan(used, ids, 2), [("hle", ["h2"]), ("office", ["o2"])])
        self.assertEqual(
            allocate(ids, used, {"o", "a"}, {"h"}, ids, 1, 0, 110)[0], [("hle", ["h2"])]
        )

    def test_fc_spacing_leaves_last_slot_for_later_ready_benchmark(self):
        ids = {"office": ["o", "o2"], "aa": ["a", "a2"]}
        used = {"o", "a"}
        args = (ids, used, used, set(), ids, 1, 0, 22)
        waves, blocked = allocate(*args, fc_spacing=True)
        self.assertEqual(waves, [("aa", ["a2"])])
        self.assertEqual(blocked, {"office": "fc_spacing"})
        self.assertEqual(allocate(*args)[0], [("office", ["o2"])])

    def test_unknown_and_live_count_once(self):
        rows = {
            "a": {"state": "completed"},
            "b": {},
            "c": {"state": "failed"},
            "d": {"state": "completed"},
        }
        self.assertEqual(
            admission(rows, {"b", "c"}, set(), set(rows), {"a"}),
            ({"a", "b", "c"}, {"a"}),
        )
        self.assertFalse(
            allocate({"aa": ["a", "b"]}, {"a"}, {"a"}, set(), {"aa"}, 0, 0, 110)[0]
        )

    def test_time_weighting_and_missing_intervals(self):
        from utilization import integrate

        events = [
            dict(
                event="capacity",
                observed_epoch=t,
                outer_target=4,
                reserved=n,
                queued_without_session=1,
                dispatchable=4 - n,
                idle_reason="dispatch",
            )
            for t, n in [(1, 2), (3, 4), (9, 2), (50, 4)]
        ]
        result = integrate(events, 1, 50, 10)
        self.assertEqual(result["observed_seconds"], 8)
        self.assertEqual(result["missing_seconds"], 41)
        self.assertEqual(result["reserved_fraction"], 28 / 32)
        self.assertAlmostEqual(result["dispatchable_idle_slot_hours"], 4 / 3600)
        self.assertIsNone(result["actual_inference_fraction"])

    def test_prior_errors_require_empty_journal_events(self):
        data = dict(
            trace=dict(path="/unused", stop_reasons=["error", "error", "stop"]),
            receipt=dict(stop_reason="stop"),
            extra=dict(
                answer="ok",
                pi_visible="ok",
                ready=True,
                infra_cause=None,
                puck_stop="end_turn",
            ),
        )
        with patch.object(m.filtered, "journal_matches", return_value=True) as check:
            self.assertTrue(m.filtered.consistent_answer(dict(state="completed"), data))
            check.assert_called_once_with("/unused", 2, "stop")
        with patch.object(m.filtered, "journal_matches", return_value=False):
            self.assertFalse(
                m.filtered.consistent_answer(dict(state="completed"), data)
            )

    def test_prior_gateway_error_with_verified_final(self):
        data = dict(
            trace=dict(path="/unused", stop_reasons=["error", "error", "stop"]),
            receipt=dict(stop_reason="stop"),
            extra=dict(
                answer="ok",
                pi_visible="ok",
                ready=True,
                infra_cause="gateway_error",
                puck_stop="end_turn",
            ),
        )
        with patch.object(m.filtered, "journal_matches", return_value=True):
            self.assertTrue(m.filtered.consistent_answer(dict(state="completed"), data))
            data["extra"]["answer"] = "conflicting"
            self.assertFalse(
                m.filtered.consistent_answer(dict(state="completed"), data)
            )
        data["extra"]["answer"] = "ok"
        with patch.object(m.filtered, "journal_matches", return_value=False):
            self.assertFalse(
                m.filtered.consistent_answer(dict(state="completed"), data)
            )

    def test_filter_and_unknown(self):
        row = dict(state="failed", error="harness_error: " + m.filtered.FILTER)
        data = dict(
            trace=dict(path="/unused", stop_reasons=["error"]),
            receipt=dict(stop_reason="error"),
            extra=dict(
                ready=False,
                answer=None,
                pi_visible="",
                infra_cause=None,
                puck_stop=None,
            ),
        )
        with patch.object(m.filtered, "journal_matches", return_value=True):
            self.assertTrue(m.filtered.filtered(row, data))
            self.assertFalse(m.filtered.filtered(dict(row, error="other"), data))
            data["extra"]["ready"] = True
            with self.assertRaises(ValueError):
                m.filtered.filtered(row, data)
        data["trace"]["stop_reasons"] = ["future_stop"]
        data["receipt"]["stop_reason"] = "future_stop"
        data["extra"].update(answer="ok", pi_visible="ok")
        self.assertTrue(m.filtered.consistent_answer(dict(state="completed"), data))
        data["extra"]["answer"] = "different"
        self.assertFalse(m.filtered.consistent_answer(dict(state="completed"), data))


class LoopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        self.out = out
        patcher = patch.object(m.ops, "OPS", out / "operations")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.e = SimpleNamespace(
            out=out,
            identity={},
            ids={"hle": ["a", "b", "c"]},
            owner=dict.fromkeys("abc", "hle"),
            records=lambda: [],
            base=dict(commit="sha"),
            model={"id": "m"},
            runtime={"image": "img"},
            service="svc",
            limit=2,
            policy=dict(selected="test", width=110, spacing_s=0),
        )
        self.loop = m.Loop(self.e)
        self.loop.preparing = None
        self.r = dict(
            run_id="run",
            benchmark="hle",
            commit="sha",
            model=self.e.model,
            image="img",
            service="svc",
            inputs={"a": {}, "b": {}},
            case_ids=["a", "b"],
        )
        self.path = out / "runs/000001"
        m.save(self.path / "receipt.json", self.r, True)
        self.loop.register(self.r, self.path)
        self.rows = {
            k: dict(id=k, state="completed", sessionId="s" + k, taskId="t" + k)
            for k in "ab"
        }

    def fail(self, kind, key, exc):
        future = Future()
        future.set_exception(exc)
        self.loop.jobs[kind, key] = future
        self.loop.harvest()

    def test_native_pilot_and_runtime_cap(self):
        self.e.reserve = None
        self.e.identity = {"configuration": {}}
        l = self.loop
        l.accept_state("run", (True, self.rows, False))
        l.profiled.add("run")
        with patch.object(l, "start"):
            self.assertFalse(l.capacity()[9])
            l.scored_checked.add("a")
            self.assertEqual(l.capacity()[9], [("hle", ["c"])])
            l.preparing = None
            m.save(m.ops.OPS / "concurrency.json", dict(limit=3))
            self.assertEqual(l.capacity()[8], "global_hold")

    def test_usage_failure_does_not_stop_sampling(self):
        self.fail("usage", "provider", TimeoutError())
        self.assertFalse(self.loop.audit.open)

    def test_verified_cancellation_preserves_completed_peer(self):
        self.rows["a"]["state"] = "canceled"
        proof = dict(
            run_id="run",
            cases={"a": ["canceled", "sa", "ta"], "b": ["completed", "sb", "tb"]},
        )
        result = dict(runId="run", status="CANCELED", result=list(self.rows.values()))
        self.assertEqual(admission(self.rows, {}, set(), set(), set())[0], {"a"})
        with patch.object(m.probe, "abra_json", return_value=result):
            self.loop.accept_state("run", m.query(self.r, proof))
            self.assertEqual(self.loop.audit.keys("case"), {"a"})
            self.assertFalse(self.loop.capacity()[1])
            proof["cases"]["b"][1] = "wrong"
            with self.assertRaises(ValueError):
                m.query(self.r, proof)

    def test_unconfirmed_restart_and_identity(self):
        self.e.records = lambda: [self.r]
        resumed = m.Loop(self.e)
        resumed.preparing = None
        self.assertEqual(resumed.capacity()[1], {"a", "b"})
        self.assertFalse(resumed.capacity()[9])
        resumed.accept_state("run", (True, self.rows, False))
        self.assertTrue((self.path / "accepted.json").exists())
        self.assertEqual(resumed.latest, {"a": "run", "b": "run"})
        with self.assertRaises(ValueError):
            resumed.accept_state(
                "run",
                (True, dict(self.rows, a=dict(self.rows["a"], taskId="other")), False),
            )

    def test_case_failure_persists_and_others_continue(self):
        l = self.loop
        l.accept_state("run", (True, self.rows, False))
        l.profiled.add("run")
        self.fail("archive", "a", ValueError("private marker"))
        self.assertNotIn("private marker", (m.ops.OPS / "events.jsonl").read_text())
        with patch.object(l, "archive", create=True), patch.object(l, "start") as start:
            l.collect()
            self.assertEqual(start.call_count, 1)
            self.assertEqual(start.call_args.args[2], "b")
        self.fail("score", "b", RuntimeError())
        saved = Audit(l.audit.folder)
        self.assertEqual(saved.keys("case"), {"a", "b"})
        l.drain = True
        cap = l.capacity()
        l.drain = False
        self.assertEqual(cap[9], [("hle", ["c"])])
        self.assertNotIn("a", l.retry)
        saved.close(next(iter(saved.open)), "replay_requested")
        self.assertEqual(len(Audit(saved.folder).open), 1)

    def test_review_finishes_and_global_hold_stops_submission(self):
        l = self.loop
        l.accept_state("run", (True, self.rows, False))
        l.profiled.add("run")
        self.fail("archive", "a", ValueError())
        self.fail("math", "b", TimeoutError())
        l.hold("global", "run", "identity", AssertionError())
        with patch.object(l, "start") as start:
            cap = l.capacity()
            start.assert_not_called()
        self.assertEqual(cap[8], "global_hold")
        self.assertEqual(l.idle(cap), "needs_review")
        self.assertEqual(l.retry, set())

    def test_retry_cap_and_unknown_transport(self):
        l = self.loop
        self.fail("send", "run", TimeoutError())
        self.assertEqual(l.capacity()[1], {"a", "b"})
        l.accept_state("run", (True, self.rows, False))
        self.assertFalse(l.audit.open)
        l.count["a"] = 3
        l.allow_retry("a", "ci")
        self.assertNotIn("a", l.retry)
        self.assertEqual(l.audit.keys("case"), {"a"})

    def test_loop_collects_after_one_bad_archive_and_restart(self):
        import time

        l = self.loop
        self.e.ids["hle"].remove("c")
        del self.e.owner["c"]
        self.e.profile = lambda r: None
        self.e.score = lambda r, row: dict(id=row["id"], score=1, reason="correct")

        def commit(c, r, row, result, count):
            m.save(
                self.out / "hle" / "scores" / (c + ".json"),
                dict(
                    result,
                    sample=1,
                    run_id="run",
                    session_id=row["sessionId"],
                    task_id=row["taskId"],
                ),
                True,
            )

        self.e.commit_score = commit

        def archive(c, *args):
            if c == "a":
                raise ValueError("unrecognized finish")

        sleep = time.sleep
        with (
            patch.object(m, "query", return_value=(True, self.rows, False)),
            patch.object(l, "archive", side_effect=archive),
            patch.object(m.time, "sleep", side_effect=lambda _: sleep(0.01)),
        ):
            self.assertEqual(l.run("test"), "needs_review")
        self.assertEqual(set(l.grades), {"b"})
        self.assertEqual(l.audit.keys("case"), {"a"})
        self.assertFalse((self.out / "complete.json").exists())
        self.e.records = lambda: [self.r]
        again = m.Loop(self.e)
        self.assertEqual(again.audit.keys("case"), {"a"})
        self.assertEqual(set(again.grades), {"b"})

    def test_quota_hold_survives_restart_and_does_not_score(self):
        self.e.provider = {"apiKey": "fixture"}
        root = patch.object(m.probe, "ROOT", self.out)
        root.start()
        self.addCleanup(root.stop)
        for error in ("HTTP 403", "429 too many requests", "rate_limit_exceeded"):
            self.assertIsNone(m.provider_block(dict(state="failed", error=error)))
        stage = "provider_quota_exhausted"
        self.assertEqual(
            m.provider_block(
                dict(state="failed", failure={"code": "insufficient_quota"})
            ),
            stage,
        )
        self.rows["a"].update(
            state="failed",
            error='403 {"type":"quota_exceeded","code":"insufficient_quota"} private marker',
        )
        self.loop.accept_state("run", (True, self.rows, False))
        self.e.records = lambda: [self.r]
        resumed = m.Loop(self.e)
        resumed.preparing = None
        resumed.accept_state("run", (True, self.rows, False))
        self.assertEqual(resumed.audit.keys("global", stage), {"svc"})
        self.assertEqual(resumed.capacity()[8], "global_hold")
        self.assertFalse(resumed.grades or resumed.retry)
        self.assertEqual(len(resumed.audit.open), 1)
        other = Audit(self.out / "other")
        m.reconcile_quota(
            SimpleNamespace(provider={"apiKey": "independent"}, service="svc"), other
        )
        self.assertFalse(other.open)
        m.reconcile_quota(self.e, other)
        self.assertEqual(other.keys("global", stage), {"svc"})
        resumed.audit.close(next(iter(resumed.audit.open)), "replay_requested")
        other.close(next(iter(other.open)), "replay_requested")
        m.reconcile_quota(self.e, other)
        self.assertFalse(other.open)
        for p in m.ops.OPS.rglob("*.json*"):
            self.assertNotIn("private marker", p.read_text())

    def test_provider_denial_holds_dispatch_and_is_idempotent(self):
        l = self.loop
        self.rows["a"].update(
            state="failed", error="this key is not enabled (tid: private marker)"
        )
        l.accept_state("run", (True, self.rows, False))
        self.assertEqual(l.audit.keys("global"), {"svc"})
        with patch.object(l, "start") as start:
            self.assertEqual(l.capacity()[8], "global_hold")
            start.assert_not_called()
        l.audit.close(next(iter(l.audit.open)), "replay_requested")
        l.accept_state("run", (True, self.rows, False))
        self.assertFalse(l.audit.open)
        self.assertNotIn("private marker", (m.ops.OPS / "events.jsonl").read_text())

    def test_pause_during_preparation_creates_no_uuid(self):
        l = self.loop
        l.preparing = ("hle", ["c"])
        f = Future()
        f.set_result((self.out / "runs/000002", {}, b""))
        l.jobs["reserve", "hle"] = f
        l.drain = True
        l.reservation()
        self.assertFalse((self.out / "runs/000002").exists())
        self.assertEqual(len(l.records), 1)

    def test_validation_subset_is_frozen_and_ordered(self):
        self.e.identity = {}
        with self.assertRaises(ValueError):
            m.validation_subset(self.e, {"hle": ["b", "a"]})
        m.validation_subset(self.e, {"hle": ["a", "c"]})
        self.assertEqual(self.e.identity["validation_cases"], self.e.ids)
        self.assertEqual(set(self.e.owner), {"a", "c"})

    def test_replay_releases_only_selected_case(self):
        l = self.loop
        l.accept_state("run", (True, self.rows, False))
        self.fail("archive", "a", ValueError())
        self.fail("score", "b", RuntimeError())
        token = next(k for k, v in l.audit.open.items() if v["key"] == "a")
        l.audit.close(token, "replay_requested")
        self.assertEqual(Audit(l.audit.folder).keys("case"), {"b"})
        self.assertEqual(l.retry, set())

    def test_capture_failure_still_preserves_export(self):
        loop = self.loop
        self.e.owner["a"] = "automation"
        loop.fc = {"a"}
        loop.live_ok = True
        loop.accept_state("run", (True, self.rows, False))
        loop.profiled.add("run")
        loop.live = {"a": "box"}
        self.fail("capture_one", "a", ValueError())
        with patch.object(loop, "start") as start:
            loop.collect()
            calls = [c.args for c in start.call_args_list if c.args[1] == "export"]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][2], "a")
            self.assertEqual(calls[0][-1], "box")
        self.assertFalse(loop.retry)

    def test_cleanup_and_preparation_failures_are_local(self):
        loop = self.loop
        self.fail("retire", "office", PermissionError())
        self.fail("prepare", "deepswe", RuntimeError())
        self.assertFalse(loop.audit.keys("global"))
        self.assertEqual(loop.audit.keys("benchmark"), {"office", "deepswe"})
        loop.accept_state("run", (True, self.rows, False))
        loop.profiled.add("run")
        loop.scored_checked.add("a")
        with (
            patch.object(loop, "start") as start,
            patch.object(self.e, "reserve", create=True),
        ):
            loop.capacity()
            self.assertEqual(start.call_args.args[4:6], ("hle", ["c"]))

    def test_finished_awaiting_audit_is_not_sealed(self):
        loop = self.loop
        self.e.ids["hle"].remove("c")
        del self.e.owner["c"]
        loop.accept_state("run", (True, self.rows, False))
        loop.profiled.add("run")
        self.fail("archive", "a", ValueError())
        self.fail("score", "b", RuntimeError())
        cap = loop.capacity()
        self.assertEqual(loop.idle(cap), "needs_review")
        loop.version = "test"
        loop.report(cap, True)
        snapshot = m.read(m.ops.OPS / "current.json")
        self.assertTrue(snapshot["sampling_finished"])
        self.assertFalse(snapshot["grading_finished"])
        self.assertFalse(snapshot["formal_complete"])
        self.assertEqual(snapshot["audit_cases"], 2)

    def test_reject_duplicate_without_retry_proof(self):
        r = dict(self.r, run_id="another")
        dest = self.out / "runs/000002"
        m.save(dest / "receipt.json", r, True)
        with self.assertRaises(AssertionError):
            self.loop.register(r, dest)


if __name__ == "__main__":
    unittest.main()
