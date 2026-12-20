"""Offline tests for rate adaptation, release acknowledgement and per-route gates."""

import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
import pace
from study import allocation, read


def sample(**extra):
    return dict(
        dict(
            h50=1,
            h95=2,
            errors=0,
            wait60=0,
            requests=90,
            long=15,
            rate=70,
            output_s=620,
        ),
        **extra,
    )


def column(n=0, waiting=110, open=True, **extra):
    x = dict(
        admitted=open,
        stale=False,
        hold=False,
        answers=n,
        waiting=waiting,
        done=False,
        verifying=0,
        backlog=0,
    )
    return dict(x, **extra)


class TestPace(unittest.TestCase):
    def test_response(self):
        first = pace.advance({}, sample(), 900, 10, 72)
        self.assertEqual(first["limit"], 17)
        small = pace.advance(
            first, sample(h50=10, h95=54, rate=24, output_s=515), 1300, 17, 72
        )
        self.assertEqual(small["limit"], 12)
        self.assertEqual(pace.advance(small, sample(), 1320, 12, 72), small)
        self.assertEqual(
            pace.advance(small, sample(errors=25), 1490, 12, 72)["limit"], 9
        )
        self.assertEqual(
            pace.advance(small, sample(wait60=9), 1490, 12, 72)["limit"], 9
        )
        self.assertEqual(pace.advance({}, sample(long=0), 1600, 9, 72)["limit"], 10)
        self.assertEqual(
            pace.advance(first, sample(rate=30, output_s=318), 1500, 17, 72)["change"],
            "drain",
        )
        self.assertEqual(pace.advance(first, sample(), 1550, 17, 0)["limit"], 0)

    def test_priority(self):
        d = {k: column() for k in pace.LABELS}
        d["pi-bio"] = column(10, 1, backlog=20)
        d["mini-bio"] = column(3, stale=True, backlog=5)
        d["dsh-kd"] = column(1, open=False)
        d["dsh-bio"] = column(2, hold=True)
        pace.goals(d, dict(bio=22, kd=11), False)
        self.assertEqual([v["want"] for v in d.values()], [11, 0, 0, 10, 0, 0, 6])
        self.assertEqual(sum(r["checks"] for r in d.values()), 8)
        self.assertEqual(d["mini-bio"]["checks"], 1)
        pace.goals(d, dict(bio=22, kd=11), True)
        self.assertFalse(any(r["want"] for r in d.values()))
        self.assertEqual(sum(r["checks"] for r in d.values()), 8)

    def test_drain(self):
        with tempfile.TemporaryDirectory() as t:

            def root(label):
                return Path(t) / label

            for k in pace.LABELS:
                d = root(k)
                d.mkdir()
                allocation.init(
                    d,
                    [k],
                    dict(
                        slots=128,
                        verification_slots=8,
                        sandbox_slots=136,
                        service_slots=136,
                        judge_workers=8,
                    ),
                )
                allocation.grant(d, {k: dict(judge_workers=1)})
            d = root("pi-bio")
            allocation.grant(
                d, {"pi-bio": dict(slots=72, service_slots=72, sandbox_slots=72)}
            )
            allocation.acquire(d / "pi-bio")
            rows = {k: column() for k in pace.LABELS}
            rows["pi-bio"] = column(1, 0)
            caps = {
                k: allocation.charge(read(root(k) / "allocation.json")[k])
                for k in pace.LABELS
            }
            with patch.object(pace, "cohort", lambda k: (root(k) / k, None)):
                limits = dict(kd=72, bio=72)
                pace.goals(rows, limits, False)
                total = pace.grant(rows, caps, limits)
                self.assertEqual(total["slots"], 128)
                self.assertEqual(rows["dsh-bio"]["grant"], 0)
                self.assertEqual(rows["dsh-kd"]["grant"], 56)
                self.assertEqual(rows["pi-bio"]["grant"], 1)


if __name__ == "__main__":
    unittest.main()
