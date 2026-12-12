import tempfile
import unittest
from pathlib import Path

import round5_capacity as cp


class SharedCapacity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.limits = cp.vector(128, 16, 16)

    def add(self, name, priority, waiting, *, cap=None):
        root = self.base / name
        cp.freeze(root / "manifest.sha256", "a" * 64)
        cp.freeze(root / "runtime.json", {"manifest": "a" * 64})
        cp.freeze(
            root / "dispatch-ready.json",
            dict(manifest_sha256="a" * 64, priority=priority),
        )
        cp.freeze(root / "capacity.json", cap or cp.ZERO)
        self.snapshot(root, waiting)
        return root

    def snapshot(self, root, waiting, a=0, v=0, j=0, verify=0, judge=0):
        cp.replace(
            root / "status.json",
            dict(
                at=cp.now(),
                applied_capacity=cp.read(root / "capacity.json"),
                reserved=dict(answer=a, verify=v),
                judge_reserved=j,
                tool_reserved=v,
                unit_status={
                    "unit": dict(state="approved", waiting=waiting, blocked=False)
                },
                unknown=[],
                idle_reason="readiness",
                quota_paused=False,
                judge_paused=False,
                judge_backlog=judge,
                verify_backlog=verify,
                planned=250,
                scored=0,
                quarantined=0,
                workers={},
                holds=[],
                waiting={"unit": waiting},
                states_by_lane={"answer": {"running": a}},
            ),
        )

    def test_release_before_transfer_and_restart(self):
        left = self.add("round5-a", 1, 110)
        right = self.add("round5-b", 2, 200)
        first = cp.tick(self.base, self.limits)
        self.assertEqual(
            [first["batches"][r.name]["capacity"]["slots"] for r in (left, right)],
            [110, 18],
        )
        self.snapshot(left, 0, a=10)
        self.snapshot(right, 190, a=10)
        shrinking = cp.tick(self.base, self.limits)
        self.assertEqual(shrinking["batches"][left.name]["capacity"]["slots"], 10)
        self.assertEqual(shrinking["batches"][right.name]["capacity"]["slots"], 18)
        self.assertEqual(
            cp.tick(self.base, self.limits)["batches"][right.name]["capacity"]["slots"],
            18,
        )
        self.snapshot(left, 0, a=15)
        self.assertEqual(
            cp.tick(self.base, self.limits)["batches"][right.name]["capacity"]["slots"],
            113,
        )
        self.snapshot(left, 0, a=10)
        cp.tick(
            self.base, self.limits
        )  # request 15 -> 10 after observing the late reservation
        self.snapshot(left, 0, a=10)
        expanded = cp.tick(self.base, self.limits)
        self.assertEqual(expanded["batches"][right.name]["capacity"]["slots"], 118)
        self.assertEqual(
            sum(r["charged"]["slots"] for r in expanded["batches"].values()), 128
        )

    def test_transfers_charge_only_executable_lane_capacity(self):
        goal = cp.vector(112, 0, 0)
        available = dict(
            cp.vector(48), service_slots=60, sandbox_slots=64, tool_slots=64
        )
        self.assertEqual(cp.grant(goal, available), cp.vector(48))
        goal = cp.vector(100, 16, 10)
        available = dict(
            cp.vector(100, 16, 10), service_slots=70, sandbox_slots=96, tool_slots=96
        )
        self.assertEqual(cp.grant(goal, available), cp.vector(60, 16, 10))

    def test_ready_missing_capacity_enrolls_once_at_frozen_zero(self):
        a = self.add("round5-science", 0, 177)
        cp.freeze(a / "manifest.json", {"config": cp.ZERO})
        digest = cp.sha((a / "manifest.json").read_bytes())
        cp.replace(a / "manifest.sha256", digest)
        cp.replace(a / "runtime.json", {"manifest": digest})
        cp.replace(a / "dispatch-ready.json", {"manifest_sha256": digest})
        cp.freeze(a / "config.json", cp.ZERO)
        (a / "capacity.json").unlink()
        row = cp.tick(self.base, self.limits)["batches"][a.name]
        self.assertEqual(row["capacity"]["slots"], 128)
        (a / "capacity.json").unlink()
        with self.assertRaisesRegex(ValueError, "unreconciled missing capacity"):
            cp.tick(self.base, self.limits)

    def test_judges_and_external_reservations(self):
        a = self.add("round5-common-control", 0, 140)
        b = self.add("round5-b", 1, 180)
        self.snapshot(a, 140, judge=8)
        self.snapshot(b, 180, judge=12, verify=30)
        self.limits["service_slots"] = 140
        self.limits["verification_slots"] = 15
        r = cp.tick(self.base, self.limits)["batches"]
        self.assertEqual(r[a.name]["capacity"]["slots"], 1)
        self.assertEqual(r[b.name]["capacity"]["slots"], 123)
        self.assertEqual(sum(x["capacity"]["judge_workers"] for x in r.values()), 16)
        self.assertEqual(
            sum(x["capacity"]["verification_slots"] for x in r.values()), 15
        )

    def test_interrupted_publish_and_missing_ready_batch(self):
        a = self.add("round5-a", 0, 100)
        b = self.add("round5-b", 1, 100)
        cp.tick(self.base, self.limits)
        ledger = self.base / "checks/round5/capacity/ledger.json"
        intent = cp.read(ledger)
        intent[a.name]["publishing"] = True
        cp.replace(ledger, intent)
        cp.replace(
            a / "capacity.json", cp.ZERO
        )  # crash after ledger intent, before publish
        cp.tick(self.base, self.limits)
        self.assertEqual(cp.read(a / "capacity.json")["slots"], 100)
        (b / "dispatch-ready.json").unlink()
        self.assertEqual(
            cp.tick(self.base, self.limits)["batches"][b.name]["capacity"]["slots"], 0
        )
        cp.replace(a / "capacity.json", cp.vector(97))
        with self.assertRaisesRegex(ValueError, "ledger mismatch"):
            cp.tick(self.base, self.limits)


if __name__ == "__main__":
    unittest.main()
