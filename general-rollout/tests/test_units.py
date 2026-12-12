"""Offline pilot, shared budget and restart checks for the expanded sample."""

import tempfile
import unittest
from concurrent.futures import Future
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core import controller, ledger, units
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

    def select(self):
        groups, states = units.candidates(self.root, self.groups, self.progress, set())
        return [
            s for _, group in dispatch(groups, [], (8, 1, 9), 0, 0)[0] for s in group
        ], states

    def test_pilot_gate_and_order(self):
        a, b, c, d, e, f = self.samples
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
            dispatch(groups, [5, 6], (3, 2, 4), 0, 0, tools={"tool"}, tool_free=2),
            ([("tool", [1]), ("local", [3, 4])], [5]),
        )
        self.assertEqual(
            dispatch(groups, [5, 6], (3, 2, 4), 1, 0, tools={"tool"}, tool_free=0),
            ([("local", [3, 4])], []),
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
            isolation_mode="sample",
            min_batch=1,
            max_batch=4,
        )
        freeze(root / "config.json", config)
        freeze(root / "capacity.json", {"slots": 0, "judge_workers": 0})
        rows = {s: {"backend": "local"} for s in self.samples}
        q = Mock()
        q.paused.return_value = False
        inventory = Mock()
        inventory.blockers.return_value = []
        calls = []
        pool = Mock()
        pool.submit.return_value = Future()

        def request(root, rows, group, kind, *args):
            calls.append(group)
            return {s.case: {"sample": vars(s), "backend": "local"} for s in group}, b""

        def reserve(root, c, kind, meta, data):
            return {"run_id": str(len(calls)), "kind": kind, "inputs": meta}

        def tick(_):
            status = read(root / "status.json")
            if calls:
                self.assertEqual(status["reserved"]["answer"], 2)
                self.assertEqual(status["judge_limit"], 2)
                raise StopIteration
            self.assertEqual(status["limits"][0], 0)
            write(root / "capacity.json", encoded({"service_slots": 2}), replace=True)

        with (
            patch.object(ledger, "manifest", return_value=rows),
            patch.object(controller, "owners", return_value={("answer", a): "r"}),
            patch.object(controller, "quota", return_value=q),
            patch.object(controller, "Inventory", return_value=inventory),
            patch.object(controller, "activity"),
            patch.object(
                controller, "pools", return_value=nullcontext({"submit": pool})
            ),
            patch.object(controller, "request", request),
            patch.object(controller.abra, "preflight", return_value={}),
            patch.object(controller.abra, "reserve", reserve),
            patch.object(controller.time, "sleep", tick),
            self.assertRaises(StopIteration),
        ):
            controller.run(root)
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
