"""Offline pilot, shared budget and restart checks for the expanded sample."""

import tempfile
import unittest
from concurrent.futures import Future
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import allocation, controller, ledger, units
from core.dispatch import capacities, dispatch
from core.files import encoded, freeze, read, write


class Units(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.schedule = {
            "order": ["aa"],
            "ids": {"aa": list("abcdef")},
            "unit_order": ["web", "finance"],
            "units": {
                "finance": {"dataset": "aa", "ids": list("def")},
                "web": {"dataset": "aa", "ids": list("abc")},
            },
            "judge": {"service": "test", "quota": "test"},
        }
        freeze(self.root / "schedule.json", self.schedule)
        freeze(self.root / "manifest.sha256", "fixture")
        self.groups = units.partition(self.schedule)
        self.samples = [s for group in self.groups.values() for s in group]
        self.progress = SimpleNamespace(
            waiting={"aa": set(self.samples)}, scores={}, quarantine=set()
        )
        self.identity = {"run": "r", "task": "t", "session": "s", "execution": "e"}

    def evidence(self, s):
        ledger.record_answer(self.root, s, self.identity, {}, "stop")
        ledger.record_score(self.root, s, {"score": 0, "label": "wrong"})
        self.progress.waiting["aa"].remove(s)
        self.progress.scores[s] = True
        path = self.root / s.path / "review.json"
        freeze(
            path,
            {
                "sample": vars(s),
                "identity": self.identity,
                "request_ok": True,
                "termination_ok": True,
                "artifact_ok": True,
                "score_ok": True,
                "trajectory_ok": True,
                "reason": "isolated",
            },
        )
        return path

    def select(self, *, direct=False):
        groups, states = units.candidates(
            self.root, self.groups, self.progress, set(), direct=direct
        )
        return [
            s for _, group in dispatch(groups, [], (8, 1, 9), 0, 0)[0] for s in group
        ], states

    def test_pilot_gate_and_order(self):
        a, b, c, d, e, f = self.samples
        # Default (direct=True) dispatches full available concurrency without 1-sample readiness gate.
        self.assertEqual(self.select(direct=True)[0], [a, b, c, d, e, f])
        self.assertEqual(self.select()[0], [a, d])
        path = self.evidence(a)
        self.assertEqual(self.select()[0], [d])
        units.approve(self.root, "web", a.case, path)
        self.assertEqual(self.select()[0], [d, b, c])
        self.progress.waiting["aa"].remove(d)
        self.assertEqual(self.select()[0], [b, c])
        self.progress.quarantine.add(d)
        self.assertEqual(self.select()[0], [e, b, c])
        other = self.evidence(e)
        with self.assertRaises(ValueError):
            units.approve(self.root, "finance", e.case, path)
        units.approve(self.root, "finance", e.case, other, advance=True)
        self.assertEqual(self.select()[0], [f, b, c])
        write(path, encoded(dict(read(path), trajectory_ok=False)), replace=True)
        selected, status = self.select()
        self.assertEqual(status["web"]["state"], "invalid_evidence")
        self.assertEqual(selected, [f])

    def test_partition_and_budget(self):
        self.schedule["units"]["web"]["ids"][0] = "d"
        with self.assertRaises(ValueError):
            units.partition(self.schedule)
        with self.assertRaises(ValueError):
            units.resize(units.CAPACITY, {"slots": -1})
        limits = capacities(
            units.resize(units.CAPACITY, {"sandbox_slots": 0}), allow_zero=True
        )
        self.assertEqual(limits, (128, 16, 0))
        groups = [("tool", [1, 2], True, False, 1), ("local", [3, 4], True, False, 1)]
        self.assertEqual(
            dispatch(groups, [5, 6], (3, 2, 4), 0, 0),
            ([("tool", [1, 2]), ("local", [3])], [5]),
        )
        self.assertEqual(
            dispatch(groups, [5, 6], (3, 2, 4), 1, 0),
            ([("tool", [1, 2])], [5]),
        )

    def test_full_tool_batch_with_verification(self):
        limits = dict(units.CAPACITY, slots=700, service_slots=716, sandbox_slots=716)
        with self.assertRaises(ValueError):
            allocation.init(self.root, ["main"], dict(limits, slots=701))
        allocation.init(self.root, ["main"], limits)
        allocation.grant(
            self.root,
            {"main": dict(units.CAPACITY, slots=512, service_slots=528, sandbox_slots=528)},
        )
        grant = allocation.acquire(self.root / "main")
        groups = [("deepswe", list(range(600)), True, False, 1)]
        pending = list(range(20))
        waves, checks = dispatch(groups, pending, capacities(grant), 0, 0)
        self.assertEqual((len(waves[0][1]), len(checks)), (512, 16))
        self.assertEqual(
            dispatch(groups, pending, capacities(grant), 512, 1), ([], pending[:15])
        )

    def test_hot_resize_and_recovery(self):
        root = self.root
        a, b, _c, d, _e, _f = self.samples
        path = self.evidence(a)
        units.approve(root, "web", a.case, path)
        config = dict(
            units.CAPACITY,
            service="test",
            quota="test",
            direct_dispatch=False,
            isolation_mode="sample",
            min_batch=1,
            max_batch=4,
        )
        freeze(root / "config.json", config)
        freeze(root / "capacity.json", {"slots": 0, "judge_workers": 0})
        calls = []

        def tick(_):
            status = read(root / "status.json")
            if calls:
                self.assertEqual(status["reserved"]["answer"], 2)
                self.assertEqual(status["judge_limit"], 2)
                raise StopIteration
            self.assertEqual(status["limits"][0], 0)
            write(root / "capacity.json", encoded({"service_slots": 2}), replace=True)

        self.run_controller(root, [a], calls, tick)
        self.assertEqual(calls, [[d], [b]])
        status = read(root / "status.json")
        self.assertEqual(status["dispatchable"], 0)
        self.assertEqual(status["idle_slots"]["shared_limit"], 126)
        self.assertEqual(status["unit_status"]["finance"]["state"], "running")
        self.assertEqual(status["unit_status"]["web"]["state"], "approved")
        from core.timing import integrate

        totals = integrate([(status, 10)], 30)["totals"]
        self.assertEqual(totals["shared_limit_idle"], 1260)
        self.assertEqual(totals["queue_missing_seconds"], 10)

    def run_controller(self, root, answered, calls, tick):
        rows = {s: {"backend": "local"} for s in self.samples}
        q = Mock()
        q.paused.return_value = False
        inventory = Mock()
        inventory.blockers.return_value = []
        pool = Mock()
        pool.submit.return_value = Future()

        def request(root, rows, group, kind, *args):
            calls.append(group)
            return {s.case: {"sample": vars(s), "backend": "local"} for s in group}, b""

        def reserve(root, c, kind, meta, data):
            return {"run_id": str(len(calls)), "kind": kind, "inputs": meta}

        with (
            patch.object(ledger, "manifest", return_value=rows),
            patch.object(
                controller,
                "owners",
                return_value={("answer", s): "r" for s in answered},
            ),
            patch("core.campaign.verify_batch"),
            patch.object(controller.abra, "cli", side_effect=TimeoutError),
            patch.object(controller, "quota", return_value=q),
            patch.object(controller, "Inventory", return_value=inventory),
            patch.object(controller, "activity"),
            patch.object(
                controller,
                "pools",
                return_value=nullcontext({"submit": pool, "judge": pool}),
            ),
            patch.object(controller, "request", request),
            patch.object(controller.abra, "preflight", return_value={}),
            patch.object(controller.abra, "reserve", reserve),
            patch.object(controller.time, "sleep", tick),
            self.assertRaises(StopIteration),
        ):
            controller.run(root)

    def test_service_allocation(self):
        for service, quota, cap, slots, judges, expected in [
            # Expected answer, judge and shared service reservations.
            ("test", "test", 0, 1, 2, (0, 0, 0)),
            ("other", "test", 2, 1, 2, (0, 2, 2)),
            ("test", "other", 2, 1, 1, (1, 1, 2)),
            ("test", "test", 3, 1, 2, (1, 2, 3)),
            ("other", "other", 0, 1, 2, (1, 2, 0)),
            ("other", "other", 0, 0, 2, (0, 2, 0)),
            ("other", "other", 0, 1, 0, (1, 0, 0)),
            ("other", "other", 1, 1, 2, (1, 2, 0)),
        ]:
            with self.subTest(service=service, quota=quota, expected=expected, cap=cap):
                self.check_service_allocation(
                    service, quota, cap, slots, judges, expected
                )

    def check_service_allocation(self, service, quota, cap, slots, judges, expected):
        # Two completed answers need judging, the other unit has a ready pilot.
        a, b, _c, d, _e, _f = self.samples
        root = self.root / f"{service}-{quota}-{cap}-{slots}-{judges}" / "a"
        limits = dict(
            units.CAPACITY, slots=slots, judge_workers=judges, service_slots=cap
        )
        config = dict(
            limits,
            service=service,
            quota=quota,
            campaign="fixture",
            direct_dispatch=False,
            isolation_mode="sample",
            min_batch=1,
            max_batch=4,
        )
        freeze(root / "config.json", config)
        freeze(root / "schedule.json", self.schedule)
        freeze(root / "manifest.sha256", "fixture")
        freeze(root / "activity.json", {"new_limits": 1})
        for sample in [a, b]:
            ledger.record_answer(root, sample, self.identity, {}, "stop")
        allocation.init(root.parent, ["a"], limits)
        allocation.grant(root.parent, {"a": limits})
        calls = []
        snapshots = []

        def tick(_):
            snapshots.append(read(root / "status.json"))
            if len(snapshots) == 3:
                raise StopIteration
            # Shrink and restore while status is unknown and judges are busy.
            target = allocation.ZERO if len(snapshots) == 1 else limits
            allocation.grant(root.parent, {"a": target})

        self.run_controller(root, [a, b], calls, tick)
        self.assertEqual(calls, [[d]] if expected[0] else [])
        for status, applied in zip(
            snapshots, [limits, allocation.ZERO, limits], strict=True
        ):
            self.assertEqual(status["applied_capacity"], applied)
            self.assertEqual(status["reserved"].get("answer", 0), expected[0])
            self.assertEqual(status["judge_reserved"], expected[1])
        if expected[0]:
            # Only a shared judge backs off on answer-side rate limits.
            self.assertEqual(snapshots[-1]["judge_limit"], 1 if expected[2] else judges)
        used = read(root.parent / "allocation.json")["a"]["retained"]
        self.assertEqual(
            (used["slots"], used["judge_workers"], used["service_slots"]),
            expected,
        )
        self.assertEqual(used["sandbox_slots"], expected[0])
